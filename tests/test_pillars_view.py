import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pillars_view  # noqa: E402
import taxonomy  # noqa: E402


class TestPillarsView(unittest.TestCase):
    def setUp(self):
        self.qp = pillars_view.question_pillars()

    def test_question_pillars_cover_all(self):
        # 题池会动态补题（每题做满 2 版退役、池空时 LLM 出新题），不再固定 10 题
        self.assertGreaterEqual(len(self.qp), 10)
        self.assertEqual(set(self.qp.values()) | {"offtopic"}, set(taxonomy.PILLARS))

    def test_group_and_body(self):
        entries = [{"name": "2026-12-01-global-yield-curve-90d", "question": "曲线问题",
                    "day": "2026-12-01", "url": "/d.html",
                    "extra": {"scenarios": [{"name": "陡峭化", "prob": 60}], "review_date": "2027-03-01"}}]
        rows = [{"memo": "2026-09-01-ifi-rates-fx-90d", "outcome": {"top_hit": True, "brier": 0.2}},
                {"memo": "2026-09-05-ifi-rates-fx-90d", "outcome": None}]
        g = pillars_view.group(entries, rows, [], self.qp)
        self.assertNotIn("offtopic", g)
        self.assertEqual(len(g["rates"]["judgements"]), 1)
        self.assertEqual((g["fx"]["reviewed"], g["fx"]["hits"]), (1, 1))
        h = pillars_view.body(g)
        self.assertIn("陡峭化 60%", h)
        self.assertIn("平均 Brier 0.200", h)
        self.assertIn("8 条主线 · 1 条已有判断", pillars_view.summary_line(g))

    def test_empty_inputs(self):
        g = pillars_view.group(None, None, None, {})
        self.assertIn("暂无备忘录", pillars_view.body(g))

    def test_missing_questions_file(self):
        self.assertEqual(pillars_view.question_pillars("no/such.json"), {})


if __name__ == "__main__":
    unittest.main()
