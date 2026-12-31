"""tests/test_calibration_quality.py — P4 校准置信区间与样本不足警告测试。

覆盖：
  A. score.wilson_interval —— 数学正确性、边界、小样本
  B. score.calibration_verdict —— 样本不足阈值、足够时返回 None
  C. score.brier_skill_score —— 已有 test_brier_range.py 覆盖基础，
     这里补「跨情景数时 BSS 的正确计算」
  D. render.build_track_record —— 包含样本不足警告字符串
  E. ledger_view.calibration_table —— Wilson CI 在 HTML 中出现
"""
import os
import sys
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


import score
import render
import ledger_view


# ---------------------------------------------------------------------------
# A. wilson_interval
# ---------------------------------------------------------------------------

class TestWilsonInterval(unittest.TestCase):
    def test_fifty_percent_symmetric(self):
        """50/100 时 CI 应该关于 0.5 对称。"""
        lo, hi = score.wilson_interval(50, 100)
        assert approx(lo + hi, abs=1e-6) == 1.0

    def test_zero_successes(self):
        """0 次成功 → lo 应该在 0 附近（Wilson 不会给出负值）。"""
        lo, hi = score.wilson_interval(0, 20)
        assert lo >= 0
        assert lo < hi

    def test_all_successes(self):
        """全成功 → hi 应该在 1 附近且不超过 1。"""
        lo, hi = score.wilson_interval(10, 10)
        assert hi <= 1.0
        assert lo < hi

    def test_total_zero_returns_none(self):
        assert score.wilson_interval(0, 0) is None

    def test_total_negative_returns_none(self):
        assert score.wilson_interval(5, -1) is None

    def test_total_none_returns_none(self):
        assert score.wilson_interval(5, None) is None

    def test_lo_less_than_hi(self):
        """任何合法输入下 lo < hi。"""
        for n, k in [(5, 1), (10, 7), (100, 50), (3, 3), (3, 0)]:
            lo, hi = score.wilson_interval(k, n)
            assert lo < hi, f"n={n}, k={k}: lo={lo} >= hi={hi}"

    def test_width_decreases_with_sample_size(self):
        """更大的样本 → 更窄的区间。"""
        lo10, hi10 = score.wilson_interval(5, 10)
        lo100, hi100 = score.wilson_interval(50, 100)
        assert (hi10 - lo10) > (hi100 - lo100)

    def test_values_in_range(self):
        """lo 和 hi 都在 [0, 1]。"""
        for n, k in [(1, 0), (1, 1), (50, 25), (200, 198)]:
            lo, hi = score.wilson_interval(k, n)
            assert 0 <= lo <= 1
            assert 0 <= hi <= 1


# ---------------------------------------------------------------------------
# B. calibration_verdict
# ---------------------------------------------------------------------------

class TestCalibrationVerdict(unittest.TestCase):
    def test_zero_reviewed_has_verdict(self):
        v = score.calibration_verdict(0)
        assert v is not None
        assert "0" in v

    def test_nine_reviewed_has_verdict(self):
        v = score.calibration_verdict(9)
        assert v is not None
        assert "9" in v
        assert "10" in v  # 门槛

    def test_ten_reviewed_no_verdict(self):
        assert score.calibration_verdict(10) is None

    def test_hundred_reviewed_no_verdict(self):
        assert score.calibration_verdict(100) is None

    def test_none_reviewed_has_verdict(self):
        v = score.calibration_verdict(None)
        assert v is not None

    def test_verdict_mentions_remaining_gap(self):
        v = score.calibration_verdict(3)
        assert "7" in v  # 还差 7 份


# ---------------------------------------------------------------------------
# C. brier_skill_score (cross-n)
# ---------------------------------------------------------------------------

