"""LLM 层测试：熔断 / 重试 / 结构化输出修复 / 成本入账 / schema。"""

from __future__ import annotations

import pytest

from geointel.core.errors import LLMCircuitOpenError, LLMError, LLMStructuredOutputError
from geointel.core.store import Store
from geointel.llm.client import CircuitBreaker, LLMClient
from geointel.llm.providers import FakeProvider, Usage
from geointel.llm.schema import MEMO_SCHEMA, SchemaError, validate


class TestSchema:
    def test_valid_nested(self):
        data = {
            "question": "q",
            "confidence": "high",
            "scenarios": [{"name": "a", "prob": 60}],
            "triggers": [],
            "body": "x",
        }
        assert validate(data, MEMO_SCHEMA) == data

    def test_missing_required(self):
        with pytest.raises(SchemaError, match="missing required"):
            validate({"question": "q"}, MEMO_SCHEMA)

    def test_wrong_type(self):
        with pytest.raises(SchemaError, match="expected"):
            validate(
                {"question": 1, "confidence": "high", "scenarios": [], "triggers": [], "body": ""},
                MEMO_SCHEMA,
            )

    def test_enum_violation(self):
        with pytest.raises(SchemaError, match="not in"):
            validate(
                {
                    "question": "q",
                    "confidence": "certain",
                    "scenarios": [],
                    "triggers": [],
                    "body": "",
                },
                MEMO_SCHEMA,
            )

    def test_range_violation(self):
        with pytest.raises(SchemaError, match="minimum"):
            validate(
                {
                    "question": "q",
                    "confidence": "low",
                    "scenarios": [{"name": "a", "prob": -5}],
                    "triggers": [],
                    "body": "",
                },
                MEMO_SCHEMA,
            )

    def test_path_in_error(self):
        with pytest.raises(SchemaError, match=r"\$\.scenarios\[0\]"):
            validate(
                {
                    "question": "q",
                    "confidence": "low",
                    "scenarios": [{"name": "a", "prob": 500}],
                    "triggers": [],
                    "body": "",
                },
                MEMO_SCHEMA,
            )

    def test_bool_is_not_integer(self):
        with pytest.raises(SchemaError):
            validate(True, {"type": "integer"})


class TestCircuitBreaker:
    def test_closed_initially(self):
        assert CircuitBreaker(threshold=2, cooldown=60).allow()

    def test_opens_after_threshold(self):
        cb = CircuitBreaker(threshold=2, cooldown=9999)
        cb.record(False)
        cb.record(False)
        assert not cb.allow()

    def test_success_resets(self):
        cb = CircuitBreaker(threshold=3, cooldown=9999)
        cb.record(False)
        cb.record(True)
        assert cb.failures == 0 and cb.allow()

    def test_half_open_after_cooldown(self):
        cb = CircuitBreaker(threshold=1, cooldown=0)
        cb.record(False)
        assert cb.allow()

    def test_retry_after(self):
        cb = CircuitBreaker(threshold=1, cooldown=60)
        cb.record(False)
        assert 0 <= cb.retry_after() <= 60


