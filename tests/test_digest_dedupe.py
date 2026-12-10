"""digest.dedupe 三层判重测试：精确标题 / 规范化 URL / 近似标题。纯函数，不联网。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import digest  # noqa: E402


def item(title, link=""):
    return {"title": title, "link": link}


class DedupeTest(unittest.TestCase):
    def test_exact_title_dup_dropped(self):
        out = digest.dedupe([
            item("Fed Holds Rates Steady Ahead of Decision"),
            item("fed holds rates steady ahead of decision!!"),
            item("ECB Leaves Rates Unchanged"),
        ])
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["title"], "Fed Holds Rates Steady Ahead of Decision")

    def test_same_url_different_title_dropped(self):
        out = digest.dedupe([
            item("First headline about the yuan fixing", "https://example.org/news?id=1&utm_source=rss"),
            item("Completely different wording here", "https://example.org/news?id=1"),
            item("Another story entirely different", "https://example.org/other?id=2"),
        ])
        self.assertEqual([i["title"] for i in out],
                         ["First headline about the yuan fixing",
                          "Another story entirely different"])

    def test_near_dup_title_dropped(self):
        out = digest.dedupe([
            item("PBoC nudges USD CNY fix higher reinforcing renminbi stability"),
            item("PBoC nudges USD CNY fix higher reinforcing renminbi stability today"),
        ])
        self.assertEqual(len(out), 1)

    def test_distinct_titles_kept(self):
        out = digest.dedupe([
            item("Indonesia raises fuel prices amid budget pressure"),
            item("Vietnam exports rebound as factory output rises"),
        ])
        self.assertEqual(len(out), 2)

    def test_short_titles_not_merged_by_jaccard(self):
        # 词数 < 4 不走近似判重：两个短标题即使高度相似也保留（精确重复除外）
        out = digest.dedupe([
            item("Fed holds rates"),
            item("Fed holds rates steady"),
        ])
        self.assertEqual(len(out), 2)


if __name__ == "__main__":
    unittest.main()
