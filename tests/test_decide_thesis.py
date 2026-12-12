import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import decide  # noqa: E402


class TestThesis(unittest.TestCase):
    def test_clean(self):
        t = decide.clean_thesis({"state": " r>g ", "view": 3, "chain": ["A → B [1]", 5, ""],
                                 "drivers": [{"variable": "DGS10", "range": "4.6–5.0"}, "x", {}]})
        self.assertEqual(t["state"], "r>g")
        self.assertNotIn("view", t)
        self.assertEqual(t["chain"], ["A → B [1]"])
        self.assertEqual(len(t["drivers"]), 1)

    def test_none(self):
        self.assertIsNone(decide.clean_thesis(None))
        self.assertIsNone(decide.clean_thesis({"chain": []}))

    def test_template(self):
        p = decide.TEMPLATE.format(question="q", horizon=90, days=30, n=0,
                                   material="", market_table="", calibration="")
        for s in ('"thesis"', "## 2A.", "## 2B."):
            self.assertIn(s, p)


if __name__ == "__main__":
    unittest.main()
