"""Brier 的量程与校准度换算：守住「0 分真的是 0 分」。

## 背景：这条测试是修 bug 留下的

原实现 `calibration = 100*(1 - brier/2)`，那个 `/2` 来自**二分类**的 Brier
上界 2。但这里 brier 已经除以情景数 n，量程是 [0, 1]（n≥2 时最坏 2/n）。
套上 `/2` 之后：

- 二分类完全押错 → brier 1.0 → 校准度 **50**（不是 0）
- 5 个情景全错（均匀分布）→ 校准度 **92**

于是「校准 92 分」既可能是一份几乎全错的备忘，也可能是近乎完美的一份，
这个数字失去了全部解释力。本文件把正确的量程语义钉死。

## 关于 brier 除以 n

`(1/n)Σ(p_i-o_i)²` 是**标准的多分类 Brier**：n=2 时退化为二分类 (p-o)²。
均匀分布（无信息）时应等于 (1-1/n)/n —— 这里逐位验证，防止有人「顺手
改成求和」把口径改坏。注意原始 brier 随情景数变化，跨情景数比较应当用
Brier Skill Score，而不是直接比原始值。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import score  # noqa: E402


class CalibrationRangeTest(unittest.TestCase):
    def test_perfect_prediction_is_100(self):
        brier, calib = score.brier_score([0.0, 1.0], 1)
        self.assertEqual(brier, 0.0)
        self.assertEqual(calib, 100.0)

    def test_completely_wrong_binary_is_zero_not_fifty(self):
        # 修 bug 的核心断言：原来是 50
        brier, calib = score.brier_score([1.0, 0.0], 1)
        self.assertAlmostEqual(brier, 1.0)
        self.assertEqual(calib, 0.0, "完全押错必须是 0 分，不能是 50")

    def test_uniform_forecast_never_looks_good(self):
        # 5 个情景均匀分布（等于没有信息）且押中一个：不该显示 92 分
        brier, calib = score.brier_score([0.2] * 5, 0)
        self.assertAlmostEqual(brier, 0.16)
        self.assertAlmostEqual(calib, 84.0)
        self.assertLess(calib, 90.0, "无信息的均匀分布不该拿到 90 分以上")

    def test_calibration_decreases_as_brier_grows(self):
        # 校准度是 brier 的反向指标：brier 越大，校准度越低
        prev = 101.0
        for b in (0.0, 0.2, 0.5, 0.8, 1.0):
            c = score.calibration_from_brier(b)
            self.assertLess(c, prev, "brier=%.1f 时校准度没有下降" % b)
            prev = c

    def test_none_brier_yields_none_calibration(self):
        self.assertIsNone(score.calibration_from_brier(None))

    def test_calibration_never_negative(self):
        # brier 理论上界是 1，但防止上游传入 >1 时算出负分
        self.assertEqual(score.calibration_from_brier(1.4), 0.0)


class BrierNormalizationTest(unittest.TestCase):
    """brier 除以 n 是正确的，不是 bug——别改成求和。"""

    def test_binary_degenerates_to_classic_formula(self):
        for p, o in ((0.9, True), (0.3, False), (0.5, True)):
            idx = 0 if o else 1
            brier, _ = score.brier_score([p, 1.0 - p], idx)
            self.assertAlmostEqual(brier, (p - (1.0 if o else 0.0)) ** 2, places=10)

    def test_uniform_matches_theory(self):
        # 无信息预测的期望 Brier = (1-1/n)/n
        for n in (2, 3, 5, 7):
            brier, _ = score.brier_score([1.0 / n] * n, 0)
            self.assertAlmostEqual(brier, (1 - 1.0 / n) / n, places=10)

    def test_worst_case_is_two_over_n(self):
        for n in (2, 3, 5):
            worst = [1.0] + [0.0] * (n - 1)
            brier, _ = score.brier_score(worst, n - 1)
            self.assertAlmostEqual(brier, 2.0 / n, places=10)

    def test_out_of_scenarios_is_not_rewarded(self):
        """实际走向不在情景里（none）：不该比「押错主情景」分数更好。

        两边 brier 量级接近是数学事实（都近似 Σp²），但语义完全不同——
        所以 coverage_failure 必须单独标记，不能只看分数。这里只守住
        「不会算出 0 或负数」这个量程性质。
        """
        brier, calib = score.brier_score([0.45, 0.35, 0.20], None)
        self.assertGreater(brier, 0.0)
        self.assertIsNotNone(calib)


class SkillScoreTest(unittest.TestCase):
    """Brier Skill Score：相对「均匀猜测」基准的可比技能指标。"""

    def test_uniform_baseline_matches_expected(self):
        # n 个情景等概率时的期望 Brier = (1-1/n)/n
        for n in (2, 3, 5, 7):
            self.assertAlmostEqual(score.uniform_brier(n), (1 - 1.0 / n) / n, places=12)

    def test_uniform_forecast_has_zero_skill(self):
        # 均匀猜测本身：brier == 基准 → BSS == 0
        for n in (2, 3, 5):
            brier, _ = score.brier_score([1.0 / n] * n, 0)
            self.assertAlmostEqual(score.brier_skill_score(brier, n), 0.0, places=9)

    def test_perfect_forecast_is_100_percent(self):
        brier, _ = score.brier_score([0.0, 1.0], 1)
        self.assertEqual(score.brier_skill_score(brier, 2), 1.0)

    def test_worse_than_uniform_is_negative(self):
        # 全押错（二元）：brier 1.0 vs 基准 0.25 → BSS = -3
        self.assertAlmostEqual(score.brier_skill_score(1.0, 2), -3.0)

    def test_none_or_bad_n_returns_none(self):
        self.assertIsNone(score.brier_skill_score(None, 3))
        self.assertIsNone(score.brier_skill_score(0.1, 1))
        self.assertIsNone(score.brier_skill_score(0.1, 0))

    def test_review_stats_include_bss(self):
        import review
        rows = [{"memo": "a", "review_date": "2026-12-15",
                 "scenarios": [{"name": "x", "prob": 60}, {"name": "y", "prob": 40}],
                 "outcome": {"brier": 0.16, "top_hit": True, "coverage_failure": False}}]
        st = review.calibration_stats(rows)
        # 基准 0.25，brier 0.16 → 1 - 0.64 = 36%
        self.assertAlmostEqual(st["mean_bss"], 36.0, places=1)


if __name__ == "__main__":
    unittest.main()