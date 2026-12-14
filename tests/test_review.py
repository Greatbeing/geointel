"""复盘与周报测试：计分、账本、到期识别、起草否决、周报文本。

全部离线。计分公式与 v1 `score.brier_score` 逐字对齐（差分用例另钉一遍）。
"""

from __future__ import annotations

import json
from datetime import date

import pytest

from geointel.analysis.review import (
    apply_outcome,
    as_date,
    bad_probability_sums,
    brier_score,
    build_rows,
    calibration_stats,
    due_reviews,
    is_early,
    load_outcomes,
    next_review,
    record_outcome,
    save_outcomes,
    top_index,
    upcoming_reviews,
    upcoming_window,
)
from geointel.analysis.review_draft import (
    draft_verdict,
    format_materials,
    needs_human,
    parse_verdict,
    scenario_names,
)
from geointel.analysis.weekly import (
    MAX_MESSAGE_CHARS,
    TRUNCATED_SUFFIX,
    build_webhook_payload,
    build_weekly,
    to_plain_text,
)
from geointel.core.models import Item

TODAY = date(2026, 12, 14)

MEMO = {
    "slug": "fed-path-90d",
    "question": "未来 90 天美联储是否会再降息一次？",
    "memo_date": "2026-12-14",
    "review_date": "2027-03-14",
    "scenarios": [
        {"name": "再降 25bp", "prob": 55},
        {"name": "按兵不动", "prob": 35},
        {"name": "转鹰", "prob": 10},
    ],
}


def _item(i: int = 1, title: str = "Fed signals slower pace of cuts") -> Item:
    return Item(
        id=f"i{i}",
        source="Reuters",
        title=title,
        published="2026-12-10T00:00:00Z",
        summary="core PCE cools",
    )


# ---------------------------------------------------------------- 计分
class TestBrierScore:
    def test_perfect_prediction(self):
        # 概率全押中：Brier 0，校准度 100
        brier, calib = brier_score([1.0, 0.0], 0)
        assert brier == 0.0
        assert calib == 100.0

    def test_worst_prediction(self):
        # 全押错：Brier 1.0（每个场景 (1-0)^2 平均后仍是 1），校准度 50
        brier, calib = brier_score([0.0, 1.0], 0)
        assert brier == 1.0
        assert calib == 50.0

    def test_three_scenario(self):
        # v1 同一个例子：55/35/10 押中第一个
        probs = [0.55, 0.35, 0.10]
        brier, _ = brier_score(probs, 0)
        expected = ((0.55 - 1) ** 2 + 0.35**2 + 0.10**2) / 3
        assert round(brier, 6) == round(expected, 6)

    def test_coverage_failure_none_idx(self):
        # 实际走向不在情景里：所有场景都按未发生算
        probs = [0.55, 0.35, 0.10]
        brier, _ = brier_score(probs, None)
        assert round(brier, 6) == round((0.55**2 + 0.35**2 + 0.10**2) / 3, 6)

    def test_empty_scenarios(self):
        assert brier_score([], 0) == (None, None)

    def test_calibration_never_negative(self):
        # Brier 最大 2（概率 0 时事件发生、概率 1 时事件不发生各算 1，但平均后 ≤1）
        _, calib = brier_score([0.0, 0.0], 0)
        assert calib >= 0.0


class TestTopIndex:
    def test_highest_probability(self):
        assert top_index([0.55, 0.35, 0.10]) == 0
        assert top_index([0.1, 0.9]) == 1

    def test_tie_takes_first(self):
        assert top_index([0.5, 0.5]) == 0

    def test_empty(self):
        assert top_index([]) is None


class TestRecordOutcome:
    def test_correct_scenario_hits_top(self):
        out = record_outcome(MEMO, "再降 25bp")
        assert out["top_hit"] is True
        assert out["coverage_failure"] is False
        assert out["brier"] is not None

    def test_wrong_scenario_misses(self):
        out = record_outcome(MEMO, "转鹰")
        assert out["top_hit"] is False

    def test_none_marks_coverage_failure(self):
        out = record_outcome(MEMO, "none")
        assert out["coverage_failure"] is True
        assert out["top_hit"] is False

    def test_unknown_scenario_raises(self):
        # 不猜、不模糊匹配：录错情景名必须报错
        with pytest.raises(ValueError, match="不在备忘的情景里"):
            record_outcome(MEMO, "降息 50bp")

    def test_unclear_cannot_be_recorded(self):
        with pytest.raises(ValueError):
            record_outcome(MEMO, "unclear")

    def test_empty_scenarios(self):
        out = record_outcome({"scenarios": []}, "none")
        assert out["brier"] is None


