"""LLM 客户端：Provider 链 + 熔断器 + 指数退避 + 结构化输出修复 + 成本入账。

v1 问题（llm.py）：
- 无熔断：网关挂时每轮打满 5 模型 × 420s
- JSON 解析失败整轮作废
- 无 token/成本记录
v2：
- CircuitBreaker：连续 N 次失败熔断 cooldown 秒，半开探测
- 结构化输出：SchemaError 时把错误回灌模型修复（最多 2 次）
- 每次调用写 llm_calls 账本 + 结构化日志
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field
from typing import Any

from geointel.core.errors import LLMCircuitOpenError, LLMError, LLMStructuredOutputError
from geointel.core.store import Store
from geointel.core.utils import extract_json
from geointel.llm.providers import LLMProvider, Usage
from geointel.llm.schema import SchemaError, validate
from geointel.observability.logging import get_logger

log = get_logger("llm")


@dataclass
class CircuitBreaker:
    threshold: int = 5
    cooldown: float = 60.0
    failures: int = 0
    opened_at: float = 0.0

    def allow(self) -> bool:
        if self.failures < self.threshold:
            return True
        if time.monotonic() - self.opened_at >= self.cooldown:
            self.failures = self.threshold - 1  # 半开：放一个请求
            return True
        return False

    def retry_after(self) -> float:
        return max(0.0, self.cooldown - (time.monotonic() - self.opened_at))

    def record(self, ok: bool) -> None:
        if ok:
            self.failures = 0
        else:
            self.failures += 1
            if self.failures >= self.threshold:
                self.opened_at = time.monotonic()


@dataclass
class LLMClient:
    providers: list[LLMProvider]
    store: Store | None = None
    breakers: dict[str, CircuitBreaker] = field(default_factory=dict)
    max_retries: int = 3
    daily_token_budget: int = 0
    _tokens_today: int = 0

    def __post_init__(self) -> None:
        for p in self.providers:
            self.breakers.setdefault(p.name, CircuitBreaker())

    # -- 基础调用 --------------------------------------------------------
    def _call(self, messages: list[dict[str, str]], timeout: int) -> tuple[str, Usage, str, str]:
        if not self.providers:
            # 没配模型时必须明说「缺什么」，不能让调用方拿着 None 继续往下跑
            raise LLMError("没有可用的 LLM provider（检查 llm_gateway / llm_fallback 配置）")
        if not self.budget_left():
            raise LLMError("daily token budget exhausted")
        errors: list[str] = []
        open_breakers: list[CircuitBreaker] = []
        # 所有 provider 都已熔断就直接拒绝，不必逐个空转一轮再报错
        if all(not self.breakers[p.name].allow() for p in self.providers):
            first = self.providers[0].name
            raise LLMCircuitOpenError(first, self.breakers[first].retry_after())
        for provider in self.providers:
            breaker = self.breakers[provider.name]
            if not breaker.allow():
                open_breakers.append(breaker)
                errors.append(f"{provider.name}: circuit open")
                continue
            for attempt in range(1, self.max_retries + 1):
                start = time.monotonic()
                try:
                    text, usage = provider.completion(messages, timeout)
                    latency = int((time.monotonic() - start) * 1000)
                    breaker.record(True)
                    self._ledger(provider.name, provider.model, usage, latency, True)
                    return text, usage, provider.name, provider.model
                except (LLMError, TimeoutError) as exc:
                    latency = int((time.monotonic() - start) * 1000)
                    breaker.record(False)
                    self._ledger(provider.name, provider.model, Usage(), latency, False, str(exc))
                    errors.append(f"{provider.name}#{attempt}: {exc}")
                    log.warning(
                        "llm_attempt_failed",
                        provider=provider.name,
                        attempt=attempt,
                        error=str(exc)[:300],
                    )
                    if attempt < self.max_retries:
                        backoff = min(30.0, 2**attempt) * (0.7 + random.random() * 0.6)
                        time.sleep(backoff)
            if not breaker.allow():
                raise LLMCircuitOpenError(provider.name, breaker.retry_after())
        if open_breakers and len(open_breakers) == len(self.providers):
            raise LLMCircuitOpenError(self.providers[0].name, open_breakers[0].retry_after())
        raise LLMError("all providers failed: " + "; ".join(errors[-3:]))

    def _ledger(  # noqa: PLR0917
        self, provider: str, model: str, usage: Usage, latency_ms: int, ok: bool, error: str = ""
    ) -> None:
        self._tokens_today += usage.prompt_tokens + usage.completion_tokens
        if self.store:
            self.store.record_llm_call(
                provider, model, usage.prompt_tokens, usage.completion_tokens, latency_ms, ok, error
            )

    def budget_left(self) -> bool:
        if not self.daily_token_budget:
            return True
        return self._tokens_today < self.daily_token_budget

    # -- 文本 ------------------------------------------------------------
    def complete(self, system: str, user: str, timeout: int = 420) -> str:
        # 预算闸门在 _call() 里统一检查，这里不再重复
        text, _usage, _p, _m = self._call(
            [{"role": "system", "content": system}, {"role": "user", "content": user}], timeout
        )
        return text

    # -- 结构化输出 ------------------------------------------------------
    def complete_json(
        self,
        system: str,
        user: str,
        schema: dict[str, Any],
        timeout: int = 420,
        repair_attempts: int = 2,
    ) -> dict[str, Any]:
        """要求模型输出符合 schema 的 JSON；失败自动把错误回灌修复。"""
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        last_err = ""
        for i in range(repair_attempts + 1):
            text, _usage, _p, _m = self._call(messages, timeout)
            data = extract_json(text)
            if data is None:
                last_err = "output is not valid JSON"
            else:
                try:
                    validate(data, schema)
                    result: dict[str, Any] = data
                    return result
                except SchemaError as exc:
                    last_err = str(exc)
            log.warning("structured_output_invalid", attempt=i, error=last_err)
            messages = messages[:2] + [
                {"role": "assistant", "content": text[:4000]},
                {
                    "role": "user",
                    "content": (
                        f"你的输出未通过校验：{last_err}\n请只输出符合要求的 JSON，不要任何解释。"
                    ),
                },
            ]
        raise LLMStructuredOutputError(f"failed after {repair_attempts + 1} attempts: {last_err}")

    # -- 观测 ------------------------------------------------------------
    def stats(self, days: int = 7) -> dict[str, Any]:
        if not self.store:
            return {}
        return self.store.llm_stats(days)


def build_client(
    store: Store | None = None, providers: list[LLMProvider] | None = None
) -> LLMClient:
    from geointel.core.config import settings
    from geointel.llm.providers import build_providers

    return LLMClient(
        providers=providers if providers is not None else build_providers(settings),
        store=store,
        daily_token_budget=settings.llm_daily_token_budget,
    )
