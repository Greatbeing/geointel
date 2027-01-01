import json
import os
import sys
import tempfile
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import forecast as fc  # noqa: E402

F = {"id": "f1", "question": "10y >= 4.5", "prob": 70,
     "resolution": {"series": "dgs10", "op": ">=", "value": 4.5, "date": "2027-01-15"}}
HIST = [("2027-01-14", 4.6), ("2027-01-16", 4.0), ("2027-01-05", 4.1)]


class TestForecast(unittest.TestCase):
    def test_normalize(self):
        f = fc.normalize(F)
        self.assertEqual(f["resolution"]["series"], "DGS10")
        self.assertIsNone(fc.normalize(dict(F, prob=120)))
        self.assertIsNone(fc.normalize({"prob": 50}))
        bad = dict(F, resolution=dict(F["resolution"], op="~"))
        self.assertIsNone(fc.normalize(bad))
        self.assertIsNone(fc.normalize(F, known_series={"DFF"}))

    def test_not_due(self):
        self.assertIsNone(fc.resolve(fc.normalize(F), HIST, date(2027, 1, 14)))

    def test_uses_last_obs_on_or_before_date(self):
        r = fc.resolve(fc.normalize(F), HIST, date(2027, 1, 20))
        self.assertEqual(r["observed_date"], "2027-01-14")
        self.assertTrue(r["occurred"])
        self.assertAlmostEqual(r["brier"], 0.09)

    def test_stale_waits_then_unresolvable(self):
        hist = [("2026-12-01", 5.0)]
        f = fc.normalize(F)
        self.assertIsNone(fc.resolve(f, hist, date(2027, 1, 18)))
        self.assertEqual(fc.resolve(f, hist, date(2027, 2, 1))["status"], "unresolvable")

    def test_settle_idempotent_and_feedback(self):
        with tempfile.TemporaryDirectory() as d:
            fs = [dict(F, id=f"f{i}", prob=80) for i in range(6)]
            with open(os.path.join(d, "2026-12-12-x.json"), "w", encoding="utf-8") as fh:
                json.dump({"generated_at": "2026-12-12T01:00:00Z", "forecasts": fs}, fh)
            ledger = os.path.join(d, "l.jsonl")
            hist = [("2027-01-15", 4.0)]  # 全部未发生：80% 档偏乐观
            kw = dict(today=date(2027, 2, 1), decisions_dir=d, ledger_path=ledger,
                      history_fn=lambda s: hist)
            self.assertEqual(fc.settle(**kw), 6)
            self.assertEqual(fc.settle(**kw), 0)
            rows = fc.read_ledger(ledger)
            self.assertEqual(rows[0]["horizon_days"], 34)
            fb = fc.prompt_feedback(rows)
            self.assertIn("偏乐观", fb)
            self.assertEqual(fc.prompt_feedback(rows[:3]), "")

    def test_regenerated_memo_same_id_resettles_new_prob(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "2026-12-12-x.json")
            ledger = os.path.join(d, "l.jsonl")
            hist = [("2027-01-15", 4.0)]  # occurred=False
            kw = dict(today=date(2027, 2, 1), decisions_dir=d, ledger_path=ledger,
                      history_fn=lambda s: hist)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"generated_at": "2026-12-12T01:00:00Z",
                           "forecasts": [dict(F, prob=70)]}, fh)
            self.assertEqual(fc.settle(**kw), 1)
            self.assertEqual(fc.read_ledger(ledger)[0]["prob"], 70)
            # 同名同 id 重新生成、prob 从 70 改成 20 → 旧 prob 的结算必须作废重算
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"generated_at": "2026-12-20T01:00:00Z",
                           "forecasts": [dict(F, prob=20)]}, fh)
            self.assertEqual(fc.settle(**kw), 1)
            rows = fc.read_ledger(ledger)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["prob"], 20)
            self.assertAlmostEqual(rows[0]["brier"], 0.04)
            self.assertEqual(rows[0]["generated_at"], "2026-12-20T01:00:00Z")
            self.assertEqual(fc.settle(**kw), 0)
            # 仅改命题文字（prob 不变）也算新命题 → 重结算
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"generated_at": "2026-12-21T01:00:00Z",
                           "forecasts": [dict(F, prob=20, question="10y 是否 >= 4.5")]}, fh)
            self.assertEqual(fc.settle(**kw), 1)
            rows = fc.read_ledger(ledger)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["question"], "10y 是否 >= 4.5")


if __name__ == "__main__":
    unittest.main()
