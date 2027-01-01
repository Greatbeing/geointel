"""到期待复盘区块：提醒与自动建议必须落在站面上。

为什么单独测：这台部署没配 webhook，飞书推送那条路是关的。
如果站面上也没有提示，「到期自动提醒」就等于不存在——
这正是本次改动要修的问题。
"""
import json
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from render.track_record import _due_reviews_block  # noqa: E402
import review_draft  # noqa: E402


def _row(stem, days_from_now, question="问题？", outcome=None):
    return {"memo": stem,
            "review_date": (date.today() + timedelta(days=days_from_now)).isoformat(),
            "question": question, "outcome": outcome}


def _draft(dirpath, stem, **kw):
    payload = {"memo": stem, "question": kw.pop("question", "问题？"), "due": True,
               "suggested": kw.pop("suggested", "升级"),
               "confidence": kw.pop("confidence", "medium"),
               "reason": kw.pop("reason", "有材料支持"),
               "evidence": kw.pop("evidence", []),
               "materials": kw.pop("materials", 3),
               "window": kw.pop("window", {"latest_material": "2026-12-10",
                                           "gap_days": 1, "complete": True})}
    payload.update(kw)
    with open(os.path.join(dirpath, stem + ".json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)


class DueBlockTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self._old = review_draft.REVIEWS
        review_draft.REVIEWS = self.dir

    def tearDown(self):
        review_draft.REVIEWS = self._old
        self.tmp.cleanup()

    def html(self, rows):
        return _due_reviews_block(rows)

    def test_no_due_points_at_next_review(self):
        out = self.html([_row("2027-06-01-far", 120)])
        self.assertIn("到期待复盘", out)
        self.assertIn("最近一份将在", out)
        self.assertNotIn("自动建议", out)

    def test_due_row_shows_suggestion_and_evidence(self):
        _draft(self.dir, "2026-11-01-a", suggested="升级", confidence="high",
               question="出口管制会不会升级？", reason="BIS 新增清单",
               evidence=[{"n": 1, "title": "BIS adds entities", "source": "Reuters",
                          "link": "https://example.com/a", "published": "2026-12-10"}])
        out = self.html([_row("2026-11-01-a", -3, "出口管制会不会升级？")])
        self.assertIn("到期待复盘（1 份）", out)
        self.assertIn("出口管制会不会升级？", out)
        self.assertIn("自动建议：<strong>升级</strong>", out)
        self.assertIn("置信度 high", out)
        self.assertIn("BIS 新增清单", out)
        self.assertIn("https://example.com/a", out)
        # 确认命令必须给出，否则「建议」到不了台账
        self.assertIn("review.py --memo out/decisions/2026-11-01-a.md", out)
        self.assertIn("&quot;升级&quot;", out)
        self.assertIn("只作参考、不计分", out)

    def test_question_falls_back_to_ledger_row(self):
        # 草稿没写 question 时用台账里的，不能只剩 slug
        _draft(self.dir, "2026-11-01-f", question="")
        out = self.html([_row("2026-11-01-f", -1, "台账里的问题文本")])
        self.assertIn("台账里的问题文本", out)

    def test_scenarios_come_from_ledger_row(self):
        # 台账行自带 scenarios，不用去读备忘录 JSON
        row = _row("2026-11-01-g", -1)
        row["scenarios"] = [{"name": "升级", "prob": 60}, {"name": "维持", "prob": 40}]
        out = self.html([row])
        self.assertIn("当时情景：升级 60% / 维持 40%", out)

    def test_unclear_is_shown_as_cannot_judge(self):
        _draft(self.dir, "2026-11-01-b", suggested="unclear", confidence="low",
               reason="材料互相矛盾")
        out = self.html([_row("2026-11-01-b", -1)])
        self.assertIn("无法判断", out)
        self.assertIn("材料互相矛盾", out)
        # 无法判断时命令里不能塞情景名，得留占位
        self.assertIn("&lt;情景名或 none&gt;", out)

    def test_missing_draft_says_no_suggestion_yet(self):
        out = self.html([_row("2026-11-01-c", -1)])
        self.assertIn("还没有自动建议", out)

    def test_incomplete_window_is_flagged(self):
        _draft(self.dir, "2026-11-01-d",
               window={"latest_material": "2026-12-10", "gap_days": 30,
                       "complete": False})
        out = self.html([_row("2026-11-01-d", -1)])
        self.assertIn("数据没到", out)
        self.assertIn("30 天", out)

    def test_broken_input_never_raises(self):
        # 站面提示失败绝不能阻断建站
        self.assertEqual(self.html(None), "")

    def test_completed_outcome_is_excluded(self):
        out = self.html([_row("2026-11-01-e", -5, outcome={"occurred": "升级"})])
        self.assertNotIn("（1 份）", out)


if __name__ == "__main__":
    unittest.main()