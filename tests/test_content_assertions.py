"""tests/test_content_assertions.py — 内容断言测试（P2 优化）。

测三个此前缺失的关键路径：
  A. forecast.observation — 多点回看取最近的正确点
  B. forecast.resolve     — Brier 数字精度、符号方向（≥ / ≤ / < / >）
  C. render._fmt_brier / render._prob_bars — HTML 渲染数字正确性

这些都是「结果正确」而非「结构存在」的断言。之前测试只验证函数
返回非 None / 某属性存在，不验证具体数字。
"""
import html
import os
import sys
from datetime import date

import unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
class _Approx:
    """Minimal stand-in for pytest.approx so the suite runs under unittest (repo convention)."""

    def __init__(self, value, abs=1e-9):
        self.value = value
        self.abs = abs

    def __eq__(self, other):
        try:
            return abs(other - self.value) <= self.abs
        except TypeError:
            return False

    def __repr__(self):
        return "approx(%r, abs=%r)" % (self.value, self.abs)


def approx(value, abs=1e-9):
    return _Approx(value, abs)


import forecast as fc
import render


# ---------------------------------------------------------------------------
# A. forecast.observation —— 多点回看取最近正确点
# ---------------------------------------------------------------------------

class TestObservationPrecision(unittest.TestCase):
    """每个 case 验证从历史数组里取出的是哪一条以及值是否精确。"""

    def test_picks_closest_before_due(self):
        """三个候选点，日期距到期最近的是 Jan 14，应选它。"""
        hist = [
            ("2027-01-05", 4.10),
            ("2027-01-14", 4.62),  # 最近
            ("2027-01-16", 5.00),  # 在到期后，不能用
        ]
        due = date(2027, 1, 15)
        obs = fc.observation(hist, due)
        assert obs is not None
        assert obs[0] == date(2027, 1, 14)
        assert obs[1] == approx(4.62)

    def test_exact_on_due_date(self):
        """到期日当天有观测，直接用。"""
        hist = [("2027-01-15", 4.90), ("2027-01-14", 4.80)]
        due = date(2027, 1, 15)
        obs = fc.observation(hist, due)
        assert obs[0] == date(2027, 1, 15)
        assert obs[1] == approx(4.90)

    def test_returns_none_beyond_stale_days(self):
        """最近的观测超过 STALE_DAYS 天，返回 None。"""
        hist = [("2026-12-01", 4.5)]  # 离 2027-01-15 超 7 天
        due = date(2027, 1, 15)
        assert fc.observation(hist, due) is None

    def test_returns_none_empty_history(self):
        assert fc.observation([], date(2027, 1, 15)) is None

    def test_ignores_future_entries(self):
        """全部都在到期后，无可用观测。"""
        hist = [("2027-01-16", 5.0), ("2027-01-20", 5.5)]
        assert fc.observation(hist, date(2027, 1, 15)) is None

    def test_uses_latest_within_stale_window(self):
        """STALE_DAYS 内有多个点，应取最近一个。"""
        due = date(2027, 1, 15)
        hist = [
            ("2027-01-09", 4.00),  # 6 天前
            ("2027-01-11", 4.20),  # 4 天前
            ("2027-01-08", 4.10),  # 7 天前 — 刚好等于 STALE_DAYS
        ]
        obs = fc.observation(hist, due, stale_days=7)
        assert obs[0] == date(2027, 1, 11)

    def test_stale_days_boundary_inclusive(self):
        """stale_days=7：距离恰好 7 天应被接受，8 天应被拒绝。"""
        due = date(2027, 1, 15)
        hist7 = [("2027-01-08", 4.5)]   # 7 天前
        hist8 = [("2027-01-07", 4.5)]   # 8 天前
        assert fc.observation(hist7, due, stale_days=7) is not None
        assert fc.observation(hist8, due, stale_days=7) is None


# ---------------------------------------------------------------------------
# B. forecast.resolve —— Brier 数字 & 各种比较算符
# ---------------------------------------------------------------------------

def _f(op=">=", value=4.5, prob=70, due="2027-01-15"):
    return fc.normalize({
        "id": "f1",
        "question": "test",
        "prob": prob,
        "resolution": {"series": "DGS10", "op": op, "value": value, "date": due},
    })


HIST = [("2027-01-14", 4.62), ("2027-01-10", 4.00)]
TODAY_AFTER = date(2027, 1, 20)


