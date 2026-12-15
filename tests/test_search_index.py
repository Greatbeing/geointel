import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import search_index as si  # noqa: E402
import site_shell  # noqa: E402
import site_style  # noqa: E402


class TokenTest(unittest.TestCase):
    def test_cjk_bigrams(self):
        t = si.tokens("出口管制升级")
        self.assertIn("出口", t)
        self.assertIn("管制", t)
        self.assertIn("出口管制升级", t)

    def test_ascii_lowercased_and_stopwords_dropped(self):
        t = si.tokens("BIS Entity List 的")
        self.assertIn("bis", t)
        self.assertIn("entity", t)
        self.assertNotIn("的", t)


class IndexTest(unittest.TestCase):
    def test_build_and_strip(self):
        idx = si.build_index([{"title": "芯片", "kicker": "k", "url": "/a.html", "date": "2026-11-01",
                               "text": "## 标题\n[链接](http://x) **粗体** `code`"}])
        self.assertEqual(len(idx), 1)
        self.assertNotIn("**", idx[0]["x"])
        self.assertNotIn("http://x", idx[0]["x"])
        self.assertIn("链接", idx[0]["x"])

    def test_strip_md_keeps_dates_and_drops_ops(self):
        idx = si.build_index([{"title": "t", "kicker": "k", "url": "/u", "date": "2026-12-12",
                               "text": "统计窗口：过去24小时\n数据截至 2026-12-11，macro-tightening"}])
        self.assertIn("2026-12-11", idx[0]["x"])
        self.assertIn("macro-tightening", idx[0]["x"])
        self.assertNotIn("统计窗口", idx[0]["x"])

    def test_clean_title_and_source(self):
        self.assertEqual(si.clean_title("Oil falls 6% - Axios"), ("Oil falls 6%", "Axios"))
        idx = si.build_index([{"title": "Fed holds rates - Reuters", "kicker": "k",
                               "url": "https://news.google.com/rss/articles/abc", "date": "2026-12-12",
                               "text": "body"}])
        self.assertEqual(idx[0]["t"], "Fed holds rates")
        self.assertEqual(idx[0]["s"], "Reuters")
        idx2 = si.build_index([{"title": "简报", "kicker": "k", "url": "/geointel/digest/x.html",
                                "date": "2026-12-12", "text": "body"}])
        self.assertEqual(idx2[0]["s"], "")

    def test_write_search_outputs(self):
        with tempfile.TemporaryDirectory() as d:
            n = si.write_search(d, [{"title": "t", "kicker": "k", "url": "/u", "date": "2026-01-01", "text": "x"}],
                                site_style.CSS, "/geointel/index.html", site_shell.WORDMARK, "<a>x</a>")
            self.assertEqual(n, 1)
            with open(os.path.join(d, "search.json"), encoding="utf-8") as f:
                self.assertEqual(json.load(f)[0]["u"], "/u")
            with open(os.path.join(d, "search.html"), encoding="utf-8") as f:
                page = f.read()
            self.assertIn("search.json", page)
            self.assertNotIn("__CSS__", page)
            for marker in ("sr-item", "sr-chip", "sr-more", "<mark>", "drawChips"):
                self.assertIn(marker, page)


if __name__ == "__main__":
    unittest.main()