# ---------------------------------------------------------------- 日期
class TestAsDate:
    def test_iso(self):
        assert as_date("2027-03-14") == date(2027, 3, 14)

    def test_slash_and_datetime(self):
        assert as_date("2027/03/14") == date(2027, 3, 14)
        assert as_date("2027-03-14T00:00:00Z") == date(2027, 3, 14)

    def test_missing_is_none_not_today(self):
        # 关键：缺值不能回落到"今天"，否则一条录错的备忘立刻变成逾期
        assert as_date("") is None
        assert as_date(None) is None

    def test_garbage_is_none(self):
        assert as_date("garbage") is None


# ---------------------------------------------------------------- 账本
class TestOutcomeLedger:
    def test_roundtrip(self, tmp_path):
        path = tmp_path / "o.json"
        assert save_outcomes({"a": {"brier": 0.1}}, path) is True
        assert load_outcomes(path) == {"a": {"brier": 0.1}}

    def test_missing_empty(self, tmp_path):
        assert load_outcomes(tmp_path / "no.json") == {}

    def test_corrupt_empty(self, tmp_path):
        p = tmp_path / "bad.json"
        p.write_text("{nope")
        assert load_outcomes(p) == {}

    def test_non_dict_entries_dropped(self, tmp_path):
        p = tmp_path / "x.json"
        p.write_text(json.dumps({"a": {"k": 1}, "b": "string"}))
        assert list(load_outcomes(p)) == ["a"]

    def test_save_failure_returns_false(self, tmp_path):
        f = tmp_path / "afile"
        f.write_text("x")
        assert save_outcomes({}, f / "sub" / "o.json") is False

    def test_early_flag(self):
        future = {**MEMO, "review_date": "2027-03-14"}
        assert is_early(future, TODAY) is True
        past = {**MEMO, "review_date": "2026-01-01"}
        assert is_early(past, TODAY) is False

    def test_apply_outcome_marks_early(self):
        out = apply_outcome({**MEMO, "review_date": "2027-03-14"}, "再降 25bp", TODAY)
        assert out["early"] is True
        assert "occurred_at_review_date" in out

    def test_apply_outcome_not_early(self):
        out = apply_outcome({**MEMO, "review_date": "2026-01-01"}, "再降 25bp", TODAY)
        assert out["early"] is False


# ---------------------------------------------------------------- 视图
class TestBuildRows:
    def test_sorted_by_review_date(self):
        memos = [
            {**MEMO, "slug": "b", "review_date": "2027-06-01"},
            {**MEMO, "slug": "a", "review_date": "2027-01-01"},
        ]
        rows = build_rows(memos, {})
        assert [r.slug for r in rows] == ["a", "b"]

    def test_missing_slug_skipped(self):
        assert build_rows([{"question": ""}], {}) == []

    def test_outcome_attached(self):
        rows = build_rows([MEMO], {"fed-path-90d": {"brier": 0.2}})
        assert rows[0].outcome == {"brier": 0.2}
        assert rows[0].pending is False

    def test_top_scenario_and_sum(self):
        r = build_rows([MEMO], {})[0]
        assert r.top_scenario["name"] == "再降 25bp"
        assert r.summed_prob == 100.0


class TestDueAndUpcoming:
    def _rows(self):
        return build_rows(
            [
                {**MEMO, "slug": "past", "review_date": "2026-12-01"},
                {**MEMO, "slug": "today", "review_date": "2026-12-14"},
                {**MEMO, "slug": "soon", "review_date": "2026-12-18"},
                {**MEMO, "slug": "far", "review_date": "2027-06-01"},
            ],
            {},
        )

    def test_due_includes_today_not_future(self):
        due = due_reviews(self._rows(), TODAY)
        assert [r.slug for r in due] == ["past", "today"]

    def test_upcoming_window(self):
        up = upcoming_reviews(self._rows(), TODAY, days=10)
        assert [r.slug for r in up] == ["soon"]

    def test_reviewed_rows_excluded(self):
        rows = build_rows(
            [{**MEMO, "slug": "past", "review_date": "2026-12-01"}], {"past": {"brier": 0.1}}
        )
        assert due_reviews(rows, TODAY) == []

    def test_next_review_selects_earliest_pending(self):
        nxt = next_review(self._rows(), TODAY)
        assert nxt is not None and nxt[1].slug == "soon"

    def test_widened_window_when_no_other_option(self):
        # 只有一份 90 天后的备忘：固定 7 天窗口会完全看不见它
        rows = build_rows([{**MEMO, "slug": "far", "review_date": "2027-03-14"}], {})
        window, widened = upcoming_window(rows, TODAY, days=7)
        assert window == 90
        assert widened is True
        assert len(upcoming_reviews(rows, TODAY, days=window)) == 1

    def test_no_widening_when_within_window(self):
        window, widened = upcoming_window(self._rows(), TODAY, days=10)
        assert window == 10 and widened is False


