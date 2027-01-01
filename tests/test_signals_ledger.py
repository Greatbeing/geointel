"""信号台账：同 id 合并（P0）+ 续报/关闭/动作兜底/close-stale（P1-B）。"""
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
import signals  # noqa: E402


def _sig(sid="aaaa1111", **kw):
    sig = {
        "id": sid,
        "title": "日本央行加息路径",
        "pillar": "monetary",
        "phenomenon": "现象 v1",
        "why": "原因 v1",
        "watch": "观察 v1",
        "watch_rule": {"series": "DGS10", "op": ">=", "value": 5.0, "date": "2027-01-31"},
        "evidence": [{"link": "https://e.com/a", "title": "A", "source": "ft",
                      "published": "2026-12-18T10:00:00Z"}],
    }
    sig.update(kw)
    return sig


class MergeDayTest(unittest.TestCase):
    def test_new_entry_sets_first_last_seen_and_days_seen(self):
        ledger = signals.merge_day({"signals": []}, "2027-01-02", [_sig()])
        rows = ledger["signals"]
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["id"], "aaaa1111")
        self.assertEqual(row["first_seen"], "2027-01-02")
        self.assertEqual(row["last_seen"], "2027-01-02")
        self.assertEqual(row["days_seen"], 1)
        self.assertEqual(row["status"], "open")
        self.assertIsNone(row["question_slug"])
        self.assertIsNone(row["closed_reason"])
        self.assertEqual(row["watch_rule"]["series"], "DGS10")
        self.assertEqual([e["link"] for e in row["evidence"]], ["https://e.com/a"])

    def test_same_day_twice_is_idempotent(self):
        first = signals.merge_day({"signals": []}, "2027-01-02", [_sig()])
        snapshot = copy.deepcopy(first)
        second = signals.merge_day(first, "2027-01-02", [_sig()])
        self.assertEqual(second, snapshot)
        self.assertEqual(first, snapshot)  # 入参不被原地修改
        row = second["signals"][0]
        self.assertEqual(row["days_seen"], 1)
        self.assertEqual(row["last_seen"], "2027-01-02")

    def test_merges_across_days_and_appends_new_evidence(self):
        day1 = "2027-01-02"
        day2 = "2027-01-03"
        ledger = signals.merge_day({"signals": []}, day1, [_sig()])
        sig2 = _sig(
            phenomenon="现象 v2",
            why="原因 v2",
            watch="观察 v2",
            watch_rule=None,
            evidence=[
                {"link": "https://e.com/a", "title": "A", "source": "ft",
                 "published": "2026-12-18T10:00:00Z"},
                {"link": "https://e.com/b", "title": "B", "source": "boj",
                 "published": "2027-01-02T10:00:00Z"},
            ],
        )
        ledger = signals.merge_day(ledger, day2, [sig2])
        self.assertEqual(len(ledger["signals"]), 1)
        row = ledger["signals"][0]
        self.assertEqual(row["first_seen"], day1)
        self.assertEqual(row["last_seen"], day2)
        self.assertEqual(row["days_seen"], 2)
        self.assertEqual(row["phenomenon"], "现象 v2")
        self.assertEqual(row["why"], "原因 v2")
        self.assertEqual(row["watch"], "观察 v2")
        # 旧的 rule 保留（新信号没给 rule 不清空）；evidence 去重追加
        self.assertEqual(row["watch_rule"]["series"], "DGS10")
        self.assertEqual([e["link"] for e in row["evidence"]],
                         ["https://e.com/a", "https://e.com/b"])

    def test_rerun_day2_is_idempotent(self):
        ledger = signals.merge_day({"signals": []}, "2027-01-02", [_sig()])
        ledger = signals.merge_day(ledger, "2027-01-03", [_sig(phenomenon="v2")])
        snapshot = copy.deepcopy(ledger)
        ledger = signals.merge_day(ledger, "2027-01-03", [_sig(phenomenon="v2")])
        self.assertEqual(ledger, snapshot)
        self.assertEqual(ledger["signals"][0]["days_seen"], 2)

    def test_older_day_does_not_reduce_last_seen_or_bump_days(self):
        ledger = signals.merge_day({"signals": []}, "2027-01-05", [_sig()])
        ledger = signals.merge_day(ledger, "2027-01-04", [_sig()])
        row = ledger["signals"][0]
        self.assertEqual(row["first_seen"], "2027-01-05")
        self.assertEqual(row["last_seen"], "2027-01-05")
        self.assertEqual(row["days_seen"], 1)

    def test_distinct_ids_kept_apart(self):
        ledger = signals.merge_day({"signals": []}, "2027-01-02",
                                   [_sig("aaaa1111"), _sig("bbbb2222", title="另一条")])
        self.assertEqual([r["id"] for r in ledger["signals"]], ["aaaa1111", "bbbb2222"])
        ledger = signals.merge_day(ledger, "2027-01-03", [_sig("bbbb2222", title="另一条")])
        rows = {r["id"]: r for r in ledger["signals"]}
        self.assertEqual(rows["aaaa1111"]["days_seen"], 1)
        self.assertEqual(rows["bbbb2222"]["days_seen"], 2)

    def test_ledger_roundtrip_and_corrupt_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "signals", "ledger.json")
            self.assertEqual(signals.load_ledger(path)["signals"], [])
            ledger = signals.merge_day({"signals": []}, "2027-01-02", [_sig()])
            signals.save_ledger(path, ledger)
            self.assertEqual(signals.load_ledger(path), ledger)
            with open(path, "w", encoding="utf-8") as f:
                f.write("{broken")
            self.assertEqual(signals.load_ledger(path)["signals"], [])
            jsonio.dump_json(path, ["not", "a", "dict"])
            self.assertEqual(signals.load_ledger(path)["signals"], [])


