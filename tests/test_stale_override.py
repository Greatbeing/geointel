import os
import sys
import unittest
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import watch  # noqa: E402
from watch import eval_value_trigger as evt  # noqa: E402


class StaleOverrideTest(unittest.TestCase):
    def _t(self, series):
        return {"kind": "value", "series": series, "op": ">=", "threshold": 100}

    def _run(self, hist, today):
        with mock.patch.object(watch.store, "market_history", return_value=hist), \
             mock.patch.object(watch, "datetime") as dt:
            dt.now.return_value.date.return_value = today
            dt.strptime.side_effect = lambda s, f: __import__("datetime").datetime.strptime(s, f)
            return evt(self._t(hist and "DTWEXBGS" or "DTWEXBGS"))

    def test_dtwexbgs_9_days_not_stale(self):
        # DTWEXBGS 按周发布且滞后约 9 天：9 天不该判 stale
        st, detail = self._run([("2026-11-20", 123.6)], date(2026, 11, 29))
        self.assertIn(st, ("fired", "not-fired"))

    def test_daily_series_still_stale(self):
        with mock.patch.object(watch.store, "market_history", return_value=[("2026-11-20", 4.9)]), \
             mock.patch.object(watch, "datetime") as dt:
            dt.now.return_value.date.return_value = date(2026, 11, 29)
            dt.strptime.side_effect = lambda s, f: __import__("datetime").datetime.strptime(s, f)
            st, _ = evt(self._t("DGS10"))
        self.assertEqual(st, "stale")

    def test_dtwexbgs_21_days_stale(self):
        with mock.patch.object(watch.store, "market_history", return_value=[("2026-11-08", 122.5)]), \
             mock.patch.object(watch, "datetime") as dt:
            dt.now.return_value.date.return_value = date(2026, 11, 29)
            dt.strptime.side_effect = lambda s, f: __import__("datetime").datetime.strptime(s, f)
            st, _ = evt(self._t("DTWEXBGS"))
        self.assertEqual(st, "stale")


if __name__ == "__main__":
    unittest.main()