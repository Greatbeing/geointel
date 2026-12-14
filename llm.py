#!/usr/bin/env python3
"""llm.py — 统一走本机 magpie 网关，带模型降级与「推理吃光 token」重试。

背景：免费池里多数是推理模型（LongCat、Nemotron、Mistral），会先写很长的
reasoning_content，再写正文。max_tokens 给小了，正文就是空的（finish_reason=length）。
所以这里：正文为空且因长度截断 → 同一模型把预算翻倍重试；仍失败 → 换下一个模型。

稳健性（paid-ready）：主网关整体失败（所有模型都试完仍不行）时，自动回退到
环境变量配置的备用 OpenAI 兼容端点：
  GEOINTEL_LLM_BASE_URL   例：https://api.deepseek.com/v1
  GEOINTEL_LLM_API_KEY    备用端点的 key（不设则不带 Authorization）
  GEOINTEL_LLM_MODEL      备用端点的模型名，如 deepseek-chat
三个变量都不设 → 行为与旧版完全一致，零影响。备用端点也失败才抛
RuntimeError（附两边的失败原因）。

可调项（都有保守默认值，不设即旧行为）：
  GEOINTEL_LLM_MODELS       逗号分隔的本地网关模型列表，覆盖内置 MODELS
  GEOINTEL_LLM_MAX_RETRIES  429/5xx 单模型最大尝试次数（默认 3）
  GEOINTEL_LLM_BACKOFF      指数退避基数秒（默认 2.0，优先服从 Retry-After）
  GEOINTEL_LLM_BREAKER_FAILS  连续失败多少次后熔断（默认 5，0 关闭）
  GEOINTEL_LLM_BREAKER_COOLDOWN 熔断冷却秒数（默认 60）
  GEOINTEL_LLM_MAX_COMPLETION_TOKENS 单进程 completion token 成本上限（默认 1000000，0 不限）
"""
import json
import os
import threading
import time
import urllib.error
import urllib.request

GATEWAY = "http://127.0.0.1:3425"
# 2026-12-14 网关模型池改名（236 个模型，auto/* 与 group/* 为主）：
# LongCat 已被下线、dots-studio 的 id 已不存在、原 nemotron id 也已改名，
# 旧列表四个全军覆没（digest 全部模型超时/报错）。已实测三候选小请求秒回。
MODELS = [
    "auto/deepseek-v4.1-flash",
    "auto/free",
    "group/daily",
    "auto/nemotron-3-ultra-550b-a55b:free",
    "group/steady",
]
DEFAULT_TIMEOUT = 420
MAX_TOKENS_CAP = 64000
BACKOFF_CAP = 60.0

RETRY_STATUS = frozenset({429, 500, 502, 503, 504})
MODELS_ENV = "GEOINTEL_LLM_MODELS"
MAX_RETRIES_ENV = "GEOINTEL_LLM_MAX_RETRIES"
BACKOFF_ENV = "GEOINTEL_LLM_BACKOFF"
BREAKER_FAILS_ENV = "GEOINTEL_LLM_BREAKER_FAILS"
BREAKER_COOLDOWN_ENV = "GEOINTEL_LLM_BREAKER_COOLDOWN"
MAX_COMPLETION_TOKENS_ENV = "GEOINTEL_LLM_MAX_COMPLETION_TOKENS"

FALLBACK_ENV = {
    "base_url": "GEOINTEL_LLM_BASE_URL",
    "api_key": "GEOINTEL_LLM_API_KEY",
    "model": "GEOINTEL_LLM_MODEL",
}


class CircuitOpen(RuntimeError):
    """连续失败触发的熔断：直接失败，不再打网关。"""


class BudgetExceeded(RuntimeError):
    """单进程 completion token 成本超过上限。"""


_state_lock = threading.Lock()
_breakers = {}  # base_url -> {"fails": int, "open_until": float}
_completion_tokens = 0


