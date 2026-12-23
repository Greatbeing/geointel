"""L1a：digest 时间窗不再被 600 条硬截断。"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import store  # noqa: E402


class RecentWindowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.orig_db = store.DB
        store.DB = os.path.join(self.tmp.name, "intel.db")
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        rows = [{
            "id": "id-%d" % i, "source": "s", "region": "", "category": "world",
            "title": "t%d" % i, "link": "https://e.com/%d" % i, "summary": "",
            "published": now, "weight": 1.0,
        } for i in range(700)]
        store.upsert_many(rows)

    def tearDown(self):
        store.DB = self.orig_db
        self.tmp.cleanup()

    def test_limit_none_returns_whole_window(self):
        got = store.recent(hours=24, limit=None)
        self.assertEqual(len(got), 700)

    def test_limit_still_caps_when_given(self):
        self.assertEqual(len(store.recent(hours=24, limit=600)), 600)

    def test_digest_asks_for_the_whole_window(self):
        with open(os.path.join(ROOT, "digest.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn("store.recent(hours=args.hours, limit=None)", src)
        self.assertNotIn("store.recent(hours=args.hours, limit=600)", src)


if __name__ == "__main__":
    unittest.main()
