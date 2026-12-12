import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import decide  # noqa: E402
import market_collect as mc  # noqa: E402


class TestSeriesG1(unittest.TestCase):
    def test_forecast_whitelist_matches_daily_series(self):
        self.assertEqual(decide.FORECAST_SERIES, set(mc.FORECASTABLE))

    def test_monthly_not_forecastable(self):
        for k in ("DE10Y", "JP10Y", "COPPER", "CPILFESL"):
            self.assertNotIn(k, decide.FORECAST_SERIES)

    def test_fred_map_targets_registered(self):
        for name in mc.FRED_MAP.values():
            self.assertIn(name, mc.SERIES)

    def test_dashboard_series_registered(self):
        for row in mc.DASHBOARD_ROWS:
            for name in row:
                self.assertIn(name, mc.SERIES)

    def test_new_series_forecastable(self):
        f = {"id": "f1", "question": "q", "prob": 40,
             "resolution": {"series": "BRENT", "op": ">=", "value": 80, "date": "2099-01-01"}}
        self.assertIsNotNone(decide.forecast.normalize(f, known_series=decide.FORECAST_SERIES))


if __name__ == "__main__":
    unittest.main()