class ActionMergeTest(unittest.TestCase):
    def test_continue_merges_to_ledger_id_and_refreshes_seen(self):
        ledger = signals.merge_day({"signals": []}, "2027-01-02", [_sig()])
        cont = _sig(
            "bbbb2222", title="改名后的标题", action="continue",
            ledger_id="aaaa1111", phenomenon="现象 v2", why="原因 v2",
            watch="观察 v2", watch_rule=None,
            evidence=[
                {"link": "https://e.com/a", "title": "A", "source": "ft",
                 "published": "2026-12-18T10:00:00Z"},
                {"link": "https://e.com/b", "title": "B", "source": "boj",
                 "published": "2027-01-02T10:00:00Z"},
            ],
        )
        out = signals.merge_day(ledger, "2027-01-03", [cont])
        self.assertEqual(len(out["signals"]), 1)
        row = out["signals"][0]
        self.assertEqual(row["id"], "aaaa1111")
        self.assertEqual(row["title"], "日本央行加息路径")
        self.assertEqual(row["first_seen"], "2027-01-02")
        self.assertEqual(row["last_seen"], "2027-01-03")
        self.assertEqual(row["days_seen"], 2)
        self.assertEqual(row["phenomenon"], "现象 v2")
        self.assertEqual(row["why"], "原因 v2")
        self.assertEqual(row["watch"], "观察 v2")
        self.assertEqual(row["watch_rule"]["series"], "DGS10")
        self.assertEqual([e["link"] for e in row["evidence"]],
                         ["https://e.com/a", "https://e.com/b"])
        snapshot = copy.deepcopy(out)
        self.assertEqual(signals.merge_day(out, "2027-01-03", [cont]), snapshot)

    def test_continue_unknown_ledger_id_falls_back_to_new(self):
        ledger = signals.merge_day({"signals": []}, "2027-01-02", [_sig()])
        cont = _sig("cccc3333", title="另一条新信号", action="continue",
                    ledger_id="deadbeef", phenomenon="p")
        out = signals.merge_day(ledger, "2027-01-03", [cont])
        rows = {r["id"]: r for r in out["signals"]}
        self.assertIn("cccc3333", rows)
        self.assertEqual(rows["cccc3333"]["status"], "open")
        self.assertEqual(rows["cccc3333"]["first_seen"], "2027-01-03")
        self.assertEqual(rows["aaaa1111"]["days_seen"], 1)

    def test_malformed_action_falls_back_to_new(self):
        ledger = signals.merge_day({"signals": []}, "2027-01-02",
                                   [_sig("dddd4444", action="bogus",
                                         title="畸形动作信号", ledger_id="aaaa1111")])
        self.assertEqual(len(ledger["signals"]), 1)
        row = ledger["signals"][0]
        self.assertEqual(row["id"], "dddd4444")
        self.assertEqual(row["status"], "open")
        self.assertEqual(row["first_seen"], "2027-01-02")

    def test_close_sets_status_and_reason_idempotently(self):
        ledger = signals.merge_day({"signals": []}, "2027-01-02", [_sig()])
        close = {"id": "aaaa1111", "action": "close", "ledger_id": "aaaa1111",
                 "closed_reason": "目标已兑现"}
        out = signals.merge_day(ledger, "2027-01-03", [close])
        row = out["signals"][0]
        self.assertEqual(row["status"], "closed")
        self.assertEqual(row["closed_reason"], "目标已兑现")
        self.assertEqual(row["days_seen"], 1)
        self.assertEqual(row["last_seen"], "2027-01-02")
        warns = []
        with mock.patch.object(signals.log, "warn",
                               side_effect=lambda msg, **kw: warns.append(msg)):
            again = signals.merge_day(out, "2027-01-03", [close])
        self.assertEqual(again, out)  # 已 closed 的再关被拒，结果幂等
        self.assertIn("signals.close_rejected", warns)

    def test_close_non_open_rows_rejected_without_change(self):
        ledger = signals.merge_day({"signals": []}, "2027-01-02", [
            _sig("open0001", title="开放行"),
            _sig("promo001", title="晋升行"),
            _sig("dorm0001", title="休眠行"),
            _sig("clos0001", title="已关行"),
        ])
        rows = {r["id"]: r for r in ledger["signals"]}
        rows["promo001"]["status"] = "promoted"
        rows["promo001"]["question_slug"] = "q-demo"
        rows["dorm0001"]["status"] = "dormant"
        rows["clos0001"]["status"] = "closed"
        rows["clos0001"]["closed_reason"] = "旧理由"
        snapshot = copy.deepcopy(ledger)
        warns = []
        with mock.patch.object(signals.log, "warn",
                               side_effect=lambda msg, **kw: warns.append((msg, kw))):
            out = signals.merge_day(ledger, "2027-01-03", [
                {"action": "close", "ledger_id": "promo001",
                 "closed_reason": "不该生效"},
                {"action": "close", "ledger_id": "dorm0001",
                 "closed_reason": "不该生效"},
                {"action": "close", "ledger_id": "clos0001",
                 "closed_reason": "不该覆盖"},
                {"action": "close", "ledger_id": "open0001",
                 "closed_reason": "正常关闭"},
            ])
        got = {r["id"]: r for r in out["signals"]}
        snap = {r["id"]: r for r in snapshot["signals"]}
        self.assertEqual(got["promo001"], snap["promo001"])
        self.assertEqual(got["promo001"]["status"], "promoted")
        self.assertEqual(got["promo001"]["question_slug"], "q-demo")
        self.assertIsNone(got["promo001"]["closed_reason"])
        self.assertEqual(got["dorm0001"], snap["dorm0001"])
        self.assertEqual(got["clos0001"], snap["clos0001"])
        self.assertEqual(got["clos0001"]["closed_reason"], "旧理由")
        self.assertEqual(got["open0001"]["status"], "closed")
        self.assertEqual(got["open0001"]["closed_reason"], "正常关闭")
        rejected = [kw for msg, kw in warns if msg == "signals.close_rejected"]
        self.assertEqual(len(rejected), 3)
        self.assertTrue(all(kw.get("reason") == "not_open" for kw in rejected))

    def test_closed_signal_reappearing_as_new_reopens(self):
        ledger = signals.merge_day({"signals": []}, "2027-01-02", [_sig()])
        ledger = signals.merge_day(ledger, "2027-01-03", [
            {"action": "close", "ledger_id": "aaaa1111", "closed_reason": "结束"}])
        self.assertEqual(ledger["signals"][0]["status"], "closed")
        new_ev = {"link": "https://e.com/new", "title": "N", "source": "ft",
                  "published": "2027-01-04T10:00:00Z"}
        out = signals.merge_day(ledger, "2027-01-05", [
            _sig(action="new", phenomenon="重新出现", evidence=[new_ev])])
        self.assertEqual(len(out["signals"]), 1)
        row = out["signals"][0]
        self.assertEqual(row["status"], "open")
        self.assertIsNone(row["closed_reason"])
        self.assertEqual(row["last_seen"], "2027-01-05")
        self.assertEqual(row["days_seen"], 2)
        self.assertEqual(row["phenomenon"], "重新出现")
        self.assertEqual([e["link"] for e in row["evidence"]],
                         ["https://e.com/a", "https://e.com/new"])

    def test_dormant_signal_reappearing_as_new_reopens(self):
        ledger = signals.merge_day({"signals": []}, "2027-01-02", [_sig()])
        ledger = signals.close_stale(ledger, "2027-02-01")
        self.assertEqual(ledger["signals"][0]["status"], "dormant")
        out = signals.merge_day(ledger, "2027-02-02", [_sig()])
        row = out["signals"][0]
        self.assertEqual(row["status"], "open")
        self.assertIsNone(row["closed_reason"])
        self.assertEqual(row["last_seen"], "2027-02-02")
        self.assertEqual(row["days_seen"], 2)

    def test_promoted_signal_new_keeps_promoted(self):
        ledger = signals.merge_day({"signals": []}, "2027-01-02", [_sig()])
        ledger["signals"][0]["status"] = "promoted"
        ledger["signals"][0]["question_slug"] = "q-demo"
        out = signals.merge_day(ledger, "2027-01-05", [_sig(phenomenon="补充")])
        row = out["signals"][0]
        self.assertEqual(row["status"], "promoted")
        self.assertEqual(row["question_slug"], "q-demo")
        self.assertEqual(row["phenomenon"], "补充")
        self.assertEqual(row["last_seen"], "2027-01-05")
        self.assertEqual(row["days_seen"], 2)

    def test_close_accepts_why_as_reason(self):
        ledger = signals.merge_day({"signals": []}, "2027-01-02", [_sig()])
        out = signals.merge_day(ledger, "2027-01-03", [
            {"action": "close", "ledger_id": "aaaa1111", "why": "逻辑失效"}])
        row = out["signals"][0]
        self.assertEqual(row["status"], "closed")
        self.assertEqual(row["closed_reason"], "逻辑失效")

    def test_close_unknown_id_is_rejected(self):
        ledger = signals.merge_day({"signals": []}, "2027-01-02", [_sig()])
        snapshot = copy.deepcopy(ledger)
        warns = []
        with mock.patch.object(signals.log, "warn",
                               side_effect=lambda msg, **kw: warns.append(msg)):
            out = signals.merge_day(ledger, "2027-01-03", [
                {"id": "zzzz9999", "action": "close", "ledger_id": "nope",
                 "title": "x", "pillar": "monetary", "why": "理由",
                 "watch": "w", "evidence": [{"link": "https://e.com/a"}]}])
        self.assertEqual(out, snapshot)
        self.assertIn("signals.close_rejected", warns)

    def test_close_without_reason_is_rejected(self):
        ledger = signals.merge_day({"signals": []}, "2027-01-02", [_sig()])
        snapshot = copy.deepcopy(ledger)
        with mock.patch.object(signals.log, "warn"):
            out = signals.merge_day(ledger, "2027-01-03", [
                {"action": "close", "ledger_id": "aaaa1111"}])
        self.assertEqual(out, snapshot)


