import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import decide  # noqa: E402
import store  # noqa: E402


class TestSearchMatched(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = store.DB
        store.DB = os.path.join(self.tmp.name, "t.db")
        now = store.iso(store.now_utc())
        store.upsert_many([
            {"id": "a", "source": "s1", "title": "Semiconductor export controls tighten", "published": now},
            {"id": "b", "source": "bbc-world", "title": "Football results", "published": now},
        ])

    def tearDown(self):
        store.DB = self.old
        self.tmp.cleanup()

    def test_matched_flag(self):
        rows = store.search("半导体", limit=5)
        by_id = {r["id"]: r for r in rows}
        self.assertIn("a", by_id)
        self.assertTrue(by_id["a"]["matched"])
        # matched 与新版 fallback 互补：补位行必须 matched=False
        for r in rows:
            self.assertEqual(r["matched"], not r.get("fallback", False))

    def test_material_marks_fallback(self):
        out = decide.material([
            {"source": "bbc-world", "published": "2026-12-01", "title": "FB", "matched": False},
            {"source": "bbc-world", "published": "2026-12-01", "title": "SC", "matched": True},
        ])
        lines = out.splitlines()
        self.assertIn("背景·未命中检索", lines[0])
        self.assertNotIn("背景·未命中检索", lines[1])


if __name__ == "__main__":
    unittest.main()