class TestResolveBrierPrecision(unittest.TestCase):
    def test_occurred_true_brier_formula(self):
        """prob=70%，发生 → Brier=(0.7-1)²=0.09。"""
        r = fc.resolve(_f(op=">=", value=4.5, prob=70), HIST, TODAY_AFTER)
        assert r["occurred"] is True
        assert r["brier"] == approx(0.09, abs=1e-4)

    def test_occurred_false_brier_formula(self):
        """prob=70%，不发生 → Brier=(0.7-0)²=0.49。"""
        # 阈值设高于所有观测值，使命题为假
        r = fc.resolve(_f(op=">=", value=99.0, prob=70), HIST, TODAY_AFTER)
        assert r["occurred"] is False
        assert r["brier"] == approx(0.49, abs=1e-4)

    def test_perfect_confidence_occurred_zero_brier(self):
        """prob=100%，发生 → Brier=0。"""
        r = fc.resolve(_f(prob=100), HIST, TODAY_AFTER)
        assert r["occurred"] is True
        assert r["brier"] == approx(0.0, abs=1e-4)

    def test_zero_confidence_not_occurred_zero_brier(self):
        """prob=0%，不发生 → Brier=0。"""
        r = fc.resolve(_f(op=">=", value=99.0, prob=0), HIST, TODAY_AFTER)
        assert r["occurred"] is False
        assert r["brier"] == approx(0.0, abs=1e-4)

    def test_lte_operator_occurred(self):
        """≤ 算符：观测值 4.62 ≤ 5.0 → 发生。"""
        r = fc.resolve(_f(op="<=", value=5.0, prob=60), HIST, TODAY_AFTER)
        assert r["occurred"] is True

    def test_lte_operator_not_occurred(self):
        """≤ 算符：观测值 4.62 ≤ 4.0 → 不发生。"""
        r = fc.resolve(_f(op="<=", value=4.0, prob=60), HIST, TODAY_AFTER)
        assert r["occurred"] is False

    def test_lt_operator(self):
        r = fc.resolve(_f(op="<", value=5.0, prob=50), HIST, TODAY_AFTER)
        assert r["occurred"] is True  # 4.62 < 5.0

    def test_gt_operator(self):
        r = fc.resolve(_f(op=">", value=4.6, prob=50), HIST, TODAY_AFTER)
        assert r["occurred"] is True  # 4.62 > 4.6

    def test_gt_operator_at_boundary(self):
        """严格 >：观测值恰好等于阈值 → 不发生。"""
        r = fc.resolve(_f(op=">", value=4.62, prob=50), HIST, TODAY_AFTER)
        assert r["occurred"] is False

    def test_observed_date_is_closest(self):
        """resolve 返回的 observed_date 是取到的那个点，不是到期日。"""
        r = fc.resolve(_f(), HIST, TODAY_AFTER)
        assert r["observed_date"] == "2027-01-14"

    def test_unresolvable_after_stale(self):
        """到期超过 STALE_DAYS 天仍无数据 → unresolvable。"""
        f = _f(due="2027-01-01")
        r = fc.resolve(f, [], date(2027, 1, 20))  # 19 天后
        assert r["status"] == "unresolvable"
        assert r["brier"] is None


# ---------------------------------------------------------------------------
# C. render._fmt_brier — 数字格式正确性
# ---------------------------------------------------------------------------

class TestFmtBrier(unittest.TestCase):
    def test_three_decimal_places(self):
        assert render._fmt_brier(0.155) == "0.155"

    def test_rounds_correctly(self):
        assert render._fmt_brier(1.0 / 3) == "0.333"

    def test_zero(self):
        assert render._fmt_brier(0.0) == "0.000"

    def test_integer(self):
        assert render._fmt_brier(1) == "1.000"

    def test_none_returns_dash(self):
        assert render._fmt_brier(None) == "—"

    def test_string_returns_dash(self):
        assert render._fmt_brier("0.5") == "—"


# ---------------------------------------------------------------------------
# D. render._prob_bars —— HTML 内容正确性
# ---------------------------------------------------------------------------

class TestProbBarsContent(unittest.TestCase):
    def _scenarios(self):
        return [
            {"name": "情景甲", "prob": 55},
            {"name": "情景乙", "prob": 30},
            {"name": "情景丙", "prob": 15},
        ]

    def test_contains_all_scenario_names(self):
        out = render._prob_bars(self._scenarios())
        assert "情景甲" in out
        assert "情景乙" in out
        assert "情景丙" in out

    def test_contains_exact_probabilities(self):
        out = render._prob_bars(self._scenarios())
        assert "55%" in out
        assert "30%" in out
        assert "15%" in out

    def test_bar_width_matches_probability(self):
        """CSS width 属性应与概率数字一致。"""
        out = render._prob_bars(self._scenarios())
        # 55% → width:55%
        assert 'width:55%' in out
        assert 'width:30%' in out
        assert 'width:15%' in out

    def test_probability_clamped_to_100(self):
        """超过 100 的概率被截到 100。"""
        sc = [{"name": "过大情景", "prob": 150}]
        out = render._prob_bars(sc)
        assert "width:100%" in out
        # 显示值仍是原值
        assert "150%" in out

    def test_zero_probability_renders_no_bar(self):
        sc = [{"name": "零概率", "prob": 0}]
        out = render._prob_bars(sc)
        assert "width:0%" in out

    def test_empty_scenarios_fallback_message(self):
        out = render._prob_bars([])
        assert "未记录情景" in out

    def test_none_scenarios_fallback_message(self):
        out = render._prob_bars(None)
        assert "未记录情景" in out

    def test_missing_prob_field_does_not_crash(self):
        sc = [{"name": "缺概率"}]
        out = render._prob_bars(sc)
        # 不崩溃即可；width 应该是 0
        assert "width:0%" in out

    def test_html_escapes_scenario_name(self):
        sc = [{"name": "<script>alert('xss')</script>", "prob": 50}]
        out = render._prob_bars(sc)
        assert "<script>" not in out
        assert html.escape("<script>alert('xss')</script>") in out

    def test_translation_applied(self):
        """tr 字典被应用到情景名。"""
        sc = [{"name": "scenario_a", "prob": 60}]
        out = render._prob_bars(sc, tr={"scenario_a": "情景甲"})
        assert "情景甲" in out
        assert "scenario_a" not in out

    def test_missing_translation_uses_original(self):
        sc = [{"name": "unknown_key", "prob": 40}]
        out = render._prob_bars(sc, tr={"other": "其他"})
        assert "unknown_key" in out


if __name__ == "__main__":
    unittest.main()