class NormalizeActionTest(unittest.TestCase):
    def setUp(self):
        self.ledger = signals.merge_day(
            {"signals": []}, "2027-01-02",
            [_sig("aaaa1111"), _sig("bbbb2222", title="另一条", watch="观察 B")])
        self.items = [{"title": "m", "source": "ft", "link": "https://e.com/1",
                       "published": "2026-12-18T10:00:00Z"}]

    def test_actions_normalized_and_invalid_fallbacks(self):
        raw = {"signals": [
            {"action": "continue", "ledger_id": "aaaa1111", "title": "随便写",
             "pillar": "rates", "phenomenon": "p2", "why": "y2", "watch": "w2",
             "evidence": [1]},
            {"action": "close", "ledger_id": "nope", "title": "x",
             "pillar": "monetary", "why": "r", "watch": "w", "evidence": [1]},
            {"action": "close", "ledger_id": "bbbb2222", "why": "地缘缓和"},
            {"action": "weird", "ledger_id": "aaaa1111", "title": "新主题",
             "pillar": "fx", "phenomenon": "p", "why": "y", "watch": "w",
             "evidence": [1]},
            {"action": "continue", "ledger_id": "deadbeef", "title": "兜底新信号",
             "pillar": "rates", "phenomenon": "p", "why": "y", "watch": "w",
             "evidence": [1]},
        ]}
        warns = []
        with mock.patch.object(signals.log, "warn",
                               side_effect=lambda msg, **kw: warns.append(msg)):
            got = signals.normalize_signals(raw, self.items, ledger=self.ledger)
        self.assertEqual(len(got), 4)
        # continue：id/title/pillar 以台账为准，字段用今天的新值
        cont = [s for s in got if s["action"] == "continue"][0]
        self.assertEqual(cont["id"], "aaaa1111")
        self.assertEqual(cont["ledger_id"], "aaaa1111")
        self.assertEqual(cont["title"], "日本央行加息路径")
        self.assertEqual(cont["pillar"], "monetary")
        self.assertEqual(cont["phenomenon"], "p2")
        # close：只认台账 id；缺失的 title/pillar/watch/evidence 从台账补
        close = [s for s in got if s["action"] == "close"][0]
        self.assertEqual(close["id"], "bbbb2222")
        self.assertEqual(close["ledger_id"], "bbbb2222")
        self.assertEqual(close["closed_reason"], "地缘缓和")
        self.assertEqual(close["title"], "另一条")
        self.assertEqual(close["pillar"], "monetary")
        self.assertEqual(close["watch"], "观察 B")
        self.assertEqual(close["evidence"][0]["link"], "https://e.com/a")
        self.assertFalse(any(s["ledger_id"] == "nope" for s in got))
        # 畸形 action → new，ledger_id 丢弃
        weird = [s for s in got if s["title"] == "新主题"][0]
        self.assertEqual(weird["action"], "new")
        self.assertIsNone(weird["ledger_id"])
        self.assertEqual(weird["id"], signals.signal_id("fx", "新主题"))
        # continue 引用未知 ledger_id → 兜底为 new
        fallback = [s for s in got if s["title"] == "兜底新信号"][0]
        self.assertEqual(fallback["action"], "new")
        self.assertIsNone(fallback["ledger_id"])
        for code in ("signals.invalid_action", "signals.close_rejected",
                     "signals.continue_fallback_new", "signals.invalid"):
            self.assertIn(code, warns)

    def test_close_missing_reason_rejected(self):
        raw = {"signals": [
            {"action": "close", "ledger_id": "aaaa1111", "evidence": [1]},
        ]}
        warns = []
        with mock.patch.object(signals.log, "warn",
                               side_effect=lambda msg, **kw: warns.append(msg)):
            got = signals.normalize_signals(raw, self.items, ledger=self.ledger)
        self.assertEqual(got, [])
        self.assertIn("signals.close_rejected", warns)

    def test_non_list_raw_warns_and_returns_empty(self):
        for bad in ({"signals": "nope"}, {"nothing": 1}, "text", None, 5):
            warns = []
            with mock.patch.object(signals.log, "warn",
                                   side_effect=lambda msg, **kw: warns.append(msg)):
                self.assertEqual(signals.normalize_signals(bad, []), [])
            self.assertIn("signals.not_list", warns)


