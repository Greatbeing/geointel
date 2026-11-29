import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import watch  # noqa: E402


class AliasTest(unittest.TestCase):
    def test_dxy_maps_to_broad_dollar(self):
        t = watch.infer_series({"kind": "value", "threshold": 110,
                                "description": "美元指数 DXY 站上 110"})
        self.assertEqual(t["series"], "DTWEXBGS")
        self.assertEqual(t["op"], ">=")

    def test_us10y_maps(self):
        t = watch.infer_series({"kind": "value", "threshold": 5.25,
                                "description": "美债10年期收益率 US10Y 突破 5.25%"})
        self.assertEqual(t["series"], "DGS10")

    def test_explicit_alias_series_rewritten(self):
        # 备忘录直接写了 series: DXY 的情况：eval 前也换掉
        t = {"kind": "value", "series": "DXY", "op": ">=", "threshold": 110}
        watch.apply_series_alias(t)
        self.assertEqual(t["series"], "DTWEXBGS")

    def test_unknown_alias_untouched(self):
        t = {"kind": "value", "series": "DFF", "op": ">=", "threshold": 4.5}
        watch.apply_series_alias(t)
        self.assertEqual(t["series"], "DFF")


if __name__ == "__main__":
    unittest.main()