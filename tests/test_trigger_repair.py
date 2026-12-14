"""生成端的触发器回灌闭环。

全部用假 provider，不需要 LLM 网关——这条闭环在本地就能完整验证。

闭环要守住的三条底线（都写成了测试）：
1. 只修 error，不为 warning 多烧一次调用
2. 修不好就用原稿，绝不因为 triggers 丢掉整篇判断
3. 第二轮没进步就停，不无脑重试
"""

from __future__ import annotations

import json

from geointel.analysis.decide import _trigger_feedback, generate_memo
from geointel.core.models import Item
from geointel.llm.client import LLMClient
from geointel.llm.providers import FakeProvider


def _items(n: int = 3) -> list[Item]:
    return [
        Item(
            id=f"i{i}",
            source="Reuters",
            title=f"Fed officials signal patience on rates {i}",
            summary="通胀回落但就业仍紧。",
            published="2026-12-01T00:00:00+00:00",
        )
        for i in range(n)
    ]


def _memo(triggers: list[dict]) -> str:
    return json.dumps(
        {
            "question": "Fed 未来 90 天是否降息？",
            "confidence": "medium",
            "scenarios": [{"name": "降息", "prob": 55}, {"name": "不动", "prob": 45}],
            "triggers": triggers,
            "forecasts": [],
            "invalidation": "CPI 反弹则失效",
            "body": "## 机制\n\n通胀回落 → 降息空间打开。[1]",
        },
        ensure_ascii=False,
    )


BAD_TRIGGER = {
    "id": "t1",
    "description": "UST 10Y 收益率升破 5.25%",
    "type": "count",  # 错：数值判据必须是 value
    "threshold": 2,
    "keywords": ["UST", "5.25%"],
}
GOOD_TRIGGER = {
    "id": "t1",
    "description": "UST 10Y 收益率升破 5.25%",
    "type": "value",
    "threshold": 5.25,
    "keywords": [],
}


class TestRepairLoop:
    def test_good_triggers_need_no_second_call(self):
        """触发器本来就合规时，只能有一次调用——别白白多花一次。"""
        provider = FakeProvider(_memo([GOOD_TRIGGER]))
        result = generate_memo("Fed 是否降息", _items(), LLMClient([provider]))
        assert result.ok
        assert "triggers_repaired_after_lint" not in (result.issues or [])

    def test_bad_triggers_trigger_regeneration(self):
        """数值判据标成 count → 回灌 → 用修好的版本入库。"""
        client = LLMClient([FakeProvider(_memo([BAD_TRIGGER]))])
        # 第一次返回坏的，第二次返回好的
        client.complete_json = _sequence(
            client.complete_json, [_memo([BAD_TRIGGER]), _memo([GOOD_TRIGGER])]
        )
        result = generate_memo("Fed 是否降息", _items(), client)
        assert result.ok
        assert result.memo["triggers"][0]["type"] == "value"
        assert "triggers_repaired_after_lint" in (result.issues or [])

    def test_unrepairable_keeps_original_memo(self):
        """模型改不好也要保住正文。

        一份 triggers 不完美但正文完整的备忘，远比因为 triggers 被丢弃的
        一无所有有价值。
        """
        client = LLMClient([FakeProvider(_memo([BAD_TRIGGER]))])
        client.complete_json = _sequence(
            client.complete_json,
            [_memo([BAD_TRIGGER]), _memo([BAD_TRIGGER])],  # 第二轮没进步
        )
        result = generate_memo("Fed 是否降息", _items(), client)
        assert result.ok, "不能因为触发器修不好就丢掉整篇判断"
        assert result.memo["body"]
        assert result.memo["triggers"][0]["type"] == "count"  # 原稿保留

    def test_repair_exception_keeps_original(self):
        """回灌过程本身抛异常时，原稿必须保住。"""
        client = LLMClient([FakeProvider(_memo([BAD_TRIGGER]))])
        calls = {"n": 0}
        real = client.complete_json

        def flaky(*a, **kw):
            calls["n"] += 1
            if calls["n"] == 1:
                return real(*a, **kw)
            raise RuntimeError("网关抖了一下")

        client.complete_json = flaky
        result = generate_memo("Fed 是否降息", _items(), client)
        assert result.ok and result.memo["body"]

    def test_only_errors_trigger_repair_not_warnings(self):
        """单关键词只是 warning（不是 error），不该为它多烧一次调用。"""
        warn_only = {
            "id": "t1",
            "description": "AIIB 宣布新的气候贷款",
            "type": "count",
            "threshold": 1,
            "keywords": ["solo"],
        }
        client = LLMClient([FakeProvider(_memo([warn_only]))])
        calls = {"n": 0}
        real = client.complete_json

        def counting(*a, **kw):
            calls["n"] += 1
            return real(*a, **kw)

        client.complete_json = counting
        result = generate_memo("q", _items(), client)
        assert result.ok
        assert calls["n"] == 1
        assert "triggers_repaired_after_lint" not in (result.issues or [])


class TestFeedbackText:
    def test_feedback_names_the_problem(self):
        """反馈必须说清「哪条、什么问题」，否则模型只能瞎改。"""
        from geointel.analysis.trigger_lint import lint_trigger

        findings = lint_trigger(BAD_TRIGGER)
        text = _trigger_feedback(findings)
        assert "t1" in text
        assert "numeric-as-count" in text
        assert "value" in text  # 告诉了它正确做法

    def test_feedback_forbids_vague_words(self):
        from geointel.analysis.trigger_lint import lint_trigger

        text = _trigger_feedback(lint_trigger(BAD_TRIGGER))
        assert "billion" in text and "泛词" in text


def _sequence(original, outputs):
    """让第一次调用返回 outputs[0]，之后返回 outputs[1]（或最后一个）。"""
    state = {"i": 0}

    def fn(*a, **kw):
        i = min(state["i"], len(outputs) - 1)
        state["i"] += 1
        return json.loads(outputs[i])

    return fn
