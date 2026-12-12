import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import frameworks  # noqa: E402
import market_collect  # noqa: E402
import taxonomy  # noqa: E402


class TestFrameworks(unittest.TestCase):
    def setUp(self):
        self.cards = frameworks.load()

    def test_cover_all_pillars(self):
        want = set(taxonomy.PILLARS) - {"offtopic"}
        self.assertEqual(set(self.cards), want)

    def test_series_exist(self):
        for p, c in self.cards.items():
            for v in c.get("variables") or []:
                for s in v.get("series") or []:
                    self.assertIn(s, market_collect.SERIES, "%s: %s" % (p, s))

    def test_block(self):
        b = frameworks.block("fiscal_sovereign", self.cards)
        self.assertIn("r−g", b)
        self.assertIn("材料不足", b)
        self.assertEqual(frameworks.block("nope", self.cards), "")
        self.assertEqual(frameworks.block(None, {}), "")

    def test_missing_file(self):
        self.assertEqual(frameworks.load("no/such.json"), {})


if __name__ == "__main__":
    unittest.main()
