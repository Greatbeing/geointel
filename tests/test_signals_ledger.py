"""P0：信号台账同 id 合并（merge_day）幂等与字段规则。"""
import copy
import os
import sys
import tempfile
import unittest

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


if __name__ == "__main__":
    unittest.main()