class TestCalibrationStats:
    def test_empty(self):
        s = calibration_stats([])
        assert s["n_total"] == 0
        assert s["mean_brier"] is None
        assert s["n_reviewed"] == 0

    def test_formal_vs_early(self):
        rows = build_rows(
            [
                {**MEMO, "slug": "a", "review_date": "2026-01-01"},
                {**MEMO, "slug": "b", "review_date": "2026-01-01"},
            ],
            {
                "a": {"brier": 0.2, "calibration": 90.0, "top_hit": True},
                "b": {"brier": 0.8, "calibration": 60.0, "top_hit": False, "early": True},
            },
        )
        s = calibration_stats(rows)
        assert s["n_reviewed"] == 1  # 提前登记不计入正式
        assert s["n_early"] == 1
        assert s["mean_brier"] == 0.2  # 只看正式的
        assert s["top_hit_rate"] == 100.0

    def test_pending_count(self):
        rows = build_rows(
            [MEMO, {**MEMO, "slug": "x", "review_date": "2027-01-01"}],
            {"fed-path-90d": {"brier": 0.1}},
        )
        assert calibration_stats(rows)["n_pending"] == 1

    def test_coverage_failures_counted(self):
        rows = build_rows([MEMO], {"fed-path-90d": {"coverage_failure": True, "brier": 0.3}})
        assert calibration_stats(rows)["coverage_failures"] == 1


class TestBadProbabilitySums:
    def test_flags_incomplete_hand(self):
        memo = {**MEMO, "scenarios": [{"name": "a", "prob": 50}, {"name": "b", "prob": 42}]}
        assert len(bad_probability_sums(build_rows([memo], {}))) == 1

    def test_accepts_complete_hand(self):
        assert bad_probability_sums(build_rows([MEMO], {})) == []

    def test_ignores_no_scenarios(self):
        assert bad_probability_sums(build_rows([{**MEMO, "scenarios": []}], {})) == []


# ---------------------------------------------------------------- 起草
class Stub:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls = 0

    def complete(self, system: str, user: str, timeout: int = 420) -> str:
        self.calls += 1
        return self.reply


class Boom:
    def complete(self, system: str, user: str, timeout: int = 420) -> str:
        raise RuntimeError("down")


class TestParseVerdict:
    NAMES = ["再降 25bp", "按兵不动", "转鹰"]

    def _payload(self, **kw):
        base = {"occurred": "按兵不动", "confidence": "high", "reason": "r", "evidence": [3]}
        base.update(kw)
        return json.dumps(base, ensure_ascii=False)

    def test_valid(self):
        v = parse_verdict(self._payload(), self.NAMES)
        assert v["occurred"] == "按兵不动" and v["evidence"] == [3]

    def test_non_json_degrades_to_unclear(self):
        assert parse_verdict("随便说说", self.NAMES)["occurred"] == "unclear"

    def test_broken_json_degrades(self):
        assert parse_verdict("{broken", self.NAMES)["occurred"] == "unclear"

    def test_unknown_scenario_becomes_unclear(self):
        v = parse_verdict(self._payload(occurred="降息 50bp"), self.NAMES)
        assert v["occurred"] == "unclear"

    def test_prefix_tolerated(self):
        # 模型常把长情景名截断成前缀
        v = parse_verdict(self._payload(occurred="按兵不"), self.NAMES)
        assert v["occurred"] == "按兵不动"

    def test_no_evidence_rejected(self):
        v = parse_verdict(self._payload(evidence=[]), self.NAMES)
        assert v["occurred"] == "unclear"
        assert "没有引用" in v["reason"]

    def test_evidence_in_brackets_parsed(self):
        v = parse_verdict(self._payload(evidence=["[19]", "材料3"]), self.NAMES)
        assert v["evidence"] == [3, 19]

    def test_evidence_from_reason_text(self):
        v = parse_verdict(self._payload(evidence=[], reason="见材料 [4] 与 [7]"), self.NAMES)
        assert v["evidence"] == [4, 7]

    def test_none_needs_evidence_too(self):
        v = parse_verdict(self._payload(occurred="none", evidence=[]), self.NAMES)
        assert v["occurred"] == "unclear"

    def test_bad_confidence_defaults_low(self):
        v = parse_verdict(self._payload(confidence="certain"), self.NAMES)
        assert v["confidence"] == "low"

    def test_reason_truncated(self):
        v = parse_verdict(self._payload(reason="字" * 500), self.NAMES)
        assert len(v["reason"]) <= 300

    def test_negative_evidence_dropped(self):
        v = parse_verdict(self._payload(evidence=[0, -2, 5]), self.NAMES)
        assert v["evidence"] == [5]


