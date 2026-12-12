import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import taxonomy as tx  # noqa: E402


class TestTaxonomy(unittest.TestCase):
    def test_source_override(self):
        self.assertEqual(tx.pillar_of({"source": "fed", "category": "finance"}), "monetary")
        self.assertEqual(tx.pillar_of({"source": "eia", "category": "finance"}), "commodities")

    def test_category_fallback(self):
        self.assertEqual(tx.pillar_of({"source": "x", "category": "ifi"}), "fiscal_sovereign")
        self.assertIsNone(tx.pillar_of({"source": "x", "category": "zzz"}))

    def test_lenses(self):
        self.assertEqual(tx.lenses_of({"region": "th", "category": "official"}), ("asean3",))
        self.assertEqual(tx.lenses_of({"region": "cn", "category": "official"}), ("global", "asean3"))
        self.assertEqual(tx.lenses_of({"region": "global", "category": "finance"}), ("global",))
        self.assertEqual(tx.lenses_of({"region": "asean3", "category": "amro"}), ("asean3",))
        self.assertEqual(tx.lenses_of({"region": "global", "category": "tech"}), ())

    def test_tag_is_copy(self):
        it = {"source": "fed", "category": "finance"}
        t = tx.tag(it)
        self.assertNotIn("pillar", it)
        self.assertEqual(t["pillar"], "monetary")

    def test_all_sources_mapped(self):
        with open(os.path.join(HERE, "sources.json"), encoding="utf-8") as f:
            srcs = json.load(f)["sources"]
        missing = [s["id"] for s in srcs if tx.pillar_of(s | {"source": s["id"]}) is None]
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
