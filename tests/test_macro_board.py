"""宏观研究台：判断 → 结局 → 硬数据 → 情报，不是链接墙。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import render  # noqa: E402
from render.macro import _macro_judgement_cards, _macro_settlement, _prob_bars  # noqa: E402


def entry(name, question, scenarios, day="2026-12-10"):
    return {"name": name, "question": question, "day": day,
            "conf": "中", "score": 100,
            "extra": {"scenarios": scenarios, "review_date": "2027-03-10"},
            "url": render.href("/decisions/%s.html" % name)}


class MacroBoardTest(unittest.TestCase):
    def test_prob_bars_use_translation_and_clamp(self):
        out = _prob_bars(
            [{"name": "US Rate Plateau", "prob": 45},
             {"name": "避险", "prob": "30"}],
            {"US Rate Plateau": "美国利率平台期"})
        self.assertIn("美国利率平台期", out)
        self.assertIn("width:45%", out)
        self.assertIn("30%", out)

    def test_judgement_cards_only_active_and_show_probabilities(self):
        entries = [entry("2026-12-10-sovereign-fiscal-external-90d", "主权财政判断",
                         [{"name": "基准", "prob": 60}, {"name": "冲击", "prob": 40}]),
                   entry("2026-11-11-chips-export-control", "退役题",
                         [{"name": "A", "prob": 100}])]
        out = _macro_judgement_cards(entries, {"sovereign-fiscal-external-90d"})
        self.assertIn("主权财政判断", out)
        self.assertNotIn("退役题", out)
        self.assertIn("60%", out)
        self.assertIn("sc-bar", out)

    def test_settlement_pending_shows_next_review_not_brier(self):
        rows = [{"memo": "2026-12-10-sovereign-fiscal-external-90d",
                 "memo_date": "2026-12-10", "question": "主权外债与汇率风险",
                 "review_date": "2027-03-10", "outcome": None}]
        out = _macro_settlement(rows, {})
        self.assertIn("待对账 <strong>1</strong> 份", out)
        self.assertIn("2027-03-10", out)
        self.assertIn("系统不猜", out)

    def test_settlement_reviewed_shows_outcome(self):
        rows = [{"memo": "2026-11-11-fed-hike-90d", "memo_date": "2026-11-11",
                 "question": "利率路径与汇率", "review_date": "2026-12-15",
                 "scenarios": [{"name": "加息", "prob": 55},
                               {"name": "暂停", "prob": 45}],
                 "outcome": {"occurred": "加息", "brier": 0.405,
                             "top_hit": True}}]
        out = _macro_settlement(rows, {}, {"加息": "继续加息"})
        self.assertIn("已对账 <strong>1</strong> 份", out)
        self.assertIn("继续加息", out)
        self.assertIn("Brier 0.405", out)
        self.assertIn("命中", out)


if __name__ == "__main__":
    unittest.main()