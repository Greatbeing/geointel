"""P2-D① 信号记分卡：watch_rule 到期自动判定 + 校准页展示。

覆盖：
- score_signals：>= / <= 的 hit / miss，unresolved（无数据/无序列/未知序列/坏规则），
  无 rule 不打分，未到期不动，宽限期内待定，数据源异常跳过
- 幂等：同日重跑完全一致；hit/miss 跨日保留 checked_at；unresolved 数据到了可转判
- rule 变更 → 旧 score 作废重判
- CLI --score 回写 ledger 并打印汇总
- scorecard 汇总数字与最近条目
- 校准页包含记分卡数字（已判定 / hit / miss / 命中率 / 最近几条）
- run-digest.sh 挂上了 signals.py --score
"""
import contextlib
import copy
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import jsonio  # noqa: E402
import render  # noqa: E402
import review  # noqa: E402
import signals  # noqa: E402


def _row(sid, title="信号", rule=None, last_seen="2026-12-01", status="open"):
    return {
        "id": sid, "title": title, "pillar": "rates",
        "phenomenon": "", "why": "", "watch": "w", "watch_rule": rule,
        "evidence": [], "first_seen": last_seen, "last_seen": last_seen,
        "days_seen": 1, "status": status, "question_slug": None,
        "closed_reason": None,
    }


def _ledger(*rows):
    return {"version": 1, "signals": list(rows)}


def _rule(series="DGS10", op=">=", value=5.0, date_s="2027-01-31"):
    return {"series": series, "op": op, "value": value, "date": date_s}


def _hist(mapping):
    def fn(series):
        return list(mapping.get(series, []))
    return fn


