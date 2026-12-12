import json
import os
import sys
import tempfile
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ledger_view as lv  # noqa: E402


def fc(i, day, prob=60):
    return {"id": i, "prob": prob, "question": "q",
            "resolution": {"series": "DGS10", "op": ">=", "value": 4.5, "date": day}}


class TestLedgerView(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        with open(os.path.join(d, "2026-12-13-x.json"), "w", encoding="utf-8") as f:
            json.dump({"question": "Q", "forecasts": [fc("f1", "2026-12-20"), fc("f2", "2027-01-12", 30)]}, f)
        self.ledger = os.path.join(d, "l.jsonl")
        with open(self.ledger, "w", encoding="utf-8") as f:
            f.write(json.dumps({"memo": "2026-12-13-x", "id": "f2", "status": "resolved",
                                "occurred": False, "brier": 0.09}) + "\n")
        self.rows = lv.load_all(date(2026, 12, 14), d, self.ledger,
                                latest={"DGS10": {"value": 4.93, "date": "2026-12-11"}})

    def tearDown(self):
        self.tmp.cleanup()

    def test_enrich(self):
        r1 = [r for r in self.rows if r["id"] == "f1"][0]
        self.assertTrue(r1["now_true"])
        self.assertAlmostEqual(r1["gap"], 0.43)
        self.assertEqual(r1["days_left"], 6)

    def test_summary_and_strip(self):
        s = lv.summary(self.rows)
        self.assertEqual((s["open"], s["settled"], len(s["week"])), (1, 1, 1))
        h = lv.home_strip(self.rows, "/t.html")
        self.assertIn("判断账本", h)
        self.assertIn("Brier 0.090", h)

    def test_table(self):
        t = lv.forecast_table(self.rows, "/d/")
        self.assertIn("未成真", t)
        self.assertIn('href="/d/2026-12-13-x.html"', t)
        self.assertIn("暂无", lv.forecast_table([], "/d/"))
        self.assertIn("满 5 条", lv.calibration_table(self.rows))

    def test_thesis(self):
        h = lv.thesis_html({"state": "r>g <b>", "edge": "x", "chain": ["A → B"],
                            "drivers": [{"variable": "DGS10", "range": "4.6–5"}]})
        self.assertIn("&lt;b&gt;", h)
        self.assertIn("lv-chain", h)
        self.assertEqual(lv.thesis_html(None), "")

    def test_empty_inputs(self):
        self.assertEqual(lv.load_all(date(2026, 12, 14), "no/such", "no.jsonl", latest={}), [])
        self.assertIn("首批子预测", lv.home_strip([], "/t"))


if __name__ == "__main__":
    unittest.main()
