import json
import os
import sys
import tempfile
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import decide  # noqa: E402
import forecast as fc  # noqa: E402


class TestRotationState(unittest.TestCase):
    def test_write_rotation_state(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "q.json")
            qs = [{"question": "甲", "slug": "a"}, {"question": "乙", "slug": "b"}]
            decide.write_rotation_state(p, d, qs, {"a": "2026-12-10"}, today_slug="b", detail="ok")
            with open(p + ".state.json", encoding="utf-8") as f:
                rows = json.load(f)
            self.assertEqual([r["slug"] for r in rows], ["a", "b"])
            self.assertEqual(rows[0]["latest_memo"], "2026-12-10")
            self.assertTrue(rows[1]["generated_today"])
            self.assertEqual(rows[1]["detail"], "ok")
            self.assertEqual(rows[0]["detail"], "")


class TestOrphanLedger(unittest.TestCase):
    def test_orphan_rows_are_dropped(self):
        with tempfile.TemporaryDirectory() as d:
            dec = os.path.join(d, "dec")
            os.makedirs(dec)
            with open(os.path.join(dec, "2026-12-13-x.json"), "w", encoding="utf-8") as fh:
                json.dump({"generated_at": "2026-12-13T01:00:00Z",
                           "forecasts": [{"id": "f1", "prob": 60, "question": "q",
                                          "resolution": {"series": "DGS10", "op": ">=", "value": 9, "date": "2099-01-01"}}]}, fh)
            ledger = os.path.join(d, "l.jsonl")
            with open(ledger, "w", encoding="utf-8") as fh:
                # 一条来自已不存在的旧备忘录（孤儿），一条属于现存备忘录
                fh.write(json.dumps({"memo": "2026-12-01-gone", "id": "f1", "status": "resolved"}) + "\n")
                fh.write(json.dumps({"memo": "2026-12-13-x", "id": "f0", "status": "resolved"}) + "\n")
            n = fc.settle(today=date(2026, 12, 14), decisions_dir=dec, ledger_path=ledger,
                          history_fn=lambda s: [("2026-12-12", 4.0)])
            self.assertEqual(n, 0)  # f1 未到期，不结算
            keys = {(r["memo"], r["id"]) for r in fc.read_ledger(ledger)}
            self.assertEqual(keys, {("2026-12-13-x", "f0")})


if __name__ == "__main__":
    unittest.main()
