"""L3 证据层：claims 抽取、去重、落表。"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import claims  # noqa: E402
import store  # noqa: E402


class ExtractClaimsTest(unittest.TestCase):
    def test_extracts_value_unit_context(self):
        out = claims.extract_claims("美国核心CPI同比上涨2.4%，为一年新高。")
        self.assertTrue(any(abs(v - 2.4) < 1e-9 and u == "%" for v, u, _c in out), out)
        self.assertTrue(all(c for _v, _u, c in out))

    def test_ignores_plain_numbers_without_unit(self):
        out = claims.extract_claims("2026 年 12 月 24 日，第 3 次会议。")
        self.assertEqual(out, [])

    def test_dedupes_same_claim(self):
        out = claims.extract_claims("涨幅 2.4%，涨幅 2.4%。")
        per = [x for x in out if x[0] == 2.4 and x[1] == "%"]
        self.assertEqual(len(per), 1)

    def test_units_include_bp_and_currency(self):
        out = claims.extract_claims("收益率上行 26bp，美元指数 125.9，布伦特 83.3 美元。")
        units = {u for _v, u, _c in out}
        self.assertTrue({"bp", "美元"} & units, units)


class ExtractItemsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = store.DB
        store.DB = os.path.join(self.tmp.name, "intel.db")

    def tearDown(self):
        store.DB = self.old
        self.tmp.cleanup()

    def test_writes_claims_and_is_idempotent(self):
        item = {"id": "i1", "source": "s", "region": "", "category": "world",
                "title": "美国核心CPI同比上涨2.4%", "link": "https://e.com/1",
                "summary": "涨幅为一年新高", "published": "2026-12-23T01:00:00Z",
                "weight": 1.0}
        store.upsert_many([item])
        n, cand = claims.extract_items([item])
        self.assertGreater(n, 0)
        self.assertGreaterEqual(cand, n)
        s = claims.stats()
        self.assertEqual(s["claims"], n)
        self.assertEqual(s["items_with_claims"], 1)
        n2, _ = claims.extract_items([item])   # 再跑一次不应重复
        self.assertEqual(n2, 0)


if __name__ == "__main__":
    unittest.main()
