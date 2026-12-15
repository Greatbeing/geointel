"""URL 规范化：一份实现 + 差分证明历史行为没变。

## 为什么必须有差分测试

`collect.canonical()` 的输出决定条目 id（`sha1(canonical(link))`）。
它一改，历史条目会和新条目算出**不同 id**，同一篇新闻入库两次——
这种错误不会报错，只会让条目数悄悄膨胀、备忘录里同一件事出现两遍。

所以这里把两份**旧实现原样冻结**在测试里，逐 URL 对比新实现：

- `collect.canonical(u)` 必须与旧 collect 实现**逐字符相同**（id 稳定）
- `digest._canon_url(u)` 必须与旧 digest 实现**逐字符相同**（单轮判重口径不变）

两份旧实现是 2026-12-15 从仓库里抄下来的，之后不再改动。将来谁要调整
`urlnorm.canonical` 的默认参数，这条测试会先炸。
"""
import os
import sys
import unittest
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import collect  # noqa: E402
import digest  # noqa: E402
import urlnorm  # noqa: E402

_TRACKING = ("utm_", "fbclid", "gclid", "ref=", "cmpid", "ocid")


def old_collect_canonical(url):
    """2026-12-15 之前的 collect.canonical()，逐字冻结。"""
    if not url:
        return ""
    url = url.strip()
    parts = urllib.parse.urlsplit(url)
    query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query)
             if not any(k.lower().startswith(t) or k.lower() == t for t in _TRACKING)]
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc.lower(),
                                    parts.path.rstrip("/"), urllib.parse.urlencode(query), ""))


def old_digest_canon_url(url):
    """2026-12-15 之前的 digest._canon_url()，逐字冻结。"""
    if not url:
        return ""
    try:
        parts = urllib.parse.urlsplit(url.strip())
    except Exception:  # noqa: BLE001 — 旧实现就是这么吞的
        return url.strip().lower()
    query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query)
             if not any(k.lower().startswith(t) or k.lower() == t for t in _TRACKING)]
    return urllib.parse.urlunsplit((parts.scheme.lower(), parts.netloc.lower(),
                                     parts.path.rstrip("/") or "/",
                                     urllib.parse.urlencode(query), ""))


CORPUS = [
    "",
    None,
    "   ",
    "https://example.com/a",
    "https://example.com/a/",
    "https://example.com/a///",
    "HTTPS://Example.COM/Path/",
    "http://example.com",
    "http://example.com/",
    "https://example.com/a?utm_source=x&utm_medium=y",
    "https://example.com/a?fbclid=abc",
    "https://example.com/a?gclid=abc&id=7",
    "https://example.com/a?cmpid=rss",
    "https://example.com/a?ocid=xyz",
    "https://example.com/a?ref=homepage",
    "https://example.com/a?id=7&utm_campaign=z&fbclid=q",
    "https://example.com/a?b=2&a=1",
    "https://example.com/a?a=1&b=2",
    "https://example.com/a?q=%E4%B8%AD%E6%96%87",
    "https://example.com/a#section",
    "https://example.com/a/?x=1#frag",
    "https://www.worldbank.org/en/news/feature?utm_source=wb&id=42",
    "  https://example.com/padded  ",
    "https://example.com/%E5%87%BA%E5%8F%A3",
    "mailto:a@b.c",
    "ftp://example.com/f/",
    "javascript:void(0)",
    "https://example.com:8443/a/",
    "https://sub.Example.com/A/b/",
    "https://example.com/a?",
    "https://example.com/a?&&",
    "https://example.com/a?utm_source",
]


class DifferentialTest(unittest.TestCase):
    def test_collect_canonical_matches_frozen_implementation(self):
        for url in CORPUS:
            with self.subTest(url=url):
                self.assertEqual(collect.canonical(url), old_collect_canonical(url),
                                 "collect.canonical 行为变了——条目 id 会变，"
                                 "历史条目会重复入库")

    def test_digest_canon_matches_frozen_implementation(self):
        for url in CORPUS:
            with self.subTest(url=url):
                self.assertEqual(digest._canon_url(url), old_digest_canon_url(url),
                                 "digest._canon_url 行为变了，单轮判重口径会变")

    def test_item_id_is_stable(self):
        """条目 id = sha1(canonical(link))：把这两个拼起来再对比一次。"""
        import hashlib
        for url in CORPUS:
            with self.subTest(url=url):
                new = hashlib.sha1(collect.canonical(url).encode("utf-8")).hexdigest()
                old = hashlib.sha1(old_collect_canonical(url).encode("utf-8")).hexdigest()
                self.assertEqual(new, old)


class SemanticsTest(unittest.TestCase):
    """把意图也钉住，避免「行为没变但意图错了」也能过。"""

    def test_tracking_params_are_dropped(self):
        self.assertEqual(urlnorm.canonical("https://e.com/a?utm_source=x&id=1"),
                         "https://e.com/a?id=1")
        self.assertEqual(urlnorm.canonical("https://e.com/a?fbclid=z"),
                         "https://e.com/a")

    def test_trailing_slash_and_host_case_normalized(self):
        self.assertEqual(urlnorm.canonical("https://E.com/A/"), "https://e.com/A")

    def test_scheme_lowercasing_comes_from_urlsplit(self):
        """实测澄清：scheme 大小写不是两份实现的差异点——urlsplit 自己就小写了。

        我最初以为 collect 保留原样、digest 才小写，于是加了个
        `lowercase_scheme` 参数；实测发现它是空操作，已删除。
        """
        import urllib.parse
        self.assertEqual(urllib.parse.urlsplit("HTTPS://e.com/a").scheme, "https")
        self.assertEqual(urlnorm.canonical("HTTPS://e.com/a"), "https://e.com/a")

    def test_empty_path_differs_by_mode(self):
        self.assertEqual(urlnorm.canonical("https://e.com"), "https://e.com")
        self.assertEqual(urlnorm.canonical("https://e.com", root_path=True),
                         "https://e.com/")

    def test_fragment_dropped(self):
        self.assertEqual(urlnorm.canonical("https://e.com/a#x"), "https://e.com/a")

    def test_bad_ipv6_falls_back_to_lowercase(self):
        bad = "http://[::1"
        self.assertEqual(urlnorm.canonical(bad), bad.lower())


class SingleImplementationTest(unittest.TestCase):
    def test_no_duplicate_tracking_lists(self):
        """两份常量必须指向同一个对象，否则又会各自漂移。"""
        self.assertIs(collect.TRACKING, urlnorm.TRACKING)
        self.assertIs(digest._TRACKING_PARAMS, urlnorm.TRACKING)

    def test_no_urllib_parse_in_callers(self):
        """collect/digest 不该再自己拼 URL——逻辑只在 urlnorm 里。"""
        for name in ("collect.py", "digest.py"):
            with open(os.path.join(ROOT, name), encoding="utf-8") as f:
                src = f.read()
            self.assertNotIn("urllib.parse.urlunsplit", src,
                             "%s 里还有一份自己拼 URL 的实现" % name)


if __name__ == "__main__":
    unittest.main()