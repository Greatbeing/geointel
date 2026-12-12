import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import render  # noqa: E402


class TestLensConfig(unittest.TestCase):
    def test_lens_loaded(self):
        self.assertIn("REGION_TERMS", render.ASEAN3_LENS)
        self.assertIs(render.REGION_TERMS, render.ASEAN3_LENS["REGION_TERMS"])

    def test_types_preserved(self):
        self.assertIsInstance(render.REGION_TERMS, tuple)
        self.assertIsInstance(render.COUNTRY_CODES, dict)
        self.assertEqual(len(render.COUNTRY_NAMES_ZH), 14)

    def test_missing_lens_is_empty(self):
        self.assertEqual(render.load_lens("no-such-lens"), {})


if __name__ == "__main__":
    unittest.main()
