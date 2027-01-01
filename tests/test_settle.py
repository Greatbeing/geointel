"""tests/test_settle.py — settle.py 的单元测试。

覆盖：
  - list_due 过滤逻辑（到期/未到期/已有 outcome/无 review_date）
  - confirm 非交互单条登记（情景命中、none、序号超界、memo 不存在）
  - interactive 无到期时的输出路径
  - _summary_line 不抛出
  - 幂等：重复 confirm 覆盖旧 outcome
"""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import settle
import score


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------

PAST_DATE = "2026-01-01"
FUTURE_DATE = "2030-01-01"
TODAY = date.fromisoformat("2026-12-31")


def _make_scores_jsonl(rows, path):
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _base_row(stem="2026-11-01-test-memo", review_date=PAST_DATE, outcome=None):
    return {
        "memo": stem,
        "slug": "test-memo",
        "memo_date": "2026-11-01",
        "question": "未来 90 天测试问题",
        "generated_at": "2026-11-01",
        "review_date": review_date,
        "scenarios": [
            {"name": "情景甲", "prob": 55},
            {"name": "情景乙", "prob": 30},
            {"name": "情景丙", "prob": 15},
        ],
        "structural": {"score": 85, "deductions": []},
        "outcome": outcome,
    }


def _mock_memo(stem):
    """建一个最小 mock memo dict（memo_mod.load_memo 的格式）。"""
    return {
        "stem": stem,
        "path": f"/fake/{stem}.md",
        "memo_date": "2026-11-01",
        "frontmatter": {},
        "data": {
            "scenarios": [
                {"name": "情景甲", "prob": 55},
                {"name": "情景乙", "prob": 30},
                {"name": "情景丙", "prob": 15},
            ],
            "triggers": [],
            "review_date": PAST_DATE,
        },
        "body": "## 1. 问题与边界\n测试内容\n",
    }


# ---------------------------------------------------------------------------
# list_due
# ---------------------------------------------------------------------------

class _Captured:
    def __init__(self, out):
        self.out = out


