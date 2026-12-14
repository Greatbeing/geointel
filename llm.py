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
"""
import json
import os
import time
import urllib.error
import urllib.request

import log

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

# 三道上限，避免「网关挂了就打满 5 模型 × 420s」：
# 总预算 = 一次 chat() 跨所有候选模型最多花多久；
# 熔断   = 某模型连续失败 N 次后冷却 M 秒，期间直接跳过；
# 抖动   = 模型间退避，避免同时重试造成尖峰。
TOTAL_BUDGET = float(os.environ.get("GEOINTEL_LLM_BUDGET", "600") or 600)
CIRCUIT_FAILS = max(1, int(os.environ.get("GEOINTEL_LLM_CIRCUIT_FAILS", "2") or 2))
CIRCUIT_COOLDOWN = float(os.environ.get("GEOINTEL_LLM_CIRCUIT_COOLDOWN", "300") or 300)
RETRY_JITTER = float(os.environ.get("GEOINTEL_LLM_JITTER", "0.25") or 0)

# model -> [连续失败次数, 熔断截止时刻(monotonic)]；进程内共享。
_CIRCUIT: dict = {}

_sleep = time.sleep
_now = time.monotonic


def reset_circuit():
    """清空熔断状态（测试用）。"""
    _CIRCUIT.clear()


def circuit_state():
    """当前熔断快照（测试与排障用）：{model: {"fails": n, "open": bool}}。"""
    return {m: {"fails": v[0], "open": v[1] > 0 and _now() < v[1]}
            for m, v in _CIRCUIT.items()}


def _circuit_open(model):
    state = _CIRCUIT.get(model)
    if not state:
        return False
    fails, until = state
    if fails < CIRCUIT_FAILS:
        return False
    if _now() >= until:
        # 冷却结束：放行一次（半开），失败会立刻重新打开
        _CIRCUIT.pop(model, None)
        return False
    return True


def _record_fail(model):
    fails = _CIRCUIT.get(model, [0, 0.0])[0] + 1
    until = _now() + CIRCUIT_COOLDOWN if fails >= CIRCUIT_FAILS else 0.0
    _CIRCUIT[model] = [fails, until]
    if until:
        log.warn("llm.circuit_open", model=model, fails=fails,
                 cooldown_s=CIRCUIT_COOLDOWN)


def _record_ok(model):
    if _CIRCUIT.pop(model, None) is not None:
        log.info("llm.circuit_closed", model=model)

FALLBACK_ENV = {
    "base_url": "GEOINTEL_LLM_BASE_URL",
    "api_key": "GEOINTEL_LLM_API_KEY",
    "model": "GEOINTEL_LLM_MODEL",
}


def fallback_config():
    """读备用端点配置；BASE_URL 与 MODEL 都齐了才算启用（key 可为空）。"""
    base = (os.environ.get(FALLBACK_ENV["base_url"]) or "").strip().rstrip("/")
    model = (os.environ.get(FALLBACK_ENV["model"]) or "").strip()
    key = (os.environ.get(FALLBACK_ENV["api_key"]) or "").strip()
    if not base or not model:
        return None
    return {"base_url": base, "model": model, "api_key": key}


def _post(url, headers, payload, timeout):
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8", "replace"))
    choice = (data.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    usage = data.get("usage") or {}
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
    return _post(base + "/chat/completions", headers,
                 {"model": model, "messages": messages, "max_tokens": max_tokens,
                  "temperature": 0.3}, timeout)


def _chat_local(model, messages, max_tokens, timeout, budget_seconds=None):
    """本地网关多模型轮转 + 预算翻倍重试，外加熔断与总预算。

    - 熔断：某模型连续失败 CIRCUIT_FAILS 次 → 冷却 CIRCUIT_COOLDOWN 秒，期间跳过；
    - 总预算：一次调用跨所有模型最多 TOTAL_BUDGET 秒；
    - 有效超时：单次请求超时收敛到「剩余预算」，避免最后一次请求超支。
    """
    errors = []
    deadline = _now() + float(budget_seconds if budget_seconds is not None else TOTAL_BUDGET)
    models = [model] if model else list(MODELS)
    for index, m in enumerate(models):
        if _circuit_open(m):
            errors.append("%s: circuit open (skipped)" % m)
            log.warn("llm.skip_circuit_open", model=m, cooldown_s=CIRCUIT_COOLDOWN)
            continue
        remaining = deadline - _now()
        if remaining <= 0:
            errors.append("total budget %.0fs exhausted before %s" % (TOTAL_BUDGET, m))
            log.error("llm.budget_exhausted", model=m, budget_s=TOTAL_BUDGET,
                      models_tried=index)
            break
        eff_timeout = max(1.0, min(float(timeout), remaining))
        budget = max_tokens
        for _attempt in range(2):
            started = _now()
            try:
                text, finish, used, detail = _once(m, messages, budget, eff_timeout)
            except Exception as e:  # noqa: BLE001 - 记录后换下一个模型
                extra = ""
                if isinstance(e, urllib.error.HTTPError):
                    try:
                        extra = e.read(240).decode("utf-8", "replace")
                    except Exception:
                        log.debug("llm.http_error_body_unreadable", model=m)
                _record_fail(m)
                errors.append(f"{m}@{budget}: {type(e).__name__} {extra[:160]}")
                log.warn("llm.model_failed", model=m, budget=budget,
                         timeout_s=round(eff_timeout, 1),
                         elapsed_s=round(_now() - started, 2),
                         error=type(e).__name__, detail=extra[:160])
                break
            if text:
                _record_ok(m)
                log.debug("llm.model_ok", model=m, budget=budget,
                          completion_tokens=used,
                          elapsed_s=round(_now() - started, 2))
                return text
            reasoning = detail.get("reasoning_tokens")
            errors.append(f"{m}@{budget}: empty finish={finish} used={used} reasoning={reasoning}")
            log.warn("llm.empty_response", model=m, budget=budget, finish=finish,
                     completion_tokens=used, reasoning_tokens=reasoning)
            if finish == "length" and budget < MAX_TOKENS_CAP:
                budget = min(budget * 2, MAX_TOKENS_CAP)
                continue
            break
        if index < len(models) - 1 and RETRY_JITTER > 0:
            _sleep(RETRY_JITTER * (index + 1))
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
        except Exception as e:  # noqa: BLE001 — 记录后按重试/放弃处理
            extra = ""
            if isinstance(e, urllib.error.HTTPError):
                try:
                    extra = e.read(240).decode("utf-8", "replace")
                except Exception:
                    log.debug("llm.http_error_body_unreadable", path="fallback")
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

    started = _now()
    local_err = None
    try:
        text = _chat_local(model, messages, max_tokens, timeout)
        log.debug("llm.chat_ok", path="local", chars=len(text),
                  elapsed_s=round(_now() - started, 2))
        return text
    except Exception as e:  # noqa: BLE001 — 主网关挂了，试备用端点
        local_err = e
        log.warn("llm.local_failed", elapsed_s=round(_now() - started, 2),
                 error=str(e)[:300])

    cfg = fallback_config()
    if cfg is None:
        raise local_err
    try:
        text = _chat_fallback(cfg, messages, max_tokens, timeout)
        log.debug("llm.chat_ok", path="fallback", chars=len(text),
                  elapsed_s=round(_now() - started, 2))
        return text
    except Exception as fb_err:  # noqa: BLE001
        log.error("llm.all_endpoints_failed", elapsed_s=round(_now() - started, 2),
                  local=str(local_err)[:200], fallback=str(fb_err)[:200])
        raise RuntimeError(
            "all endpoints failed; local: %s | fallback: %s" % (local_err, fb_err))
