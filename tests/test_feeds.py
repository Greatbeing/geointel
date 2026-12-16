"""feeds：Atom、sitemap、robots。

线上实测三者原本都是 404：423 页每天更新的站点没有订阅入口，也没有给搜索引擎的
地图。这里钉住格式正确性（XML 可解析、URL 绝对、日期合规、转义正确）。
"""
import os
import sys
import unittest
from xml.etree import ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import feeds  # noqa: E402

NS = {"a": "http://www.w3.org/2005/Atom"}
SM = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}

ENTRIES = [
    {"title": "每日简报 · 2026 年 12 月 16 日",
     "link": "https://greatbeing.github.io/geointel/digest/2026-12-16.html",
     "updated": "2026-12-16T01:30:42Z"},
    {"title": "未来 90 天美国关税与出口管制是否升级？",
     "link": "https://greatbeing.github.io/geointel/decisions/2026-12-16-tariffs-90d.html",
     "updated": "2026-12-16T01:00:25Z"},
]


class AtomTest(unittest.TestCase):
    def _parse(self, entries=ENTRIES, **kw):
        xml = feeds.atom(entries,
                         feed_url="https://greatbeing.github.io/geointel/feed.xml",
                         site_url="https://greatbeing.github.io/geointel/index.html",
                         title="geointel · 更新", subtitle="判断留痕，到期对账。", **kw)
        return ET.fromstring(xml.encode("utf-8"))

    def test_valid_atom_and_entries(self):
        root = self._parse()
        self.assertEqual(root.tag, "{http://www.w3.org/2005/Atom}feed")
        got = root.findall("a:entry", NS)
        self.assertEqual(len(got), 2)
        self.assertEqual(got[0].find("a:title", NS).text, ENTRIES[0]["title"])
        self.assertEqual(got[0].find("a:link", NS).get("href"), ENTRIES[0]["link"])
        self.assertEqual(got[0].find("a:updated", NS).text, "2026-12-16T01:30:42Z")

    def test_feed_updated_is_latest_entry(self):
        root = self._parse()
        self.assertEqual(root.find("a:updated", NS).text, "2026-12-16T01:30:42Z")

    def test_missing_time_becomes_rfc3339(self):
        root = self._parse([{"title": "x", "link": "https://e/x", "updated": "2026-12-16"}])
        self.assertEqual(root.find("a:entry/a:updated", NS).text, "2026-12-16T00:00:00Z")

    def test_titles_are_xml_escaped(self):
        root = self._parse([{"title": "a < b & \"c\" & 'd'", "link": "https://e/x?a=1&b=2",
                             "updated": "2026-12-16T00:00:00Z"}])
        e = root.find("a:entry", NS)
        self.assertEqual(e.find("a:title", NS).text, "a < b & \"c\" & 'd'")
        self.assertEqual(e.find("a:link", NS).get("href"), "https://e/x?a=1&b=2")

    def test_empty_entries_still_valid(self):
        root = self._parse([])
        self.assertEqual(root.findall("a:entry", NS), [])


class SitemapTest(unittest.TestCase):
    def test_sitemap_has_all_urls(self):
        urls = [("https://greatbeing.github.io/geointel/index.html", "2026-12-16"),
                ("https://greatbeing.github.io/geointel/macro.html", "2026-12-15")]
        xml = feeds.sitemap(urls)
        root = ET.fromstring(xml.encode("utf-8"))
        got = [u.find("s:loc", SM).text for u in root.findall("s:url", SM)]
        self.assertEqual(got, [u for u, _m in urls])
        self.assertEqual(root.findall("s:url", SM)[0].find("s:lastmod", SM).text, "2026-12-16")

    def test_plain_url_list_also_works(self):
        root = ET.fromstring(feeds.sitemap(["https://e/a"]).encode("utf-8"))
        self.assertEqual(root.find("s:url/s:loc", SM).text, "https://e/a")


class RobotsTest(unittest.TestCase):
    def test_robots_points_to_sitemap(self):
        r = feeds.robots("https://greatbeing.github.io/geointel/sitemap.xml")
        self.assertIn("User-agent: *", r)
        self.assertIn("Sitemap: https://greatbeing.github.io/geointel/sitemap.xml", r)
        self.assertIn("Allow: /", r)


if __name__ == "__main__":
    unittest.main()