"""周度判断记分卡台账：解析 / 结算 / 校准 / 渲染。"""
import os
import sys
import tempfile
import unittest
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import macro_journal as mj  # noqa: E402
from render.macro import _macro_journal_panel  # noqa: E402
import macro_weekly_report as mwr  # noqa: E402

TABLE = """## 本期论点

日本加息叠加美元走强 [M9][M11]。

| 编号 | 判断 | 概率 | 期限 | 证伪阈值 | 结算命题 | 证据 |
|---|---|---|---|---|---|---|
| J1 | 美元指数再升，亚洲货币承压 | 65% | 1个月 | DTWEXBGS 转负且 USDKRW 回落 | DTWEXBGS >= 126.5 @2027-01-19 | [M11][M20] |
| J2 | 日元不破 158 | 40% | 1个季度 | USDJPY 收盘跌破 158 | USDJPY <= 158 @2027-03-20 | [M13][E8] |
| J3 | 人民币维持区间 | 55% | 1个季度 | 单周变动超过 ±1% | USDCNY 6.60–6.80 @2027-03-20 | [M14] |
| J4 | 韩国罢工风险不改变利率路径 | 35% | 1个月 | 会议推迟 | — | [M20][E7] |
"""


class ParseTest(unittest.TestCase):
    def test_prob_accepts_percent_number_and_cn_label(self):
        self.assertEqual(mj.parse_prob("70%"), 70.0)
        self.assertEqual(mj.parse_prob("55"), 55.0)
        self.assertEqual(mj.parse_prob("高"), 75.0)
        self.assertEqual(mj.parse_prob("中"), 55.0)
        self.assertEqual(mj.parse_prob("低"), 35.0)
        self.assertIsNone(mj.parse_prob(""))
        self.assertIsNone(mj.parse_prob("abc"))

    def test_parse_settle_comparison_and_range(self):
        s = mj.parse_settle("USDJPY <= 158 @2027-03-20")
        self.assertEqual(s, {"series": "USDJPY", "op": "<=", "lo": 158.0, "hi": None,
                             "due": "2027-03-20"})
        r = mj.parse_settle("USDCNY 6.60–6.80 @2027-03-20")
        self.assertEqual(r["op"], "range")
        self.assertEqual(r["lo"], 6.60)
        self.assertEqual(r["hi"], 6.80)

    def test_parse_settle_rejects_unknown_series_and_junk(self):
        self.assertIsNone(mj.parse_settle("FOOBAR >= 1 @2027-01-01"))
        self.assertIsNone(mj.parse_settle("—"))
        self.assertIsNone(mj.parse_settle("看看再说"))
        self.assertIsNone(mj.parse_settle("USDJPY <= 158"))

    def test_parse_scorecard_reads_seven_columns(self):
        rows = mj.parse_scorecard(TABLE)
        self.assertEqual([r["id"] for r in rows], ["J1", "J2", "J3", "J4"])
        self.assertEqual(rows[0]["prob"], 65.0)
        self.assertIn("USDJPY <= 158", rows[1]["spec"])
        self.assertEqual(rows[2]["horizon"], "1个季度")

    def test_old_six_column_table_still_parses_without_spec(self):
        old = ("## 本期论点\n\n| 编号 | 判断 | 置信度 | 期限 | 证伪阈值 | 证据 |\n"
               "|---|---|---|---|---|---|\n| J1 | 日元不破 158 | 中 | 1个季度 | 跌破 158 | [M13] |\n")
        rows = mj.parse_scorecard(old)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["prob"], 55.0)
        self.assertEqual(rows[0]["spec"], "")

    def test_other_sections_are_not_scorecard(self):
        self.assertEqual(mj.parse_scorecard("## 本周核心判断\n\n1. 普通列表 [E1]"), [])


class BuildAndSettleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.weekly = os.path.join(self.tmp.name, "macro-weekly")
        os.makedirs(self.weekly)
        with open(os.path.join(self.weekly, "2026-12-20.md"), "w", encoding="utf-8") as f:
            f.write(TABLE)
        self.journal = os.path.join(self.tmp.name, "journal.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_build_entries_marks_unspecified_when_spec_missing(self):
        es = mj.build_entries(self.weekly)
        self.assertEqual(len(es), 4)
        self.assertEqual(es[0]["status"], "open")
        self.assertEqual(es[3]["status"], "unspecified")
        self.assertEqual(es[0]["series"], "DTWEXBGS")

    def test_sync_does_not_settle_before_due(self):
        r = mj.sync(self.weekly, self.journal, today=date(2026, 12, 25),
                    history_fn=lambda s: [("2026-12-18", 100.0)])
        self.assertEqual(r["total"], 4)
        self.assertEqual(r["settled"], 0)
        rows = mj.load_journal(self.journal)
        self.assertTrue(all(x["status"] in ("open", "unspecified") for x in rows))

    def test_sync_settles_due_entries_with_brier_and_hit(self):
        hist = {"DTWEXBGS": [("2027-01-19", 127.0)], "USDJPY": [("2027-03-19", 157.0)],
                "USDCNY": [("2027-03-19", 6.70)]}
        r = mj.sync(self.weekly, self.journal, today=date(2027, 3, 25),
                    history_fn=lambda s: hist.get(s, []))
        self.assertEqual(r["settled"], 3)
        rows = {x["id"]: x for x in mj.load_journal(self.journal)}
        self.assertTrue(rows["J1"]["occurred"])
        self.assertAlmostEqual(rows["J1"]["brier"], round((0.65 - 1) ** 2, 4))
        self.assertTrue(rows["J2"]["occurred"])          # 157 <= 158
        self.assertTrue(rows["J3"]["occurred"])          # 6.70 in 6.60–6.80
        self.assertEqual(rows["J4"]["status"], "unspecified")
        s = mj.summary(mj.load_journal(self.journal))
        self.assertEqual(s["resolved"], 3)
        self.assertEqual(s["hits"], 3)
        self.assertEqual(s["hit_rate"], 100.0)

    def test_event_settlement_ignores_news_before_report_date(self):
        """回归：周报发布前已发生的 BOJ 加息不能把发布后的命题判成命中。"""
        import store
        table = ("## 本期论点\n\n| 编号 | 判断 | 概率 | 期限 | 证伪阈值 | 结算命题 | 证据 |\n"
                 "|---|---|---|---|---|---|---|\n"
                 "| J1 | 日本央行一周内加息 | 40% | 1周 | BOJ 会议 | event:BOJ_HIKE@2026-12-27 | [E1] |\n")
        with open(os.path.join(self.weekly, "2026-12-20.md"), "w", encoding="utf-8") as f:
            f.write(table)
        rows = [{"title": "Bank of Japan raises rates", "link": "https://www.boj.or.jp/x",
                 "published": "2026-12-10"},
                {"title": "Other news", "link": "https://www.reuters.com/y",
                 "published": "2026-12-22"}]
        orig = store.between
        store.between = lambda lo, hi, limit=1500, categories=None: [
            r for r in rows if lo <= r["published"][:10] <= hi]
        try:
            mj.sync(self.weekly, self.journal, today=date(2027, 1, 5))
        finally:
            store.between = orig
        got = {x["id"]: x for x in mj.load_journal(self.journal)}
        self.assertEqual(got["J1"]["status"], "resolved")
        self.assertFalse(got["J1"]["occurred"])

    def test_monthly_and_weekly_series_settle_with_freq_lookback(self):
        """月频/周频序列按 freq 放宽回看：月频（M）62 天、周频（W）21 天。"""
        table = ("## 本期论点\n\n| 编号 | 判断 | 概率 | 期限 | 证伪阈值 | 结算命题 | 证据 |\n"
                 "|---|---|---|---|---|---|---|\n"
                 "| J1 | 核心通胀不低 | 60% | 1个月 | CPI | CPILFESL >= 330 @2026-12-25 | [E1] |\n"
                 "| J2 | 期限溢价高 | 50% | 1个月 | TP10 | TP10 >= 1.5 @2026-12-25 | [E1] |\n")
        with open(os.path.join(self.weekly, "2026-12-20.md"), "w", encoding="utf-8") as f:
            f.write(table)
        hist = {"CPILFESL": [("2026-11-01", 335.0)], "TP10": [("2026-12-11", 1.8)]}
        mj.sync(self.weekly, self.journal, today=date(2026, 12, 25),
                history_fn=lambda s: hist.get(s, []))
        rows = {x["id"]: x for x in mj.load_journal(self.journal)}
        self.assertEqual(rows["J1"]["status"], "resolved")
        self.assertTrue(rows["J1"]["occurred"])
        self.assertEqual(rows["J2"]["status"], "resolved")
        self.assertTrue(rows["J2"]["occurred"])

    def test_daily_series_still_unresolvable_after_7_days(self):
        hist = {"DTWEXBGS": [("2027-01-01", 127.0)]}
        mj.sync(self.weekly, self.journal, today=date(2027, 2, 1),
                history_fn=lambda s: hist.get(s, []))
        rows = {x["id"]: x for x in mj.load_journal(self.journal)}
        # DTWEXBGS 日频：观测 2027-01-01 距 due=2027-01-19 已 18 天 > 7 天，判 unresolvable
        self.assertEqual(rows["J1"]["status"], "unresolvable")

    def test_unresolvable_when_no_observation(self):
        r = mj.sync(self.weekly, self.journal, today=date(2027, 4, 1),
                    history_fn=lambda s: [])
        rows = {x["id"]: x for x in mj.load_journal(self.journal)}
        self.assertEqual(rows["J2"]["status"], "unresolvable")
        self.assertIsNone(rows["J2"]["brier"])
        self.assertEqual(r["settled"], 0)

    def test_settlement_kept_on_resync_and_reset_when_spec_changes(self):
        hist = {"DTWEXBGS": [("2027-01-19", 127.0)], "USDJPY": [("2027-03-19", 157.0)],
                "USDCNY": [("2027-03-19", 6.70)]}
        mj.sync(self.weekly, self.journal, today=date(2027, 3, 25),
                history_fn=lambda s: hist.get(s, []))
        before = mj.load_journal(self.journal)
        mj.sync(self.weekly, self.journal, today=date(2027, 3, 26),
                history_fn=lambda s: hist.get(s, []))
        after = mj.load_journal(self.journal)
        self.assertEqual([x.get("brier") for x in before], [x.get("brier") for x in after])
        # 改了命题 → 旧结算作废
        with open(os.path.join(self.weekly, "2026-12-20.md"), "w", encoding="utf-8") as f:
            f.write(TABLE.replace("USDJPY <= 158 @2027-03-20", "USDJPY <= 150 @2027-03-20"))
        mj.sync(self.weekly, self.journal, today=date(2027, 3, 26),
                history_fn=lambda s: hist.get(s, []))
        rows = {x["id"]: x for x in mj.load_journal(self.journal)}
        self.assertFalse(rows["J2"]["occurred"])


class FeedbackTest(unittest.TestCase):
    def _rows(self, probs, hits):
        return [{"report": "r", "id": "J%d" % i, "prob": p, "occurred": h, "brier": 0.1,
                 "status": "resolved"} for i, (p, h) in enumerate(zip(probs, hits))]

    def test_feedback_empty_under_min_n(self):
        self.assertEqual(mj.prompt_feedback(self._rows([60], [True])), "")

    def test_feedback_totals_and_buckets(self):
        rows = self._rows([80, 75, 60, 40], [True, False, True, False])
        fb = mj.prompt_feedback(rows)
        self.assertIn("已自动结算 4 条", fb)
        self.assertIn("命中 2 条", fb)
        self.assertIn("≥70%", fb)
        self.assertIn("实际命中", fb)

    def test_journal_issues_flags_bad_spec(self):
        bad = TABLE.replace("USDJPY <= 158 @2027-03-20", "写不出")
        issues = mwr.journal_issues(bad)
        self.assertEqual(len(issues), 1)
        self.assertIn("J2", issues[0])
        # 填「—」同样视为缺结算命题（记分卡每行都必须可机读）
        self.assertEqual(len(mwr.journal_issues(TABLE)), 1)
        self.assertIn("J4", mwr.journal_issues(TABLE)[0])
        good = TABLE.replace("| — |", "| USDKRW >= 1345 @2027-01-20 |")
        self.assertEqual(mwr.journal_issues(good), [])
        self.assertEqual(mwr.journal_issues("## 本周核心判断\n\n普通段落 [E1]。"), [])


class RenderPanelTest(unittest.TestCase):
    def test_panel_renders_rows_and_status(self):
        fake = [{"report": "2026-12-20", "id": "J1", "claim": "日元不破 158",
                 "prob": 65.0, "series": "USDJPY", "op": "<=", "lo": 158.0, "hi": None,
                 "due": "2027-03-20", "status": "resolved", "occurred": True, "brier": 0.1234,
                 "observed": 157.0},
                {"report": "2026-12-20", "id": "J2", "claim": "人民币区间", "prob": 55.0,
                 "series": "USDCNY", "op": "range", "lo": 6.6, "hi": 6.8,
                 "due": "2027-03-20", "status": "open"}]
        orig = mj.load_journal
        mj.load_journal = lambda *a, **k: fake
        try:
            out = _macro_journal_panel()
        finally:
            mj.load_journal = orig
        self.assertIn("判断记分卡台账", out)
        self.assertIn("mh-jou", out)
        self.assertIn("命中", out)
        self.assertIn("USDCNY 6.60–6.80", out)
        self.assertIn("Brier 0.123", out)

    def test_panel_hidden_when_no_journal(self):
        orig = mj.load_journal
        mj.load_journal = lambda *a, **k: []
        try:
            self.assertEqual(_macro_journal_panel(), "")
        finally:
            mj.load_journal = orig


class VerdictTest(unittest.TestCase):
    """判断卡的信息量体检：全押现状 / 方向单一都要被点出来。"""

    def _e(self, eid, series, op, lo, status="open"):
        return {"report": "2026-12-20", "id": eid, "series": series, "op": op,
                "lo": lo, "hi": None, "status": status}

    def test_all_satisfied_detected(self):
        entries = [self._e("J1", "DGS10", ">=", 4.80), self._e("J2", "USDJPY", ">=", 158.0)]
        latest = {"DGS10": {"value": 4.98}, "USDJPY": {"value": 161.7}}
        v = mj.verdict(entries, latest)
        self.assertEqual(v["total"], 2)
        self.assertEqual(v["satisfied"], 2)
        self.assertTrue(v["all_satisfied"])
        self.assertTrue(v["monotone"])

    def test_mixed_direction_and_unsatisfied(self):
        entries = [self._e("J1", "DGS10", ">=", 5.20), self._e("J2", "USDJPY", "<=", 155.0)]
        latest = {"DGS10": {"value": 4.98}, "USDJPY": {"value": 161.7}}
        v = mj.verdict(entries, latest)
        self.assertEqual(v["satisfied"], 0)
        self.assertFalse(v["all_satisfied"])
        self.assertFalse(v["monotone"])

    def test_missing_reading_is_skipped(self):
        entries = [self._e("J1", "DGS10", ">=", 4.80), self._e("J2", "FOO", ">=", 1.0)]
        v = mj.verdict(entries, {"DGS10": {"value": 4.98}})
        self.assertEqual(v["total"], 1)

    def test_card_feedback_warns_on_all_satisfied(self):
        entries = [self._e("J1", "DGS10", ">=", 4.80), self._e("J2", "USDJPY", ">=", 158.0)]
        fb = mj.card_feedback(entries, {"DGS10": {"value": 4.98},
                                        "USDJPY": {"value": 161.7}})
        self.assertIn("全部已经成立", fb)
        self.assertIn("至少有一条判断押「变化」", fb)

    def test_card_feedback_empty_when_healthy(self):
        entries = [self._e("J1", "DGS10", ">=", 5.20), self._e("J2", "USDJPY", "<=", 155.0)]
        self.assertEqual(mj.card_feedback(entries, {"DGS10": {"value": 4.98},
                                                    "USDJPY": {"value": 161.7}}), "")
        self.assertEqual(mj.card_feedback([], {}), "")


class PolarityTest(unittest.TestCase):
    """真实踩到的反向计分：判断写「不降息」，命题却是肯定式 event:FED_CUT。"""

    def test_negative_claim_with_positive_event_is_flagged(self):
        e = [{"id": "J4", "op": "event", "event": "FED_CUT",
              "claim": "美联储一个季度内不降息"}]
        issues = mj.polarity_issues(e)
        self.assertEqual(len(issues), 1)
        self.assertIn("J4", issues[0])
        self.assertIn("方向相反", issues[0])

    def test_positive_claim_with_positive_event_is_fine(self):
        e = [{"id": "J1", "op": "event", "event": "FED_CUT",
              "claim": "美联储一个季度内降息一次"}]
        self.assertEqual(mj.polarity_issues(e), [])

    def test_market_series_judgements_are_not_checked(self):
        e = [{"id": "J1", "op": ">=", "series": "USDJPY",
              "claim": "日元不会走强"}]
        self.assertEqual(mj.polarity_issues(e), [])

    def test_journal_issues_reports_polarity(self):
        table = ("## 本期论点\n\n| 编号 | 判断 | 概率 | 期限 | 证伪阈值 | 结算命题 | 证据 |\n"
                 "|---|---|---|---|---|---|---|\n"
                 "| J1 | 美联储一个季度内不降息 | 30% | 1个季度 | 降息落地 | event:FED_CUT@2027-03-21 | [M1] |\n")
        issues = mwr.journal_issues(table)
        self.assertTrue(any("方向" in i or "否定" in i for i in issues), issues)


if __name__ == "__main__":
    unittest.main()
