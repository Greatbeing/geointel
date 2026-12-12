import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import render  # noqa: E402
import taxonomy as tx  # noqa: E402


class TestLensIsolation(unittest.TestCase):
    def test_global_only_source_not_in_asean3_panel(self):
        it = {"id": "x", "source": "gn-china-macro", "category": "finance", "region": "asia",
              "title": "China GDP growth slows as inflation eases", "summary": "",
              "published": "2026-12-10T00:00:00Z"}
        self.assertEqual(render.amro_material([it], [])["regional"], [])
        self.assertEqual(tx.lenses_of(it), ("global",))

    def test_legacy_source_still_in_panel(self):
        it = {"id": "y", "source": "gn-china-econ", "category": "finance", "region": "asia",
              "title": "China GDP growth slows as inflation eases", "summary": "",
              "published": "2026-12-10T00:00:00Z"}
        self.assertEqual(len(render.amro_material([it], [])["regional"]), 1)


if __name__ == "__main__":
    unittest.main()
