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
import threading
import re
import sys
import time
from dataclasses import dataclass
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

# 熔断器：实现取自 PR #68 的 llm/client.py CircuitBreaker（时钟改为可注入，
# 让测试能推进时间而不真的 sleep）。语义与 #68 一致：连续失败达到 threshold 即打开；
# cooldown 后进入半开——放一个请求探测，成功归零，失败立刻重新打开。
@dataclass
class CircuitBreaker:
    threshold: int = 5
    cooldown: float = 60.0
    failures: int = 0
    opened_at: float = 0.0

    def allow(self):
        if self.failures < self.threshold:
            return True
        if _now() - self.opened_at >= self.cooldown:
            self.failures = self.threshold - 1   # 半开：只放一个请求
            return True
        return False

    def retry_after(self):
        return max(0.0, self.cooldown - (_now() - self.opened_at))

    def record(self, ok):
        if ok:
            self.failures = 0
        else:
            self.failures += 1
            if self.failures >= self.threshold:
                self.opened_at = _now()


# model -> CircuitBreaker。进程内共享：一轮任务里熔断状态要跨调用保持。
_BREAKERS: dict = {}

_sleep = time.sleep
_now = time.monotonic


def _breaker(model):
    breaker = _BREAKERS.get(model)
    if breaker is None:
        breaker = CircuitBreaker(threshold=CIRCUIT_FAILS, cooldown=CIRCUIT_COOLDOWN)
        _BREAKERS[model] = breaker
    return breaker


def reset_circuit():
    """清空熔断状态（测试用）。"""
    _BREAKERS.clear()


def circuit_state():
    """熔断快照（测试与排障用）；只列有失败记录的模型。"""
    return {m: {"fails": b.failures,
                "open": b.failures >= b.threshold and _now() - b.opened_at < b.cooldown}
            for m, b in _BREAKERS.items() if b.failures}


def _circuit_open(model):
    return not _breaker(model).allow()


def _record_fail(model):
    breaker = _breaker(model)
    breaker.record(False)
    if breaker.failures >= breaker.threshold:
        log.warn("llm.circuit_open", model=model, fails=breaker.failures,
                 cooldown_s=round(breaker.cooldown, 1))


def _record_ok(model):
    breaker = _BREAKERS.get(model)
    if breaker is None:
        return
    had_failures = breaker.failures
    breaker.record(True)
    if had_failures:
        log.info("llm.circuit_closed", model=model)


# ---- 调用账本与每日 token 预算（实现取自 PR #68 的 _ledger / budget_left）----
LEDGER_ENV = "GEOINTEL_LLM_LEDGER"
_tokens_today = 0
# 并发调用时账本写要在锁内：sqlite 多线程同时写会 database is locked
_LEDGER_LOCK = threading.Lock()


def _ledger_enabled():
    raw = (os.environ.get(LEDGER_ENV) or "").strip().lower()
    return raw not in ("0", "off", "false", "no")


def daily_token_budget():
    """每日 token 上限；0 表示不限制。每次读环境变量，便于测试与临时放宽。"""
    try:
        return int(os.environ.get("GEOINTEL_LLM_DAILY_TOKENS", "0") or 0)
    except ValueError:
        return 0


def budget_left():
    cap = daily_token_budget()
    return True if not cap else _tokens_today < cap


def _record_usage(provider, model, prompt_tokens, completion_tokens,
                  latency_ms, ok, error=""):
    """记一次调用。账本写失败绝不能影响主流程，所以整体吞掉并记 debug。"""
    global _tokens_today
    _tokens_today += int(prompt_tokens or 0) + int(completion_tokens or 0)
    if not _ledger_enabled():
        return
    try:
        import store
        with _LEDGER_LOCK:
            store.record_llm_call(provider, model, prompt_tokens, completion_tokens,
                                  latency_ms, ok, error)
    except Exception as exc:  # noqa: BLE001 — 账本失败不影响调用
        log.debug("llm.ledger_write_failed", error=str(exc)[:200])


def llm_stats(days=7):
    """近 days 天的调用/用量统计（透传 store.llm_stats，账本不可用返回空）。"""
    try:
        import store
        return store.llm_stats(days)
    except Exception as exc:  # noqa: BLE001
        log.debug("llm.stats_unavailable", error=str(exc)[:200])
        return {}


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