class ScoreSignalsTest(unittest.TestCase):
    def test_ge_hit_and_le_miss_and_hit(self):
        ledger = _ledger(
            _row("a", "收益率破5", _rule("DGS10", ">=", 5.0, "2027-01-31")),
            _row("b", "收益率破6", _rule("DGS10", ">=", 6.0, "2027-01-31")),
            _row("c", "汇率跌破7", _rule("USDCNY", "<=", 7.0, "2027-01-31")),
        )
        hist = _hist({
            "DGS10": [("2027-01-29", 5.12), ("2027-02-02", 9.9)],
            "USDCNY": [("2027-01-30", 6.95)],
        })
        out = signals.score_signals(ledger, "2027-02-05", history_fn=hist)
        rows = {r["id"]: r for r in out["signals"]}
        self.assertEqual(rows["a"]["score"]["verdict"], "hit")
        self.assertEqual(rows["a"]["score"]["observed"], 5.12)
        self.assertEqual(rows["a"]["score"]["observed_date"], "2027-01-29")
        self.assertEqual(rows["a"]["score"]["checked_at"], "2027-02-05")
        self.assertEqual(rows["a"]["score"]["rule"], _rule("DGS10", ">=", 5.0, "2027-01-31"))
        self.assertEqual(rows["b"]["score"]["verdict"], "miss")
        self.assertEqual(rows["c"]["score"]["verdict"], "hit")
        # 入参不被原地修改
        self.assertNotIn("score", ledger["signals"][0])

    def test_no_rule_is_skipped_not_scored(self):
        out = signals.score_signals(_ledger(_row("n", rule=None)),
                                    "2027-02-05", history_fn=_hist({}))
        self.assertNotIn("score", out["signals"][0])

    def test_not_due_untouched_and_rule_date_is_the_due_date(self):
        # rule.date 未过：即使 last_seen+30d 已过也不判
        ledger = _ledger(_row("a", rule=_rule(date_s="2027-03-31"),
                              last_seen="2026-12-01"))
        out = signals.score_signals(ledger, "2027-02-05",
                                    history_fn=_hist({"DGS10": [("2027-01-30", 9.0)]}))
        self.assertNotIn("score", out["signals"][0])
        # 正好到期日当天开判
        out2 = signals.score_signals(ledger, "2027-03-31",
                                     history_fn=_hist({"DGS10": [("2027-03-30", 9.0)]}))
        self.assertEqual(out2["signals"][0]["score"]["verdict"], "hit")

    def test_no_data_within_grace_is_pending_then_unresolved(self):
        ledger = _ledger(_row("a", rule=_rule(date_s="2027-01-31")))
        # 到期后 7 天内无观测：数据可能还没发布，不写 score
        pending = signals.score_signals(ledger, "2027-02-07", history_fn=_hist({}))
        self.assertNotIn("score", pending["signals"][0])
        # 超过 7 天仍无观测 → unresolved(no_data)
        late = signals.score_signals(ledger, "2027-02-08", history_fn=_hist({}))
        sc = late["signals"][0]["score"]
        self.assertEqual(sc["verdict"], "unresolved")
        self.assertEqual(sc["reason"], "no_data")
        self.assertIsNone(sc["observed"])
        self.assertEqual(sc["checked_at"], "2027-02-08")

    def test_observation_lookback_stale_limit(self):
        # 观测只在到期日之前找；超过 7 天的旧点不能用
        ledger = _ledger(_row("a", rule=_rule(date_s="2027-01-31")))
        old = _hist({"DGS10": [("2027-01-20", 5.5)]})
        out = signals.score_signals(ledger, "2027-02-20", history_fn=old)
        self.assertEqual(out["signals"][0]["score"]["verdict"], "unresolved")
        self.assertEqual(out["signals"][0]["score"]["reason"], "no_data")

    def test_invalid_rules_become_unresolved_with_reason(self):
        ledger = _ledger(
            _row("nos", "缺序列", {"op": ">=", "value": 1, "date": "2027-01-31"}),
            _row("unk", "未知序列", _rule(series="NOT_A_SERIES")),
            _row("bad", "坏算子", _rule(op="==")),
            _row("nodate", "无日期", {"series": "DGS10", "op": ">=", "value": 1},
                 last_seen="2026-12-01"),
        )
        # nodate 的兜底到期日 = last_seen+30 = 2026-12-31；2027-02-05 全部已到期
        out = signals.score_signals(ledger, "2027-02-05", history_fn=_hist({}))
        rows = {r["id"]: r for r in out["signals"]}
        self.assertEqual(rows["nos"]["score"]["reason"], "no_series")
        self.assertEqual(rows["unk"]["score"]["reason"], "unknown_series")
        self.assertEqual(rows["bad"]["score"]["reason"], "invalid_rule")
        self.assertEqual(rows["nodate"]["score"]["reason"], "invalid_rule")
        for rid in ("nos", "unk", "bad", "nodate"):
            self.assertEqual(rows[rid]["score"]["verdict"], "unresolved")
            self.assertEqual(rows[rid]["score"]["checked_at"], "2027-02-05")
        # 兜底到期日未到：无日期残行在 last_seen+30 之前不动
        early = signals.score_signals(ledger, "2026-12-30", history_fn=_hist({}))
        self.assertNotIn("score", {r["id"]: r for r in early["signals"]}["nodate"])

    def test_non_padded_rule_date_rejected_and_never_stuck_pending(self):
        # _rule 用 _parse_day 校验并规范化：'2027-1-31' 不是合法 ISO 日期 → 丢 rule
        self.assertIsNone(signals._rule({"series": "DGS10", "op": ">=", "value": 5.0,
                                         "date": "2027-1-31"}))
        good = signals._rule({"series": "DGS10", "op": ">=", "value": 5.0,
                              "date": "2027-01-31"})
        self.assertEqual(good["date"], "2027-01-31")
        # validate 也丢掉非补零日期的 rule，信号本身保留
        kept = signals.validate([{
            "title": "t", "pillar": "rates", "watch": "w",
            "evidence": [{"link": "https://e.com/a"}],
            "watch_rule": {"series": "DGS10", "op": ">=", "value": 5.0,
                           "date": "2027-1-31"}}])
        self.assertEqual(len(kept), 1)
        self.assertIsNone(kept[0]["watch_rule"])
        # 手写/旧台账里残留非补零日期：按残行兜底到期记 unresolved(invalid_rule)，
        # 不会 due_day=None 永久 pending
        ledger = _ledger(
            _row("n1", "非补零日期", {"series": "DGS10", "op": ">=", "value": 5.0,
                                     "date": "2027-1-31"}, last_seen="2026-12-01"),
            _row("n2", "非补零且无 last_seen", {"series": "DGS10", "op": ">=",
                                              "value": 5.0, "date": "2027-1-31"},
                 last_seen=""),
        )
        out = signals.score_signals(ledger, "2027-02-05", history_fn=_hist({}))
        rows = {r["id"]: r for r in out["signals"]}
        for rid in ("n1", "n2"):
            self.assertEqual(rows[rid]["score"]["verdict"], "unresolved")
            self.assertEqual(rows[rid]["score"]["reason"], "invalid_rule")

    def test_stale_score_cleared_when_rule_removed(self):
        ledger = _ledger(_row("a", "A", _rule("DGS10", ">=", 5.0, "2027-01-31")))
        scored = signals.score_signals(
            ledger, "2027-02-05", history_fn=_hist({"DGS10": [("2027-01-30", 5.5)]}))
        self.assertEqual(scored["signals"][0]["score"]["verdict"], "hit")
        scored["signals"][0]["watch_rule"] = None
        out = signals.score_signals(scored, "2027-02-05",
                                    history_fn=_hist({"DGS10": [("2027-01-30", 5.5)]}))
        self.assertNotIn("score", out["signals"][0])

    def test_history_exception_skips_without_writing_unresolved(self):
        ledger = _ledger(_row("a", rule=_rule(date_s="2027-01-31")))
        def boom(_s):
            raise RuntimeError("db down")
        warns = []
        with mock.patch.object(signals.log, "warn",
                               side_effect=lambda msg, **kw: warns.append(msg)):
            out = signals.score_signals(ledger, "2027-03-01", history_fn=boom)
        self.assertNotIn("score", out["signals"][0])
        self.assertIn("signals.score_history_failed", warns)