class CloseStaleTest(unittest.TestCase):
    @staticmethod
    def _row(sid, last_seen, status="open"):
        return {
            "id": sid, "title": sid, "pillar": "monetary",
            "phenomenon": "", "why": "", "watch": "w", "watch_rule": None,
            "evidence": [], "first_seen": last_seen, "last_seen": last_seen,
            "days_seen": 3, "status": status, "question_slug": None,
            "closed_reason": None,
        }

    def _ledger(self):
        return {"version": 1, "signals": [
            self._row("o21", "2027-01-01"),
            self._row("o22", "2026-12-31"),
            self._row("old", "2026-12-01"),
            self._row("closed", "2026-12-01", "closed"),
            self._row("promo", "2026-12-01", "promoted"),
            self._row("dorm", "2026-12-01", "dormant"),
        ]}

    def test_only_old_open_rows_become_dormant(self):
        ledger = self._ledger()
        snapshot = copy.deepcopy(ledger)
        out = signals.close_stale(ledger, "2027-01-22")
        self.assertEqual(ledger, snapshot)  # 入参不被原地修改
        statuses = {r["id"]: r["status"] for r in out["signals"]}
        # 正好 21 天不算「超过」；22 天及以上才 dormant；非 open 一律不动
        self.assertEqual(statuses, {
            "o21": "open", "o22": "dormant", "old": "dormant",
            "closed": "closed", "promo": "promoted", "dorm": "dormant",
        })
        self.assertEqual(len(out["signals"]), 6)  # 只标不删
        self.assertEqual(out["signals"][2]["first_seen"], "2026-12-01")
        self.assertEqual(signals.close_stale(out, "2027-01-22"), out)

    def test_cli_close_stale_updates_ledger_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ledger.json")
            jsonio.dump_json(path, self._ledger())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = signals.main(["--close-stale", "--ledger", path,
                                   "--day", "2027-01-22"])
            self.assertEqual(rc, 0)
            self.assertIn("2 -> dormant", buf.getvalue())
            got = signals.load_ledger(path)
            statuses = {r["id"]: r["status"] for r in got["signals"]}
            self.assertEqual(statuses["o22"], "dormant")
            self.assertEqual(statuses["old"], "dormant")
            self.assertEqual(statuses["o21"], "open")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(signals.main(["--ledger", path]), 2)


if __name__ == "__main__":
    unittest.main()