def _offline():
    """GEOINTEL_LLM_OFFLINE=1 时禁止任何真实 HTTP。

    这是给测试用的：以前漏 mock 会真连网关，按「5 模型 × 420s」挂到 70 分钟
    才失败；现在一秒内报出清晰错误。
    """
    raw = (os.environ.get("GEOINTEL_LLM_OFFLINE") or "").strip().lower()
    return raw not in ("", "0", "off", "false", "no")


def _post(url, headers, payload, timeout):
    if _offline():
        raise RuntimeError("LLM offline (GEOINTEL_LLM_OFFLINE=1): " + url)
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8", "replace"))
    choice = (data.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    usage = data.get("usage") or {}
    # prompt_tokens 塞进 detail 而不是加长返回元组：既有调用方与测试都按 4 元组 mock。
    detail = dict(usage.get("completion_tokens_details") or {})
    detail["prompt_tokens"] = usage.get("prompt_tokens")
    return ((msg.get("content") or "").strip(), choice.get("finish_reason"),
            usage.get("completion_tokens"), detail)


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
    if not budget_left():
        raise RuntimeError("daily token budget exhausted (GEOINTEL_LLM_DAILY_TOKENS)")
    errors = []
    deadline = _now() + float(budget_seconds if budget_seconds is not None else TOTAL_BUDGET)
    models = [model] if model else list(MODELS)
    for index, m in enumerate(models):
        if _circuit_open(m):
            wait = _breaker(m).retry_after()
            errors.append("%s: circuit open, retry in %.0fs" % (m, wait))
            log.warn("llm.skip_circuit_open", model=m, retry_after_s=round(wait, 1))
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
                _record_usage("local-gateway", m, 0, 0, int((_now() - started) * 1000), False,
                              "%s %s" % (type(e).__name__, extra[:160]))
                errors.append(f"{m}@{budget}: {type(e).__name__} {extra[:160]}")
                log.warn("llm.model_failed", model=m, budget=budget,
                         timeout_s=round(eff_timeout, 1),
                         elapsed_s=round(_now() - started, 2),
                         error=type(e).__name__, detail=extra[:160])
                break
            if text:
                _record_ok(m)
                _record_usage("local-gateway", m, detail.get("prompt_tokens") or 0, used or 0,
                              int((_now() - started) * 1000), True)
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
        # 离线模式下每个模型都是瞬间抛同一个 offline 错，再睡退避只是白等
        # （测试里未注入 chat 的 resolve() 会因此每次多花 2.5s）。
        if index < len(models) - 1 and RETRY_JITTER > 0 and not _offline():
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
    """单轮文本补全：主网关多模型轮转，全挂再试备用端点。"""
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    return _chat_messages(messages, model=model, timeout=timeout, max_tokens=max_tokens)


def _chat_messages(messages, model=None, timeout=DEFAULT_TIMEOUT, max_tokens=16000):
    """按 messages 补全（chat 与 chat_json 共用，修复循环需要追加消息）。"""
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


# ---- 结构化输出：提取 + 修复重试 -------------------------------------------
# 修复循环的思路取自 PR #68 的 LLMClient.complete_json：JSON 不合规时把
# 校验错误回灌给模型再要一次，而不是从头把整个 prompt 重问一遍。

_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.S)


class StructuredOutputError(RuntimeError):
    """修复重试后仍拿不到合规 JSON。"""


def _scan_json(text):
    r"""扫描第一个括号平衡的 {...} 或 [...] 并解析；失败返回 None。

    v1 原来的正则 `\{.*\}` 是贪婪匹配，输出里出现两个对象时整体解析失败。
    这里按深度扫描并跳过字符串内的括号，能取到第一个完整对象。
    """
    start = None
    depth = 0
    in_str = False
    esc = False
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            if depth == 0:
                start = i
            depth += 1
        elif ch in "}]" and depth > 0:
            depth -= 1
            if depth == 0 and start is not None:
                chunk = text[start:i + 1]
                try:
                    return json.loads(chunk)
                except ValueError:
                    # 模型常写尾逗号（{"a": 1,}）：去掉再试一次，仍失败才放弃
                    try:
                        return json.loads(re.sub(r",\s*([}\]])", r"\1", chunk))
                    except ValueError:
                        start = None
    return None


