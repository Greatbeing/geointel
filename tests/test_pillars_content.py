import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pillars_view as pv  # noqa: E402


def it(title, source="gn-fx-rates", cat="macro_policy"):
    return {"title": title, "source": source, "category": cat, "published": "2026-12-12"}


class TestPillarsContent(unittest.TestCase):
    def test_offtopic_rerouted_or_dropped(self):
        g = pv.group([], [], [it("Huawei projects tenfold surge in Ascend AI chip shipments - SCMP"),
                              it("Football results tonight - BBC")], {})
        self.assertEqual(g["monetary"]["materials"], [])
        self.assertEqual(sum(len(x["materials"]) for x in g.values()), 0)

    def test_dedupe_and_clean(self):
        g = pv.group([], [], [it("IMF clears $1.2 billion for Pakistan - MLQ.ai"),
                              it("IMF clears $1.2 billion for Pakistan - Dawn")], {})
        self.assertEqual(len(g["monetary"]["materials"]), 1)
        self.assertEqual(pv.clean_title("Oil falls - Axios"), "Oil falls")
        h = pv.body(g)
        self.assertIn("材料不足", h)
        self.assertIn("MLQ.ai", h)


if __name__ == "__main__":
    unittest.main()
