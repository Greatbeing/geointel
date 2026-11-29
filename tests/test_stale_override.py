import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import watch  # noqa: E402


class StaleOverrideTest(unittest.TestCase):
    def _t(self, series, newest):
        return {"kind": "value", "series": series, "op": ">=", "threshold": 100}

    def test_dtwexbgs_9_calendar_days_not_stale(self):
        # DTWEXBGS 按周发布且滞后 ~9 天：9 天不该判 stale
        with mock.patch.object(watch, "date") as d, \
             mock.patch.object(watch.store, "market_history") as mh:
            d.today.return_value = watch.date(2026, 11, 29)
            mh.return_value = [("2026-11-20", 123.6)]
            st, detail = watch.eval_value_trigger(self._t("DTWEXBGS", "2026-11-20"))
        self.assertIn(st, ("fired", "not-fired"))
        self.assertNotIn("过期", detail)

    def test_daily_series_9_days_stale(self):
        with mock.patch.object(watch, "date") as d, \
             mock.patch.object(watch.store, "market_history") as mh:
            d.today.return_value = watch.date(2026, 11, 29)
            mh.return_value = [("2026-11-20", 4.9)]
            st, detail = watch.eval_value_trigger(self._t("DGS10", "2026-11-20"))
        self.assertEqual(st, "stale")

    def test_dtwexbgs_21_days_still_stale(self):
        with mock.patch.object(watch, "date") as d, \
             mock.patch.object(watch.store, "market_history") as mh:
            d.today.return_value = watch.date(2026, 11, 29)
            mh.return_value = [("2026-11-08", 122.5)]
            st, _ = watch.eval_value_trigger(self._t("DTWEXBGS", "2026-11-08"))
        self.assertEqual(st, "stale")


if __name__ == "__main__":
    unittest.main()