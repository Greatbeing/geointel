import os
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import decide  # noqa: E402

NOW = datetime(2026, 12, 12, 1, 0, tzinfo=timezone.utc)


def f(i, series="DGS10", day="2027-01-15", prob=40):
    return {"id": i, "prob": prob,
            "resolution": {"series": series, "op": ">=", "value": 4.5, "date": day}}


class TestCleanForecasts(unittest.TestCase):
    def test_filters(self):
        out = decide.clean_forecasts([
            f("f1"), f("f1"),                 # 重复 id
            f("f2", series="XYZ"),            # 未知序列
            f("f3", day="2026-12-12"),        # 结算日不晚于生成日
            f("f4", prob=150),                # 概率越界
            "junk", f("f5", series="usdcny"),
        ], NOW)
        self.assertEqual([x["id"] for x in out], ["f1", "f5"])
        self.assertEqual(out[1]["resolution"]["series"], "USDCNY")

    def test_none(self):
        self.assertEqual(decide.clean_forecasts(None, NOW), [])

    def test_template_mentions_forecasts(self):
        p = decide.TEMPLATE.format(question="q", horizon=90, days=30, n=0,
                                   material="", market_table="", calibration="")
        self.assertIn('"forecasts"', p)


if __name__ == "__main__":
    unittest.main()
