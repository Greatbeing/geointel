"""forecast.py 的边界分支：坏输入、坏台账、数据源异常与 CLI 入口（评审 2026-12-30 P1）。

覆盖：_date 非法值、normalize 非数字 prob/value、read_ledger 坏行跳过、
iter_forecasts 坏 json 跳过、settle 默认 history_fn 与数据源抛异常时跳过本轮、
main 的 --settle / --summary 输出。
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

import forecast as fc  # noqa: E402

F = {"id": "f1", "question": "10y >= 4.5", "prob": 70,
     "resolution": {"series": "dgs10", "op": ">=", "value": 4.5, "date": "2027-01-15"}}


class ForecastBranchTest(unittest.TestCase):
    def test_date_rejects_none_and_garbage(self):
        self.assertIsNone(fc._date(None))
        self.assertIsNone(fc._date("not-a-date"))

    def test_normalize_rejects_non_numeric_prob_and_value(self):
        self.assertIsNone(fc.normalize(dict(F, prob="abc")))
        self.assertIsNone(fc.normalize(dict(F, resolution=dict(F["resolution"],
                                                               value="high"))))

    def test_read_ledger_skips_corrupt_lines(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "l.jsonl")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write('{"a": 1}\n')
                fh.write("not json\n")
                fh.write('{"a": 2}\n')
            rows = fc.read_ledger(path)
        self.assertEqual([r["a"] for r in rows], [1, 2])

    def test_iter_forecasts_skips_corrupt_json(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "bad.json"), "w", encoding="utf-8") as fh:
                fh.write("{broken")
            with open(os.path.join(d, "good.json"), "w", encoding="utf-8") as fh:
                json.dump({"generated_at": "2026-12-12T01:00:00Z", "forecasts": [F]}, fh)
            got = list(fc.iter_forecasts(d))
        self.assertEqual([m for m, _g, _f in got], ["good"])

    def test_settle_default_history_fn_uses_store(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "2026-12-12-x.json"), "w", encoding="utf-8") as fh:
                json.dump({"generated_at": "2026-12-12T01:00:00Z", "forecasts": [F]}, fh)
            ledger = os.path.join(d, "l.jsonl")
            calls = []

            def fake_history(series, limit=400):
                calls.append((series, limit))
                return [("2027-01-15", 4.0)]

            with mock.patch("store.market_history", side_effect=fake_history):
                n = fc.settle(today=date(2027, 2, 1), decisions_dir=d, ledger_path=ledger)
        self.assertEqual(n, 1)
        self.assertEqual(calls, [("DGS10", 400)])

    def test_settle_history_error_skips_this_round(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "2026-12-12-x.json"), "w", encoding="utf-8") as fh:
                json.dump({"generated_at": "2026-12-12T01:00:00Z", "forecasts": [F]}, fh)
            ledger = os.path.join(d, "l.jsonl")

            def boom(series):
                raise RuntimeError("data source down")

            n = fc.settle(today=date(2027, 2, 1), decisions_dir=d, ledger_path=ledger,
                          history_fn=boom)
        self.assertEqual(n, 0)
        self.assertEqual(fc.read_ledger(ledger), [])

    def test_main_settle_prints_count(self):
        buf = io.StringIO()
        with mock.patch.object(fc, "settle", return_value=3) as s, \
                contextlib.redirect_stdout(buf):
            rc = fc.main(["--settle", "--date", "2027-02-01"])
        self.assertEqual(rc, 0)
        self.assertIn("settled 3 forecasts", buf.getvalue())
        self.assertEqual(s.call_args[0][0], date(2027, 2, 1))

    def test_main_summary_prints_summary_and_feedback(self):
        buf = io.StringIO()
        with mock.patch.object(fc, "summary", return_value={"n": 0}), \
                mock.patch.object(fc, "prompt_feedback", return_value=""), \
                contextlib.redirect_stdout(buf):
            rc = fc.main(["--summary"])
        self.assertEqual(rc, 0)
        self.assertIn('"n": 0', buf.getvalue())
        self.assertIn("样本不足", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
