"""tests/test_early_policy.py — 提前登记（early）口径统一。

early 的唯一定义：登记日早于 memo 的 review_date（复核日未到就登记）。
由 score.record_outcome 统一判定并写入 outcome["early"]，统计入口统一走
score.formal_outcomes() / early_outcomes() / is_early_outcome()。

覆盖：
  - record_outcome 的 early 判定（复核日前/当天/之后/缺失/非法/force 重判）
  - 三个登记入口（review_memo / score.py --outcome / settle.confirm）一致
  - formal_outcomes 过滤、旧台账无 early 字段按正式处理
  - 各统计点一致性：校准统计/分档/校准页、战绩页、首页战绩卡、
    主线页、宏观研究台、settle 摘要、bench 闭环
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import date
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import bench  # noqa: E402
import pillars_view  # noqa: E402
import render  # noqa: E402
import review  # noqa: E402
import score  # noqa: E402
import settle  # noqa: E402
from memo import load_memo  # noqa: E402
from render.digest import build_homepage  # noqa: E402
from render.macro import _macro_settlement  # noqa: E402


def write_memo(directory, stem="2026-11-21-test-q", review_date="2027-01-15",
               omit_review_date=False):
    data = {
        "question": "未来 90 天测试问题的走向",
        "generated_at": "2026-11-21T09:00:00+08:00",
        "horizon_days": 90,
        "items_used": 12,
        "scenarios": [
            {"name": "情景甲", "prob": 45},
            {"name": "情景乙", "prob": 35},
            {"name": "情景丙", "prob": 20},
        ],
        "triggers": [
            {"id": "t1", "description": "测试触发条件，数值超过 5 就触发",
             "keywords": ["测试"], "threshold": 5, "type": "value", "action": "复核"},
        ],
        "confidence": "medium",
    }
    if not omit_review_date:
        data["review_date"] = review_date
    md = (
        "---\n"
        f"question: {data['question']}\n"
        f"generated_at: {data['generated_at']}\n"
        f"horizon_days: {data['horizon_days']}\n"
        f"items_used: {data['items_used']}\n"
        "---\n\n"
        "```json\n" + json.dumps(data, ensure_ascii=False, indent=2) + "\n```\n\n"
        "## 1. 问题与边界\n\n最晚决策点：2027-01-10。\n"
    )
    md_path = os.path.join(directory, stem + ".md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md)
    with open(os.path.join(directory, stem + ".json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return md_path


def make_rows():
    """一条正式、一条演练、一条待复盘。"""
    formal = {
        "memo": "2026-11-21-formal-q",
        "slug": "formal-q",
        "memo_date": "2026-11-21",
        "question": "正式问题",
        "generated_at": "2026-11-21T09:00:00+08:00",
        "review_date": "2027-01-15",
        "scenarios": [{"name": "情景甲", "prob": 60}, {"name": "情景乙", "prob": 40}],
        "structural": {"score": 90, "deductions": []},
        "outcome": {
            "occurred": "情景甲", "brier": 0.16, "calibration": 84.0,
            "top_hit": True, "coverage_failure": False,
            "scored_at": "2027-01-15T10:00:00", "early": False,
        },
        "scored_at": "2026-11-21T10:00:00",
    }
    early = {
        "memo": "2026-11-21-early-q",
        "slug": "early-q",
        "memo_date": "2026-11-21",
        "question": "演练问题",
        "generated_at": "2026-11-21T09:00:00+08:00",
        "review_date": "2027-01-15",
        "scenarios": [{"name": "情景甲", "prob": 80}, {"name": "情景乙", "prob": 20}],
        "structural": {"score": 80, "deductions": []},
        "outcome": {
            "occurred": "情景乙", "brier": 0.64, "calibration": 36.0,
            "top_hit": False, "coverage_failure": True,
            "scored_at": "2026-12-01T10:00:00", "early": True,
        },
        "scored_at": "2026-11-21T10:00:00",
    }
    pending = {
        "memo": "2026-11-23-pending-q",
        "slug": "pending-q",
        "memo_date": "2026-11-23",
        "question": "待复盘问题",
        "generated_at": "2026-11-23T09:00:00+08:00",
        "review_date": "2027-02-01",
        "scenarios": [{"name": "情景甲", "prob": 50}, {"name": "情景乙", "prob": 50}],
        "structural": {"score": 85, "deductions": []},
        "outcome": None,
        "scored_at": "2026-11-23T10:00:00",
    }
    return [formal, early, pending]


def write_scores(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


class TestRecordOutcomeEarly(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.scores = os.path.join(self.tmp.name, "scores.jsonl")
        self.memo_path = write_memo(self.tmp.name, review_date="2027-01-15")
        self.m = load_memo(self.memo_path)

    def tearDown(self):
        self.tmp.cleanup()

    def _stored_outcome(self):
        return score._read_scores(self.scores)[0]["outcome"]

    def test_before_review_date_is_early(self):
        out = score.record_outcome(self.m, "情景甲", path=self.scores,
                                   today=date(2027, 1, 14))
        self.assertIs(out["early"], True)
        self.assertIs(self._stored_outcome()["early"], True)

    def test_on_review_date_is_formal(self):
        out = score.record_outcome(self.m, "情景甲", path=self.scores,
                                   today=date(2027, 1, 15))
        self.assertIs(out["early"], False)
        self.assertIs(self._stored_outcome()["early"], False)

    def test_after_review_date_is_formal(self):
        out = score.record_outcome(self.m, "情景甲", path=self.scores,
                                   today=date(2027, 2, 1))
        self.assertIs(out["early"], False)

    def test_missing_review_date_is_formal(self):
        path = write_memo(self.tmp.name, stem="2026-11-22-nodate-q",
                          omit_review_date=True)
        out = score.record_outcome(load_memo(path), "情景甲", path=self.scores,
                                   today=date(2027, 1, 1))
        self.assertIs(out["early"], False)

    def test_invalid_review_date_is_formal(self):
        path = write_memo(self.tmp.name, stem="2026-11-22-baddate-q",
                          review_date="not-a-date")
        out = score.record_outcome(load_memo(path), "情景甲", path=self.scores,
                                   today=date(2027, 1, 1))
        self.assertIs(out["early"], False)

    def test_force_rejudges_early_and_keeps_history(self):
        score.record_outcome(self.m, "情景甲", path=self.scores,
                             today=date(2027, 1, 1))
        out = score.record_outcome(self.m, "情景乙", path=self.scores,
                                   force=True, today=date(2027, 1, 20))
        self.assertIs(out["early"], False)
        rows = score._read_scores(self.scores)
        self.assertEqual(rows[0]["outcome"]["early"], False)
        self.assertEqual(rows[0]["outcome_history"][0]["early"], True)


class TestFilterHelpers(unittest.TestCase):
    def test_legacy_outcome_without_early_counts_as_formal(self):
        rows = [
            {"memo": "a", "outcome": {"occurred": "A", "early": False}},
            {"memo": "b", "outcome": {"occurred": "B"}},  # 旧台账：无 early 字段
            {"memo": "c", "outcome": {"occurred": "C", "early": True}},
            {"memo": "d", "outcome": None},
        ]
        self.assertEqual([r["memo"] for r in score.formal_outcomes(rows)], ["a", "b"])
        self.assertEqual([r["memo"] for r in score.early_outcomes(rows)], ["c"])
        self.assertEqual([r["memo"] for r in score.reviewed_outcomes(rows)],
                         ["a", "b", "c"])

    def test_is_early_outcome(self):
        self.assertTrue(score.is_early_outcome({"early": True}))
        self.assertFalse(score.is_early_outcome({"early": False}))
        self.assertFalse(score.is_early_outcome({}))
        self.assertFalse(score.is_early_outcome(None))

    def test_empty_inputs(self):
        self.assertEqual(score.formal_outcomes(None), [])
        self.assertEqual(score.early_outcomes([]), [])


class TestEntryPoints(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.scores = os.path.join(self.tmp.name, "scores.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def test_review_memo_early_flag_comes_from_record_outcome(self):
        path = write_memo(self.tmp.name, review_date="2027-01-15")
        with mock.patch("builtins.print"):
            _m, out = review.review_memo(path, "情景甲", self.scores,
                                         today=date(2026, 12, 1))
        self.assertIs(out["early"], True)
        self.assertIs(score._read_scores(self.scores)[0]["outcome"]["early"], True)

    def test_review_memo_formal_stores_explicit_false(self):
        path = write_memo(self.tmp.name, stem="2026-11-21-formal-q",
                          review_date="2027-01-15")
        with mock.patch("builtins.print"):
            _m, out = review.review_memo(path, "情景甲", self.scores,
                                         today=date(2027, 1, 16))
        self.assertIs(out["early"], False)
        self.assertIs(score._read_scores(self.scores)[0]["outcome"]["early"], False)

    def test_score_cli_outcome_marks_early_before_review_date(self):
        path = write_memo(self.tmp.name, review_date="2099-01-01")
        buf = io.StringIO()
        with mock.patch.object(score, "SCORES_PATH", self.scores), \
                contextlib.redirect_stdout(buf):
            rc = score.main(["--outcome", path, "--occurred", "情景甲"])
        self.assertEqual(rc, 0)
        self.assertIn("未到复核日", buf.getvalue())
        self.assertIn("演练", buf.getvalue())
        rows = score._read_scores(self.scores)
        self.assertIs(rows[0]["outcome"]["early"], True)

    def test_score_cli_outcome_marks_formal_after_review_date(self):
        path = write_memo(self.tmp.name, stem="2026-11-21-old-q",
                          review_date="2000-01-01")
        buf = io.StringIO()
        with mock.patch.object(score, "SCORES_PATH", self.scores), \
                contextlib.redirect_stdout(buf):
            rc = score.main(["--outcome", path, "--occurred", "情景甲"])
        self.assertEqual(rc, 0)
        self.assertNotIn("未到复核日", buf.getvalue())
        rows = score._read_scores(self.scores)
        self.assertIs(rows[0]["outcome"]["early"], False)

    def test_settle_confirm_marks_early_via_record_outcome(self):
        stem = "2026-11-01-test-memo"
        row = {
            "memo": stem, "slug": "test-memo", "memo_date": "2026-11-01",
            "question": "测试问题", "review_date": "2099-01-01",
            "scenarios": [{"name": "情景甲", "prob": 55},
                          {"name": "情景乙", "prob": 45}],
            "structural": {"score": 85, "deductions": []}, "outcome": None,
        }
        write_scores(self.scores, [row])
        memo = {
            "stem": stem, "path": "/fake/%s.md" % stem, "memo_date": "2026-11-01",
            "frontmatter": {},
            "data": {"scenarios": row["scenarios"], "triggers": [],
                     "review_date": "2099-01-01"},
            "body": "## 1. 问题与边界\n测试内容\n",
        }
        with mock.patch("settle._load_memo_for", return_value=memo):
            ok, res = settle.confirm(stem, "1", scores_path=self.scores)
        self.assertTrue(ok)
        self.assertIs(res["early"], True)
        rows = score._read_scores(self.scores)
        self.assertIs(rows[0]["outcome"]["early"], True)

    def test_settle_summary_excludes_early(self):
        write_scores(self.scores, make_rows())
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            settle._summary_line(self.scores)
        out = buf.getvalue()
        self.assertIn("已复盘 1 份", out)
        self.assertIn("累计平均 Brier 0.160", out)
        self.assertIn("演练 1 份", out)


class TestStatsConsistency(unittest.TestCase):
    """同一份台账（1 正式 + 1 演练 + 1 待复盘）在所有统计点口径一致。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.scores = os.path.join(self.tmp.name, "scores.jsonl")
        self.rows = make_rows()
        write_scores(self.scores, self.rows)

    def tearDown(self):
        self.tmp.cleanup()

    def test_calibration_stats_excludes_early(self):
        s = review.calibration_stats(self.rows)
        self.assertEqual(s["n_reviewed"], 1)
        self.assertEqual(s["n_early"], 1)
        self.assertAlmostEqual(s["mean_brier"], 0.16)
        self.assertAlmostEqual(s["mean_calibration"], 84.0)
        self.assertEqual(s["top_hit_rate"], 100.0)
        self.assertEqual(s["coverage_failures"], 0)
        # BSS = 1 - 0.16 / 0.25 = 0.36 -> 36.0
        self.assertAlmostEqual(s["mean_bss"], 36.0)

    def test_calibration_buckets_excludes_early(self):
        decisions = os.path.join(self.tmp.name, "decisions")
        os.makedirs(decisions)
        for r in self.rows:
            if not r.get("outcome"):
                continue
            with open(os.path.join(decisions, r["memo"] + ".json"),
                      "w", encoding="utf-8") as f:
                json.dump({"scenarios": r["scenarios"]}, f)
        buckets = {b["lo"]: b for b in
                   review.calibration_buckets(self.rows, decisions_dir=decisions)}
        # 只统计正式行（60/40，60 命中）；演练行（80/20）不进任何档
        self.assertEqual((buckets[60]["n"], buckets[60]["hit_rate"]), (1, 100.0))
        self.assertEqual((buckets[40]["n"], buckets[40]["hit_rate"]), (1, 0.0))
        self.assertEqual(buckets[80]["n"], 0)
        self.assertEqual(buckets[20]["n"], 0)

    def test_calibration_page_keeps_early_marked_but_out_of_stats(self):
        html_out = review.build_page_content(self.scores, today=date(2027, 1, 20))
        self.assertIn("已复盘 1 份", html_out)
        self.assertIn("提前登记 1 份", html_out)
        self.assertIn("平均 Brier 0.16", html_out)
        self.assertIn("演练", html_out)           # 明细保留并标「演练」
        self.assertIn("已复盘（演练）", html_out)
        self.assertIn("情景乙", html_out)

    def test_track_record_excludes_early_but_marks_it(self):
        html_out = render.build_track_record(self.rows, {})
        self.assertIn("已复盘 <strong>1</strong> 份", html_out)
        self.assertIn("待复盘 <strong>1</strong> 份", html_out)
        self.assertIn("演练 <strong>1</strong> 份", html_out)
        self.assertIn("累计 Brier <strong>0.160</strong>", html_out)
        self.assertIn("最高概率情景命中 <strong>1/1</strong>", html_out)
        self.assertIn("已复盘（演练）", html_out)

    def test_homepage_track_card_excludes_early(self):
        old = (render.HERE, render.OUT, render.SITE, render._lv)
        try:
            render.HERE = self.tmp.name
            render.OUT = os.path.join(self.tmp.name, "out")
            render.SITE = os.path.join(self.tmp.name, "docs")
            render._lv = None
            os.makedirs(os.path.join(render.OUT, "digest"))
            digest_path = os.path.join(render.OUT, "digest", "2026-11-23.md")
            with open(digest_path, "w", encoding="utf-8") as f:
                f.write("---\ndate: 2026-11-23\n---\n\n# 标题\n\n正文一段。\n")
            build_homepage([digest_path], [("2026-11-23", {})], self.rows,
                           "", lambda h: h)
            with open(os.path.join(render.SITE, "index.html"),
                      encoding="utf-8") as f:
                home = f.read()
        finally:
            render.HERE, render.OUT, render.SITE, render._lv = old
        self.assertIn("已复盘 1 份 · 待复盘 1 份 · 累计 Brier 0.160", home)
        self.assertIn("演练 1 份（不计入）", home)

    def test_pillars_excludes_early(self):
        qp = {"formal-q": "rates", "early-q": "fx", "pending-q": "fx"}
        g = pillars_view.group([], self.rows, [], qp)
        self.assertEqual((g["rates"]["reviewed"], g["rates"]["hits"]), (1, 1))
        self.assertEqual(g["rates"]["briers"], [0.16])
        self.assertEqual(g["fx"]["reviewed"], 0)
        self.assertEqual(g["fx"]["hits"], 0)
        self.assertEqual(g["fx"]["briers"], [])
        self.assertIn("尚无到期结算", pillars_view.body(g))

    def test_macro_settlement_excludes_early_and_marks_it(self):
        rows = [
            {"memo": "2026-11-11-formal-90d", "memo_date": "2026-11-11",
             "question": "利率路径与汇率", "review_date": "2026-12-15",
             "scenarios": [{"name": "加息", "prob": 55}, {"name": "暂停", "prob": 45}],
             "outcome": {"occurred": "加息", "brier": 0.2, "top_hit": True,
                         "coverage_failure": False, "early": False}},
            {"memo": "2026-11-12-early-90d", "memo_date": "2026-11-12",
             "question": "利率路径与汇率", "review_date": "2027-06-01",
             "scenarios": [{"name": "加息", "prob": 80}, {"name": "暂停", "prob": 20}],
             "outcome": {"occurred": "暂停", "brier": 0.64, "top_hit": False,
                         "coverage_failure": True, "early": True}},
        ]
        out = _macro_settlement(rows, {})
        self.assertIn("已对账 <strong>1</strong> 份", out)
        self.assertIn("演练 <strong>1</strong> 份", out)
        self.assertIn("累计 Brier <strong>0.200</strong>", out)
        self.assertIn("（演练）", out)

    def test_bench_closure_excludes_early(self):
        state = bench.closure_state(scores=self.scores, today=date(2027, 1, 1))
        self.assertEqual(state["total"], 3)
        self.assertEqual(state["reviewed"], 1)
        self.assertEqual(state["pending"], 1)


if __name__ == "__main__":
    unittest.main()
