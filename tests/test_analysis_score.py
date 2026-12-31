import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import analysis_score as a  # noqa: E402

BODY = """## 2A. 框架诊断
DGS10 4.93%（2026-12-10），r−g 为正。
## 2B. 市场定价与我们的分歧
市场定价 2 年期 4.78%。
## 4. 情景
DGS10 维持 4.6–5.0% 的概率约六成 → 情景 A 45%
较上期变化：上调。
"""
META: dict = {"scenarios": [{"name": "高位维稳", "prob": 45}, {"name": "转向", "prob": 55}],
        "previous_memo": "x",
        "thesis": {"edge": "市场低估期限溢价 [3]",
                   "chain": ["赤字扩大 → 国债供给增加 [1]", "供给增加 → 期限溢价上升 [2]", "期限溢价上升 → 长端收益率上行至 4.9%"],
                   "drivers": [{"variable": "DGS10", "range": "4.6–5.0", "scenario": "高位维稳"},
                               {"variable": "VIX", "range": ">25", "scenario": "转向"}]}}
META_LONG = dict(META, thesis=dict(META["thesis"], chain=[
    "核心通胀 ≥ 0.25% [1] → 缺口维持 [框架] → 鹰派点阵 [2] → 加息 25bp [3] → DFF 4.39% [硬数据]"]))


class T(unittest.TestCase):
    def test_full(self):
        self.assertEqual(a.analysis_score(META, BODY), (100, []))

    def test_short_chain_deducts(self):
        m = dict(META, thesis=dict(META["thesis"], chain=["A → B [1]"]))
        s, d = a.analysis_score(m, BODY)
        self.assertEqual(s, 86)
        self.assertTrue(d)

    def test_long_chain_with_unmarked_tail_ok(self):
        """9 环里 7 环有依据（收尾的「情景 B 成立」无引用）：达标，不扣分。"""
        m = dict(META, thesis=dict(META["thesis"], chain=[
            "通胀 ≥ 0.25% [1] → 缺口维持 [框架] → 鹰派 [2] → 加息 25bp [3] → DFF 4.39% [硬数据]",
            "降温 → 回落 [硬数据] → 压缩 → 情景 B 成立"]))
        self.assertEqual(a.analysis_score(m, BODY), (100, []))

    def test_old_memo(self):
        s, d = a.analysis_score({"scenarios": []}, "## 1. x")
        self.assertEqual(s, 10)
        self.assertTrue(d)

    def test_consensus(self):
        m = dict(META, thesis=dict(META["thesis"], edge="与市场一致"))
        self.assertEqual(a.analysis_score(m, BODY)[0], 85)

    def test_partially_grounded_chain_scores_12(self):
        """≥3 环但只有 3/4 有依据（<80%）：给 12 分并记扣分，不是 20 或 6。"""
        m = dict(META, thesis=dict(META["thesis"],
                                   chain=["A [1] → B [2] → C [3] → D"]))
        s, d = a.analysis_score(m, BODY)
        self.assertEqual(s, 92)
        self.assertTrue(any("部分环节无依据（3/4）" in r for _, r in d))

    def test_single_driver_scores_6(self):
        """驱动变量只有 1 个（或未对应情景）：给 6 分并记扣分。"""
        one = [{"variable": "DGS10", "range": "4.6–5.0", "scenario": "高位维稳"}]
        m = dict(META, thesis=dict(META["thesis"], drivers=one))
        s, d = a.analysis_score(m, BODY)
        self.assertEqual(s, 91)
        self.assertTrue(any("驱动变量少于 2 个" in r for _, r in d))


if __name__ == "__main__":
    unittest.main()