def _env_int(name, default, minimum=0):
    try:
        return max(minimum, int(str(os.environ.get(name, "")).strip()))
    except (TypeError, ValueError):
        return default


def _env_float(name, default, minimum=0.0):
    try:
        return max(minimum, float(str(os.environ.get(name, "")).strip()))
    except (TypeError, ValueError):
        return default


def models():
    """本地网关模型列表：GEOINTEL_LLM_MODELS 逗号分隔可覆盖内置列表。"""
    raw = os.environ.get(MODELS_ENV, "")
    items = [m.strip() for m in raw.split(",") if m.strip()]
    return items or list(MODELS)


def fallback_config():
    """读备用端点配置；BASE_URL 与 MODEL 都齐了才算启用（key 可为空）。"""
    base = (os.environ.get(FALLBACK_ENV["base_url"]) or "").strip().rstrip("/")
    model = (os.environ.get(FALLBACK_ENV["model"]) or "").strip()
    key = (os.environ.get(FALLBACK_ENV["api_key"]) or "").strip()
    if not base or not model:
        return None
    return {"base_url": base, "model": model, "api_key": key}


def reset_state():
    """清空熔断计数与成本累计（测试/长驻进程换轮时用）。"""
    global _completion_tokens
    with _state_lock:
        _breakers.clear()
        _completion_tokens = 0


def completion_used():
    with _state_lock:
        return _completion_tokens


def _check_budget():
    cap = _env_int(MAX_COMPLETION_TOKENS_ENV, 1000000, 0)
    if cap and completion_used() >= cap:
        raise BudgetExceeded(
            f"completion token budget exhausted ({_completion_tokens}/{cap})")


def _charge(tokens):
    global _completion_tokens
    try:
        n = int(tokens or 0)
    except (TypeError, ValueError):
        return
    if n <= 0:
        return
    with _state_lock:
        _completion_tokens += n


def _breaker_guard(key):
    now = time.monotonic()
    with _state_lock:
        state = _breakers.setdefault(key, {"fails": 0, "open_until": 0.0})
        if state["open_until"] > now:
            raise CircuitOpen(
                f"circuit breaker open for {state['open_until'] - now:.0f}s "
                f"after {state['fails']} consecutive failures")
        if state["open_until"]:
            state["open_until"] = 0.0
            state["fails"] = 0


def _note_failure(key):
    threshold = _env_int(BREAKER_FAILS_ENV, 5, 0)
    with _state_lock:
        state = _breakers.setdefault(key, {"fails": 0, "open_until": 0.0})
        state["fails"] += 1
        if threshold and state["fails"] >= threshold:
            state["open_until"] = time.monotonic() + _env_float(
                BREAKER_COOLDOWN_ENV, 60.0, 0.0)


def _note_success(key):
    with _state_lock:
        state = _breakers.setdefault(key, {"fails": 0, "open_until": 0.0})
        state["fails"] = 0
        state["open_until"] = 0.0


def _retry_after(error):
    try:
        value = error.headers.get("Retry-After") if error.headers else None
        return max(0.0, float(value))
    except (AttributeError, TypeError, ValueError):
        return None