def extract_json_block(text):
    """从模型回复里取第一个可解析的 JSON 对象/数组；取不到返回 None。"""
    if not text:
        return None
    for match in _FENCE_RE.finditer(text):
        data = _scan_json(match.group(1))
        if data is not None:
            return data
    return _scan_json(text)


def _dead_letter(kind, payload, reason):
    """救不回来的输出留证；死信写失败绝不能盖掉原本的异常。"""
    try:
        import store
        store.add_dead_letter(kind, payload, reason)
    except Exception as exc:  # noqa: BLE001
        log.debug("llm.dead_letter_write_failed", error=str(exc)[:200])


def chat_json(prompt, system=None, check=None, model=None, timeout=DEFAULT_TIMEOUT,
              max_tokens=16000, repair_attempts=2, kind="llm.structured_output",
              return_raw=False):
    """要模型输出 JSON；不合规就把错误回灌修复，最多 repair_attempts 次重试。

    check(data) -> (ok, 原因)：领域判据（如「≥2 个情景且有触发条件」）。
    不传则只要求「能解析成 JSON 对象/数组」。

    重试用尽仍不合规：写死信留证原始输出，再抛 StructuredOutputError。
    return_raw=True 时返回 (data, 模型最后一次的原文)——调用方要用正文，
    比如 decide 拿它算接地分、分析分并写进备忘录。
    """
    base = []
    if system:
        base.append({"role": "system", "content": system})
    base.append({"role": "user", "content": prompt})

    messages = list(base)
    last_err = ""
    last_text = ""
    for attempt in range(repair_attempts + 1):
        last_text = _chat_messages(messages, model=model, timeout=timeout,
                                   max_tokens=max_tokens)
        data = extract_json_block(last_text)
        if data is None:
            last_err = "输出里没有可解析的 JSON 对象"
        else:
            ok, reason = True, ""
            if check is not None:
                ok, reason = check(data)
            if ok:
                if attempt:
                    log.info("llm.structured_output_repaired", attempt=attempt)
                return (data, last_text) if return_raw else data
            last_err = reason or "结构不合规"
        log.warn("llm.structured_output_invalid", attempt=attempt,
                 error=str(last_err)[:200])
        if attempt < repair_attempts:
            messages = base + [
                {"role": "assistant", "content": (last_text or "")[:4000]},
                {"role": "user", "content":
                    "你上面的输出没通过校验：%s\n"
                    "请只输出修正后的 JSON 代码块（```json ... ```），"
                    "不要任何解释、前后缀或多余对象。" % last_err},
            ]
    _dead_letter(kind, last_text, last_err)
    raise StructuredOutputError(
        "structured output failed after %d attempts: %s"
        % (repair_attempts + 1, last_err))

def _main(argv=None):
    """python3 llm.py [天数] —— 打印近 N 天的调用/token/延迟统计。"""
    import argparse
    ap = argparse.ArgumentParser(description="查看 LLM 调用账本（token 用量与失败率）")
    ap.add_argument("--days", type=int, default=7, help="统计最近多少天（默认 7）")
    args = ap.parse_args(argv)
    stats = llm_stats(args.days)
    if not stats:
        print("账本不可用（检查 GEOINTEL_DB 与 store 模块）")
        return 1
    print("近 %d 天：%d 次调用 · %d token · 失败 %d · 平均延迟 %d ms"
          % (stats["days"], stats["calls"], stats["tokens"],
             stats["failures"], stats["avg_latency_ms"]))
    for row in stats["by_model"]:
        print("  %-40s %4d 次  %8d token  失败 %d"
              % (row["model"] or "(未记录)", row["calls"], row["tokens"], row["failures"]))
    try:
        import store
        dead = store.dead_letter_count(args.days)
    except Exception:  # noqa: BLE001
        dead = None
    if dead:
        print("死信（结构化输出救不回来）：%d 条 —— 见 dead_letters 表" % dead)
    return 0


if __name__ == "__main__":
    sys.exit(_main())