class IdempotencyTest(unittest.TestCase):
    def test_same_day_rerun_identical(self):
        ledger = _ledger(
            _row("a", "A", _rule("DGS10", ">=", 5.0, "2027-01-31")),
            _row("b", "B", _rule("DGS10", ">=", 6.0, "2027-01-31")),
            _row("c", "C", _rule("USDCNY", "<=", 7.0, "2027-01-31")),
            _row("d", "D", None),
        )
        hist = _hist({"DGS10": [("2027-01-30", 5.5)], "USDCNY": []})
        first = signals.score_signals(ledger, "2027-03-01", history_fn=hist)
        snapshot = copy.deepcopy(first)
        second = signals.score_signals(first, "2027-03-01", history_fn=hist)
        self.assertEqual(second, snapshot)
        rows = {r["id"]: r for r in second["signals"]}
        self.assertEqual(rows["a"]["score"]["verdict"], "hit")
        self.assertEqual(rows["b"]["score"]["verdict"], "miss")
        self.assertEqual(rows["c"]["score"]["verdict"], "unresolved")
        self.assertNotIn("score", rows["d"])

    def test_final_verdict_kept_across_days_but_unresolved_rechecked(self):
        ledger = _ledger(
            _row("hit1", "H", _rule("DGS10", ">=", 5.0, "2027-01-31")),
            _row("unres", "U", _rule("USDCNY", "<=", 7.0, "2027-01-31")),
        )
        day1 = signals.score_signals(
            ledger, "2027-02-20",
            history_fn=_hist({"DGS10": [("2027-01-30", 5.5)], "USDCNY": []}))
        rows = {r["id"]: r for r in day1["signals"]}
        self.assertEqual(rows["hit1"]["score"]["checked_at"], "2027-02-20")
        self.assertEqual(rows["unres"]["score"]["verdict"], "unresolved")
        # 次日：USDCNY 数据补上了 → unresolved 转 hit；已定案的 hit 保留原 checked_at
        day2 = signals.score_signals(
            day1, "2027-02-21",
            history_fn=_hist({"DGS10": [("2027-01-30", 5.5)],
                              "USDCNY": [("2027-01-30", 6.9)]}))
        rows2 = {r["id"]: r for r in day2["signals"]}
        self.assertEqual(rows2["hit1"]["score"]["checked_at"], "2027-02-20")
        self.assertEqual(rows2["unres"]["score"]["verdict"], "hit")
        self.assertEqual(rows2["unres"]["score"]["checked_at"], "2027-02-21")

    def test_rule_change_invalidates_old_score(self):
        ledger = _ledger(_row("a", "A", _rule("DGS10", ">=", 5.0, "2027-01-31")))
        scored = signals.score_signals(
            ledger, "2027-02-05", history_fn=_hist({"DGS10": [("2027-01-30", 5.5)]}))
        self.assertEqual(scored["signals"][0]["score"]["verdict"], "hit")
        # rule 改成未来日期：旧判定作废，未到期不写新 score
        scored["signals"][0]["watch_rule"] = _rule("DGS10", ">=", 5.0, "2027-06-30")
        out = signals.score_signals(
            scored, "2027-02-05", history_fn=_hist({"DGS10": [("2027-01-30", 5.5)]}))
        self.assertNotIn("score", out["signals"][0])