class TestDraftVerdict:
    def test_no_items_unclear(self):
        v = draft_verdict(MEMO, [], Stub("{}"))
        assert v["occurred"] == "unclear" and "没有检索" in v["reason"]

    def test_no_client_unclear(self):
        v = draft_verdict(MEMO, [_item()], None)
        assert v["occurred"] == "unclear"

    def test_llm_failure_unclear(self):
        v = draft_verdict(MEMO, [_item()], Boom())
        assert v["occurred"] == "unclear" and "调用失败" in v["reason"]

    def test_successful_draft(self):
        reply = json.dumps(
            {"occurred": "再降 25bp", "confidence": "high", "reason": "x", "evidence": [1]},
            ensure_ascii=False,
        )
        v = draft_verdict(MEMO, [_item()], Stub(reply))
        assert v["occurred"] == "再降 25bp"

    def test_needs_human_rules(self):
        assert needs_human({"occurred": "unclear", "confidence": "high"}) is True
        assert needs_human({"occurred": "再降 25bp", "confidence": "low"}) is True
        assert needs_human({"occurred": "再降 25bp", "confidence": "medium"}) is False


class TestPrompts:
    def test_scenario_names(self):
        assert scenario_names(MEMO) == ["再降 25bp", "按兵不动", "转鹰"]

    def test_format_materials_numbered(self):
        text = format_materials([_item(1), _item(2)])
        assert text.startswith("[1]") and "[2]" in text

    def test_format_materials_empty(self):
        assert "无材料" in format_materials([])


# ---------------------------------------------------------------- 周报
class TestWeekly:
    def _rows(self):
        return build_rows(
            [
                {**MEMO, "slug": "due", "review_date": "2026-12-01", "memo_date": "2026-09-01"},
                {**MEMO, "slug": "new", "review_date": "2027-03-14"},
            ],
            {},
        )

    def test_sections_present(self):
        s = build_weekly(self._rows(), TODAY)
        for header in ("逾期未对账", "本周新判断", "即将到复核日", "对账战绩"):
            assert header in s.text

    def test_overdue_listed_first(self):
        s = build_weekly(self._rows(), TODAY)
        assert s.text.index("逾期未对账") < s.text.index("本周新判断")
        assert "已逾期 13 天" in s.text

    def test_no_reviewed_says_so_honestly(self):
        s = build_weekly(self._rows(), TODAY)
        assert "不编" in s.text  # 没有正式对账时不编数字

    def test_new_memo_in_window(self):
        s = build_weekly(self._rows(), TODAY, days=7)
        assert [r.slug for r in s.new_rows] == ["new"]

    def test_widened_window_disclosed(self):
        # 窗口被放宽必须说出来，否则读者以为「7 天内只有这些」
        s = build_weekly(self._rows(), TODAY, days=7)
        assert "窗口已放宽至 90 天" in s.text

    def test_no_widening_note_when_within_window(self):
        rows = build_rows([{**MEMO, "slug": "soon", "review_date": "2026-12-18"}], {})
        assert "窗口已放宽" not in build_weekly(rows, TODAY, days=7).text

    def test_next_review_hint_when_nothing_upcoming(self):
        # 只有已对账的备忘：没有任何 upcoming，退回提示最近一次
        rows = build_rows(
            [{**MEMO, "slug": "past", "review_date": "2026-11-01"}],
            {"past": {"brier": 0.2, "top_hit": True}},
        )
        s = build_weekly(rows, TODAY, days=7)
        assert "无待复核项" in s.text

    def test_reviewed_listed(self):
        rows = build_rows(
            [{**MEMO, "slug": "a", "review_date": "2026-12-01", "memo_date": "2026-09-01"}],
            {
                "a": {
                    "occurred": "再降 25bp",
                    "top_hit": True,
                    "brier": 0.2,
                    "occurred_at": "2026-12-10T00:00:00+00:00",
                }
            },
        )
        s = build_weekly(rows, TODAY)
        assert "本周已对账" in s.text and "主情景命中" in s.text

    def test_bad_sums_flagged(self):
        memo = {**MEMO, "slug": "bad", "scenarios": [{"name": "a", "prob": 50}]}
        s = build_weekly(build_rows([memo], {}), TODAY)
        assert "概率合计异常" in s.text
        assert "不是 100%" in s.text


class TestWebhookPayload:
    def test_strips_markdown_headers(self):
        assert to_plain_text("# 标题\n正文") == "标题\n正文"

    def test_payload_shape(self):
        p = build_webhook_payload("# 周报\n- a")
        assert p["msg_type"] == "text"
        assert p["content"]["text"].startswith("周报")
        assert not p["content"]["text"].startswith("#")

    def test_truncation(self):
        p = build_webhook_payload("字" * (MAX_MESSAGE_CHARS + 500))
        text = p["content"]["text"]
        assert len(text) <= MAX_MESSAGE_CHARS
        assert text.endswith(TRUNCATED_SUFFIX)

    def test_indented_header_stripped(self):
        assert to_plain_text("  ## 小标题") == "小标题"