class TestBrierSkillScoreCrossN(unittest.TestCase):
    def test_3_scenarios_uniform_bss_zero(self):
        """3 情景均匀时 Brier = (1-1/3)/3 = 2/9；BSS 应等于 0。"""
        import score
        b = score.uniform_brier(3)
        bss = score.brier_skill_score(b, 3)
        assert approx(bss, abs=1e-9) == 0.0

    def test_better_than_uniform_positive_bss(self):
        import score
        b = score.uniform_brier(3) * 0.5  # 比无信息好一倍
        bss = score.brier_skill_score(b, 3)
        assert bss > 0

    def test_worse_than_uniform_negative_bss(self):
        import score
        b = score.uniform_brier(3) * 2.0  # 比无信息差一倍
        bss = score.brier_skill_score(b, 3)
        assert bss < 0


# ---------------------------------------------------------------------------
# D. render.build_track_record — 样本不足警告出现在 HTML 中
# ---------------------------------------------------------------------------

class TestBuildTrackRecordWarning(unittest.TestCase):
    def _make_reviewed_row(self, stem, occurred="情景甲", brier=0.2):
        return {
            "memo": stem,
            "memo_date": "2026-11-01",
            "question": "测试问题",
            "review_date": "2027-02-01",
            "scenarios": [
                {"name": "情景甲", "prob": 55},
                {"name": "情景乙", "prob": 45},
            ],
            "outcome": {
                "occurred": occurred,
                "brier": brier,
                "top_hit": True,
                "coverage_failure": False,
                "calibration": 80.0,
                "scored_at": "2027-02-01T00:00:00",
            },
        }

    def test_warning_present_when_few_reviewed(self):
        """1 份已复盘 → 页面里应含样本不足警告。"""
        rows = [self._make_reviewed_row("test-memo-001")]
        html_out = render.build_track_record(rows, {})
        assert "样本仅" in html_out or "尚不足" in html_out

    def test_no_warning_when_enough_reviewed(self):
        """10 份已复盘 → 不应出现样本不足警告。"""
        rows = [self._make_reviewed_row(f"test-memo-{i:03d}") for i in range(10)]
        html_out = render.build_track_record(rows, {})
        assert "尚不足以说明校准能力" not in html_out

    def test_bss_appears_in_html_when_reviewed(self):
        """有已复盘行 → BSS 字样应出现在 HTML 中。"""
        rows = [self._make_reviewed_row(f"memo-{i}") for i in range(3)]
        html_out = render.build_track_record(rows, {})
        assert "BSS" in html_out or "无信息" in html_out


# ---------------------------------------------------------------------------
# E. ledger_view.calibration_table — Wilson CI 在 HTML 中
# ---------------------------------------------------------------------------

def _lv_row(prob, occurred):
    return {
        "prob": prob,
        "settled": {"status": "resolved", "occurred": occurred},
    }


class TestCalibrationTableWilsonCI(unittest.TestCase):
    def test_fewer_than_5_shows_note(self):
        rows = [_lv_row(70, True)] * 4
        out = ledger_view.calibration_table(rows)
        assert "已结算 4" in out

    def test_5_or_more_shows_table(self):
        rows = [_lv_row(70, i % 2 == 0) for i in range(8)]
        out = ledger_view.calibration_table(rows)
        assert "<table" in out

    def test_wilson_ci_appears_in_table(self):
        """每个非空概率档都应包含 Wilson CI 标注。"""
        rows = [_lv_row(70, i % 2 == 0) for i in range(10)]
        out = ledger_view.calibration_table(rows)
        assert "CI" in out or "95%" in out

    def test_sample_warning_in_table_when_few_done(self):
        """5-9 份已结算时，校准表里仍应包含样本不足警告。"""
        rows = [_lv_row(70, i % 3 == 0) for i in range(7)]
        out = ledger_view.calibration_table(rows)
        assert "⚠" in out or "样本仅" in out or "尚不足" in out

    def test_no_sample_warning_when_enough(self):
        """10 份已结算 → 不应出现样本不足警告。"""
        rows = [_lv_row(70, i % 2 == 0) for i in range(10)]
        out = ledger_view.calibration_table(rows)
        assert "尚不足以说明校准能力" not in out


if __name__ == "__main__":
    unittest.main()
