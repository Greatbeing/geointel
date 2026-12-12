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
META = {"scenarios": [{"name": "高位维稳", "prob": 45}, {"name": "转向", "prob": 55}],
        "previous_memo": "x",
        "thesis": {"edge": "市场低估期限溢价 [3]",
                   "chain": ["赤字 → 供给 [1]", "供给 → 期限溢价 [2]", "期限溢价 → 4.9%"],
                   "drivers": [{"variable": "DGS10", "range": "4.6–5.0", "scenario": "高位维稳"},
                               {"variable": "VIX", "range": ">25", "scenario": "转向"}]}}


class T(unittest.TestCase):
    def test_full(self):
        self.assertEqual(a.analysis_score(META, BODY), (100, []))

    def test_old_memo(self):
        s, d = a.analysis_score({"scenarios": []}, "## 1. x")
        self.assertEqual(s, 10)
        self.assertTrue(d)

    def test_consensus(self):
        m = dict(META, thesis=dict(META["thesis"], edge="与市场一致"))
        self.assertEqual(a.analysis_score(m, BODY)[0], 85)


if __name__ == "__main__":
    unittest.main()