class TestLLMClient:
    def test_complete_returns_text(self):
        client = LLMClient([FakeProvider("hello")])
        assert client.complete("sys", "user") == "hello"

    def test_fallback_to_second_provider(self):
        broken = FakeProvider("x", fail_times=99)
        good = FakeProvider("fallback-ok")
        client = LLMClient([broken, good], max_retries=1)
        assert client.complete("s", "u") == "fallback-ok"

    def test_all_fail_raises(self):
        client = LLMClient(
            [FakeProvider("x", fail_times=99), FakeProvider("y", fail_times=99)], max_retries=1
        )
        with pytest.raises(LLMError):
            client.complete("s", "u")

    def test_circuit_opens_and_fails_fast(self):
        bad = FakeProvider("x", fail_times=99)
        client = LLMClient([bad], max_retries=1, breakers={})
        client.breakers["fake"] = CircuitBreaker(threshold=2, cooldown=9999)
        for _ in range(2):
            with pytest.raises(LLMError):
                client.complete("s", "u")
        calls_before = len(bad.calls)
        with pytest.raises(LLMCircuitOpenError):
            client.complete("s", "u")
        assert len(bad.calls) == calls_before  # 没再打远端

    def test_ledger_records_success_and_failure(self, store: Store):
        client = LLMClient([FakeProvider("ok")], store=store)
        client.complete("s", "u")
        stats = store.llm_stats()
        assert stats["calls"] == 1 and stats["tokens"] == 30

    def test_token_budget_blocks(self, store: Store):
        client = LLMClient([FakeProvider("ok")], store=store, daily_token_budget=1)
        client.complete("s", "u")
        with pytest.raises(LLMError, match="budget"):
            client.complete("s", "u")

    def test_complete_json_valid(self):
        client = LLMClient([FakeProvider('{"relevant": true, "reason": "ok"}')])
        out = client.complete_json("s", "u", {"type": "object", "required": ["relevant"]})
        assert out["relevant"] is True

    def test_complete_json_repairs_after_schema_error(self):
        bad = '{"relevant": "yes"}'
        good = '{"relevant": true, "reason": "fixed"}'
        provider = FakeProvider([bad, good])
        client = LLMClient([provider])
        out = client.complete_json(
            "s",
            "u",
            {
                "type": "object",
                "required": ["relevant", "reason"],
                "properties": {"relevant": {"type": "boolean"}},
            },
        )
        assert out["reason"] == "fixed"
        assert len(provider.calls) == 2  # 第二次带修复反馈

    def test_complete_json_repair_exhausted(self):
        client = LLMClient([FakeProvider("not json at all")])
        with pytest.raises(LLMStructuredOutputError):
            client.complete_json("s", "u", {"type": "object"}, repair_attempts=1)

    def test_complete_json_accepts_fenced(self):
        client = LLMClient([FakeProvider('```json\n{"a": 1}\n```')])
        assert client.complete_json("s", "u", {"type": "object"}) == {"a": 1}

    def test_usage_dataclass(self):
        u = Usage(1, 2)
        assert u.prompt_tokens + u.completion_tokens == 3


class TestDegradation:
    """回归：LLM 降级路径上的两个静默问题。

    1. 没配任何 provider 时 _call 直接抛在 `self.providers[0]` 上（IndexError），
       报错信息没有任何线索。
    2. 预算闸门只在 complete() 里检查，complete_json() 绕过它继续烧 token。
    """

    def test_no_provider_raises_clear_error(self):
        from geointel.core.errors import LLMError
        from geointel.llm.client import LLMClient

        with pytest.raises(LLMError, match="provider"):
            LLMClient(providers=[]).complete("s", "u")

    def test_all_breakers_open_short_circuits(self):
        from geointel.core.errors import LLMCircuitOpenError
        from geointel.llm.client import CircuitBreaker, LLMClient
        from geointel.llm.providers import FakeProvider

        p = FakeProvider("x")
        client = LLMClient(providers=[p])
        client.breakers[p.name] = CircuitBreaker(threshold=1, failures=1, opened_at=1e12)
        with pytest.raises(LLMCircuitOpenError):
            client.complete("s", "u")
        assert p.calls == []  # 熔断期间不该真的发请求

    def test_budget_blocks_complete_json(self):
        from geointel.core.errors import LLMError
        from geointel.llm.client import LLMClient
        from geointel.llm.providers import FakeProvider

        p = FakeProvider('{"ok": true}')
        client = LLMClient(providers=[p], daily_token_budget=1)
        client._tokens_today = 999
        with pytest.raises(LLMError, match="budget"):
            client.complete_json("s", "u", schema={"type": "object"})
        assert p.calls == []