def _post(url, headers, payload, timeout):
    _check_budget()
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8", "replace"))
    choice = (data.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    usage = data.get("usage") or {}
    _charge(usage.get("completion_tokens"))
    return ((msg.get("content") or "").strip(), choice.get("finish_reason"),
            usage.get("completion_tokens"),
            usage.get("completion_tokens_details") or {})


def _once(model, messages, max_tokens, timeout, base_url=None, api_key=None):
    # magpie 网关需带 /v1；备用端点 base_url 约定已含 /v1（如 https://api.deepseek.com/v1）
    base = base_url or (GATEWAY + "/v1")
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    else:
        headers["Authorization"] = "Bearer local"
    payload = {"model": model, "messages": messages, "max_tokens": max_tokens,
               "temperature": 0.3}
    url = base + "/chat/completions"
    attempts = _env_int(MAX_RETRIES_ENV, 3, 1)
    backoff = _env_float(BACKOFF_ENV, 2.0, 0.0)
    _check_budget()
    _breaker_guard(base)
    last = None
    for attempt in range(attempts):
        try:
            result = _post(url, headers, payload, timeout)
            _note_success(base)
            return result
        except urllib.error.HTTPError as e:
            last = e
            if e.code not in RETRY_STATUS:
                _note_failure(base)
                raise
            _note_failure(base)
            if attempt + 1 >= attempts:
                break
            wait = _retry_after(e)
            if wait is None:
                wait = min(BACKOFF_CAP, backoff * (2 ** attempt))
            time.sleep(wait)
    raise last


def _chat_local(model, messages, max_tokens, timeout):
    """原有逻辑：本地网关上的多模型轮转 + 预算翻倍重试。"""
    errors = []
    for m in ([model] if model else models()):
        budget = max_tokens
        for _attempt in range(2):
            try:
                text, finish, used, detail = _once(m, messages, budget, timeout)
            except (CircuitOpen, BudgetExceeded):
                raise  # 熔断/预算问题换模型也没用，直接交给上层（可回退备用端点）
            except Exception as e:  # noqa: BLE001 - 记录后换下一个模型
                extra = ""
                if isinstance(e, urllib.error.HTTPError):
                    try:
                        extra = e.read(240).decode("utf-8", "replace")
                    except Exception:
                        pass
                errors.append(f"{m}@{budget}: {type(e).__name__} {extra[:160]}")
                break
            if text:
                return text
            reasoning = detail.get("reasoning_tokens")
            errors.append(f"{m}@{budget}: empty finish={finish} used={used} reasoning={reasoning}")
            if finish == "length" and budget < MAX_TOKENS_CAP:
                budget = min(budget * 2, MAX_TOKENS_CAP)
                continue
            break
    raise RuntimeError("local gateway models exhausted; " + " | ".join(errors[-6:]))


def _chat_fallback(cfg, messages, max_tokens, timeout):
    """备用 OpenAI 兼容端点：单模型，带一次预算翻倍重试。"""
    errors = []
    budget = max_tokens
    for _attempt in range(2):
        try:
            text, finish, used, detail = _once(
                cfg["model"], messages, budget, timeout,
                base_url=cfg["base_url"], api_key=cfg["api_key"])
        except (CircuitOpen, BudgetExceeded):
            raise
        except Exception as e:  # noqa: BLE001 — 记录后按重试/放弃处理
            extra = ""
            if isinstance(e, urllib.error.HTTPError):
                try:
                    extra = e.read(240).decode("utf-8", "replace")
                except Exception:
                    pass
            errors.append(f"{cfg['model']}@{budget}: {type(e).__name__} {extra[:160]}")
            raise RuntimeError("fallback endpoint failed; " + " | ".join(errors)) from e
        if text:
            return text
        reasoning = (detail or {}).get("reasoning_tokens")
        errors.append(f"{cfg['model']}@{budget}: empty finish={finish} used={used} reasoning={reasoning}")
        if finish == "length" and budget < MAX_TOKENS_CAP:
            budget = min(budget * 2, MAX_TOKENS_CAP)
            continue
        raise RuntimeError("fallback endpoint returned empty; " + " | ".join(errors))
    raise RuntimeError("fallback endpoint failed; " + " | ".join(errors))


def chat(prompt, system=None, model=None, timeout=DEFAULT_TIMEOUT, max_tokens=16000):
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    local_err = None
    try:
        return _chat_local(model, messages, max_tokens, timeout)
    except Exception as e:  # noqa: BLE001 — 主网关挂了，试备用端点
        local_err = e

    cfg = fallback_config()
    if cfg is None:
        raise local_err
    try:
        return _chat_fallback(cfg, messages, max_tokens, timeout)
    except Exception as fb_err:  # noqa: BLE001
        raise RuntimeError(
            "all endpoints failed; local: %s | fallback: %s" % (local_err, fb_err))