class CliAndSummaryTest(unittest.TestCase):
    def _ledger_rows(self):
        return _ledger(
            _row("a", "美债破5", _rule("DGS10", ">=", 5.0, "2027-01-31")),
            _row("b", "美债破6", _rule("DGS10", ">=", 6.0, "2027-01-31")),
            _row("c", "人民币破7", _rule("USDCNY", "<=", 7.0, "2027-01-31")),
            _row("d", "无规则信号", None),
            _row("e", "未到期", _rule("DGS10", ">=", 1.0, "2027-12-31")),
        )

    def test_cli_score_writes_ledger_and_prints_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ledger.json")
            jsonio.dump_json(path, self._ledger_rows())
            hist = _hist({"DGS10": [("2027-01-30", 5.5)], "USDCNY": []})
            buf = io.StringIO()
            with mock.patch("store.market_history", side_effect=lambda s, limit=60: hist(s)), \
                    contextlib.redirect_stdout(buf):
                rc = signals.main(["--score", "--ledger", path, "--day", "2027-03-01"])
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            self.assertIn("judged=3 hit=1 miss=1 unresolved=1", out)
            self.assertIn("hit_rate=50.0", out)
            got = signals.load_ledger(path)
            rows = {r["id"]: r for r in got["signals"]}
            self.assertEqual(rows["a"]["score"]["verdict"], "hit")
            self.assertEqual(rows["b"]["score"]["verdict"], "miss")
            self.assertEqual(rows["c"]["score"]["verdict"], "unresolved")
            self.assertNotIn("score", rows["d"])
            self.assertNotIn("score", rows["e"])
            # 同日重跑：文件字节不变
            with open(path, encoding="utf-8") as f:
                before = f.read()
            with mock.patch("store.market_history", side_effect=lambda s, limit=60: hist(s)), \
                    contextlib.redirect_stdout(io.StringIO()):
                signals.main(["--score", "--ledger", path, "--day", "2027-03-01"])
            with open(path, encoding="utf-8") as f:
                after = f.read()
            self.assertEqual(before, after)

    def test_cli_without_flags_still_help_rc2(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(signals.main([]), 2)

    def test_scorecard_counts_and_recent(self):
        ledger = self._ledger_rows()
        hist = _hist({"DGS10": [("2027-01-30", 5.5)], "USDCNY": []})
        scored = signals.score_signals(ledger, "2027-03-01", history_fn=hist)
        card = signals.scorecard(scored, recent=2)
        self.assertEqual(card["judged"], 3)
        self.assertEqual(card["hit"], 1)
        self.assertEqual(card["miss"], 1)
        self.assertEqual(card["unresolved"], 1)
        self.assertEqual(card["hit_rate"], 50.0)
        self.assertEqual(card["pending"], 1)
        self.assertEqual(card["no_rule"], 1)
        self.assertEqual(len(card["recent"]), 2)
        self.assertTrue(all(r["verdict"] for r in card["recent"]))
        # 无已判定样本时命中率为 None（不显示 0% 误导）
        empty = signals.scorecard(_ledger(_row("x", rule=None)))
        self.assertIsNone(empty["hit_rate"])
        self.assertEqual(empty["judged"], 0)


class CalibrationPageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old_out = render.OUT
        self._old_site = render.SITE
        render.OUT = os.path.join(self.tmp.name, "out")
        render.SITE = os.path.join(self.tmp.name, "docs")

    def tearDown(self):
        render.OUT = self._old_out
        render.SITE = self._old_site
        self.tmp.cleanup()

    def test_calibration_page_shows_scorecard_numbers(self):
        ledger = _ledger(
            _row("a", "美债收益率破5", _rule("DGS10", ">=", 5.0, "2027-01-31")),
            _row("b", "美债收益率破6", _rule("DGS10", ">=", 6.0, "2027-01-31")),
            _row("c", "人民币跌破7", _rule("USDCNY", "<=", 7.0, "2027-01-31")),
            _row("d", "无规则信号", None),
        )
        hist = _hist({"DGS10": [("2027-01-30", 5.5)], "USDCNY": []})
        scored = signals.score_signals(ledger, "2027-03-01", history_fn=hist)
        signals.save_ledger(os.path.join(render.OUT, "signals", "ledger.json"), scored)
        with mock.patch.object(review, "build_page_content",
                               return_value="<p>既有校准正文</p>"):
            render.build_calibration_page()
        path = os.path.join(render.SITE, "calibration.html")
        with open(path, encoding="utf-8") as f:
            page = f.read()
        # 既有正文结构不动
        self.assertIn("既有校准正文", page)
        self.assertIn("信号记分卡", page)
        self.assertIn("已判定 <strong>3</strong> 条", page)
        self.assertIn("hit <strong>1</strong>", page)
        self.assertIn("miss <strong>1</strong>", page)
        self.assertIn("无法判定 <strong>1</strong>", page)
        self.assertIn("命中率 <strong>50.0%</strong>", page)
        # 最近几条：日期 / 信号 / 规则 / 判定
        self.assertIn("美债收益率破5", page)
        self.assertIn("DGS10 &gt;= 5（2027-01-31）", page)
        self.assertIn("兑现", page)
        self.assertIn("未兑现", page)
        self.assertIn("无法判定（无数据）", page)
        self.assertIn("无规则不计分", page)

    def test_calibration_page_without_ledger_renders_empty_scorecard(self):
        with mock.patch.object(review, "build_page_content",
                               return_value="<p>既有校准正文</p>"):
            render.build_calibration_page()
        with open(os.path.join(render.SITE, "calibration.html"), encoding="utf-8") as f:
            page = f.read()
        self.assertIn("信号记分卡", page)
        self.assertIn("已判定 <strong>0</strong> 条", page)
        self.assertIn("还没有到期的可判定信号", page)

    def test_run_digest_scores_before_digest_render(self):
        # digest.py 末尾会 render.build()：--score 必须在 digest 之前，当轮渲染才带记分卡
        with open(os.path.join(ROOT, "run-digest.sh"), encoding="utf-8") as f:
            sh = f.read()
        self.assertIn("signals.py --score", sh)
        self.assertLess(sh.index("signals.py --score"), sh.index("digest.py"))
        self.assertLess(sh.index("signals.py --score"), sh.index("publish.sh"))
        self.assertIn("set +e", sh)
        with open(os.path.join(ROOT, "digest.py"), encoding="utf-8") as f:
            digest_src = f.read()
        self.assertLess(digest_src.index("signals.save_ledger"),
                        digest_src.index("render.build()"))


class SignalsPageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._old_out = render.OUT
        self._old_site = render.SITE
        render.OUT = os.path.join(self.tmp.name, "out")
        render.SITE = os.path.join(self.tmp.name, "docs")

    def tearDown(self):
        render.OUT = self._old_out
        render.SITE = self._old_site

    def test_signals_page_renders_ledger_timeline(self):
        ledger = _ledger(
            _row("a", "日本加息路径", None, last_seen="2026-12-19", status="open"),
            _row("b", "航运袭击", None, last_seen="2026-12-18", status="closed"),
            _row("c", "已晋升主题", None, last_seen="2026-12-17", status="promoted"),
        )
        ledger["signals"][0].update({
            "first_seen": "2026-12-17", "days_seen": 3, "phenomenon": "现象A",
            "watch": "看 CPI",
            "evidence": [{"link": "https://e.com/a", "title": "原文A", "source": "ft",
                          "published": "2026-12-19T10:00:00Z"}],
        })
        ledger["signals"][1]["closed_reason"] = "频率回落"
        ledger["signals"][2]["question_slug"] = "promo-abc"
        signals.save_ledger(os.path.join(render.OUT, "signals", "ledger.json"), ledger)
        render.build_signals_page()
        with open(os.path.join(render.SITE, "signals.html"), encoding="utf-8") as f:
            page = f.read()
        self.assertIn("信号台账", page)
        self.assertIn("跟踪中 <strong>1</strong>", page)
        self.assertIn("已关闭 <strong>1</strong>", page)
        self.assertIn("已晋升成题 <strong>1</strong>", page)
        self.assertIn("日本加息路径", page)
        self.assertIn("出现 3 天", page)
        self.assertIn("https://e.com/a", page)
        self.assertIn("关闭原因：频率回落", page)
        self.assertIn("promo-abc", page)
        self.assertIn("简报正文不因续报改动", page)


if __name__ == "__main__":
    unittest.main()