class _SettleCase(unittest.TestCase):
    """unittest replacement for the pytest tmp/capture fixtures."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_path = Path(self._tmp.name)
        self._out = io.StringIO()
        redirect = redirect_stdout(self._out)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)


class TestListDue(_SettleCase):
    def test_returns_overdue_rows(self):
        p = self.tmp_path / "scores.jsonl"
        _make_scores_jsonl([_base_row(review_date=PAST_DATE)], p)
        due = settle.list_due(scores_path=str(p), today=TODAY)
        assert len(due) == 1

    def test_excludes_future_rows(self):
        p = self.tmp_path / "scores.jsonl"
        _make_scores_jsonl([_base_row(review_date=FUTURE_DATE)], p)
        due = settle.list_due(scores_path=str(p), today=TODAY)
        assert due == []

    def test_excludes_already_settled(self):
        p = self.tmp_path / "scores.jsonl"
        existing_outcome = {"occurred": "情景甲", "brier": 0.2025, "top_hit": True,
                            "coverage_failure": False, "calibration": 85.0,
                            "scored_at": "2026-12-01T00:00:00"}
        _make_scores_jsonl([_base_row(outcome=existing_outcome)], p)
        due = settle.list_due(scores_path=str(p), today=TODAY)
        assert due == []

    def test_excludes_rows_without_review_date(self):
        p = self.tmp_path / "scores.jsonl"
        row = _base_row()
        row["review_date"] = None
        _make_scores_jsonl([row], p)
        due = settle.list_due(scores_path=str(p), today=TODAY)
        assert due == []

    def test_sorted_by_review_date(self):
        p = self.tmp_path / "scores.jsonl"
        rows = [
            _base_row(stem="2026-11-02-b", review_date="2026-12-30"),
            _base_row(stem="2026-11-01-a", review_date="2026-12-01"),
        ]
        _make_scores_jsonl(rows, p)
        due = settle.list_due(scores_path=str(p), today=TODAY)
        assert due[0]["memo"] == "2026-11-01-a"
        assert due[1]["memo"] == "2026-11-02-b"


# ---------------------------------------------------------------------------
# confirm
# ---------------------------------------------------------------------------

class TestConfirm(_SettleCase):
    def _setup(self, stem="2026-11-01-test-memo"):
        p = self.tmp_path / "scores.jsonl"
        _make_scores_jsonl([_base_row(stem=stem)], p)
        return p

    def test_confirm_scenario_1(self):
        p = self._setup()
        with patch("settle._load_memo_for", return_value=_mock_memo("2026-11-01-test-memo")):
            ok, res = settle.confirm("2026-11-01-test-memo", "1", scores_path=str(p))
        assert ok
        assert res["occurred"] == "情景甲"
        assert res["top_hit"] is True
        assert res["coverage_failure"] is False

    def test_confirm_choice_none(self):
        p = self._setup()
        with patch("settle._load_memo_for", return_value=_mock_memo("2026-11-01-test-memo")):
            ok, res = settle.confirm("2026-11-01-test-memo", "none", scores_path=str(p))
        assert ok
        assert res["occurred"] == "none"
        assert res["coverage_failure"] is True

    def test_confirm_scenario_2_not_top(self):
        p = self._setup()
        with patch("settle._load_memo_for", return_value=_mock_memo("2026-11-01-test-memo")):
            ok, res = settle.confirm("2026-11-01-test-memo", "2", scores_path=str(p))
        assert ok
        assert res["occurred"] == "情景乙"
        assert res["top_hit"] is False

    def test_confirm_unknown_stem_fails(self):
        p = self._setup()
        ok, msg = settle.confirm("does-not-exist", "1", scores_path=str(p))
        assert not ok
        assert "找不到" in msg

    def test_confirm_out_of_range_fails(self):
        p = self._setup()
        ok, msg = settle.confirm("2026-11-01-test-memo", "9", scores_path=str(p))
        assert not ok
        assert "超界" in msg

    def test_confirm_missing_memo_file_fails(self):
        p = self._setup()
        with patch("settle._load_memo_for", return_value=None):
            ok, msg = settle.confirm("2026-11-01-test-memo", "1", scores_path=str(p))
        assert not ok
        assert "找不到 memo 正文" in msg

    def test_confirm_idempotent(self):
        """重复确认同一条默认拒绝覆盖；force=True 才改判并留旧值。"""
        p = self._setup()
        with patch("settle._load_memo_for", return_value=_mock_memo("2026-11-01-test-memo")):
            settle.confirm("2026-11-01-test-memo", "1", scores_path=str(p))
            ok, msg = settle.confirm("2026-11-01-test-memo", "2", scores_path=str(p))
            self.assertFalse(ok)
            self.assertIn("已登记", msg)
            ok2, res = settle.confirm("2026-11-01-test-memo", "2",
                                      scores_path=str(p), force=True)
        self.assertTrue(ok2)
        # 行数不变（只有 1 行），旧 outcome 进 outcome_history
        rows = score._read_scores(str(p))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["outcome"]["occurred"], "情景乙")
        self.assertEqual(rows[0]["outcome_history"][0]["occurred"], "情景甲")

    def test_confirm_persisted_to_jsonl(self):
        """confirm 后从磁盘重读，outcome 应存在。"""
        p = self._setup()
        with patch("settle._load_memo_for", return_value=_mock_memo("2026-11-01-test-memo")):
            settle.confirm("2026-11-01-test-memo", "1", scores_path=str(p))
        rows = score._read_scores(str(p))
        assert rows[0]["outcome"] is not None
        assert rows[0]["outcome"]["occurred"] == "情景甲"


# ---------------------------------------------------------------------------
# interactive 无到期路径
# ---------------------------------------------------------------------------

class TestInteractiveNoDue(_SettleCase):
    def test_no_due_prints_message(self):
        p = self.tmp_path / "scores.jsonl"
        # 全部未到期或已有 outcome
        _make_scores_jsonl([_base_row(review_date=FUTURE_DATE)], p)
        settle.interactive(scores_path=str(p), decisions_dir="/nonexistent")
        captured = _Captured(self._out.getvalue())
        assert "没有到期" in captured.out


# ---------------------------------------------------------------------------
# _summary_line
# ---------------------------------------------------------------------------

class TestSummaryLine(_SettleCase):
    def test_summary_line_does_not_raise(self):
        p = self.tmp_path / "scores.jsonl"
        _make_scores_jsonl([], p)
        settle._summary_line(scores_path=str(p))
        out = self._out.getvalue()
        assert "已复盘" in out

    def test_summary_line_counts_done(self):
        p = self.tmp_path / "scores.jsonl"
        existing_outcome = {"occurred": "情景甲", "brier": 0.2025, "top_hit": True,
                            "coverage_failure": False, "calibration": 85.0,
                            "scored_at": "2026-12-01T00:00:00"}
        _make_scores_jsonl([
            _base_row(stem="a", outcome=existing_outcome),
            _base_row(stem="b", review_date=FUTURE_DATE),
        ], p)
        settle._summary_line(scores_path=str(p))
        out = self._out.getvalue()
        assert "已复盘 1" in out


# ---------------------------------------------------------------------------
# main CLI
# ---------------------------------------------------------------------------

class TestMain(_SettleCase):
    def test_main_list_exit_0(self):
        p = self.tmp_path / "scores.jsonl"
        _make_scores_jsonl([], p)
        with patch("settle.SCORES_PATH", str(p)):
            ret = settle.main(["--list"])
        assert ret == 0

    def test_main_confirm_exit_0(self):
        p = self.tmp_path / "scores.jsonl"
        _make_scores_jsonl([_base_row()], p)
        with patch("settle.SCORES_PATH", str(p)), \
             patch("settle._load_memo_for", return_value=_mock_memo("2026-11-01-test-memo")):
            ret = settle.main(["--confirm", "2026-11-01-test-memo", "--choice", "1"])
        assert ret == 0

    def test_main_confirm_missing_stem_exit_1(self):
        p = self.tmp_path / "scores.jsonl"
        _make_scores_jsonl([], p)
        with patch("settle.SCORES_PATH", str(p)):
            ret = settle.main(["--confirm", "ghost-memo", "--choice", "1"])
        assert ret == 1


if __name__ == "__main__":
    unittest.main()
