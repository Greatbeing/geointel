"""SEO 基本面（评审 P1-5）：render.page() 的 <title> 后缀、meta description、og、canonical。

只拼单页 HTML 做断言：不建站、不写文件、不联网。
"""
import html
import os
import re
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import render
import site_paths  # noqa: E402

BODY = "<p>正文</p>"


def _head(doc):
    return doc.split("</head>", 1)[0]


def _title(doc):
    """取 <title> 文本（反转义后）；没有返回 None。"""
    m = re.search(r"<title>(.*?)</title>", _head(doc), re.S)
    return html.unescape(m.group(1)) if m else None


def _meta(doc, attr, name):
    """取 head 里 <meta attr="name" content="..."> 的 content（反转义后）；没有返回 None。"""
    m = re.search(r'<meta %s="%s" content="([^"]*)">' % (attr, re.escape(name)), _head(doc))
    return html.unescape(m.group(1)) if m else None


def _desc(doc):
    return _meta(doc, "name", "description")


def _canonicals(doc):
    return re.findall(r'<link rel="canonical" href="([^"]*)">', doc)


class SeoMetaTest(unittest.TestCase):
    def setUp(self):
        # 固定 BASE：canonical 断言不受本机 GEOINTEL_BASE 环境变量影响
        patcher = mock.patch.object(site_paths, "BASE", "/geointel")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_default_call_title_suffix_and_description(self):
        # 老式调用（只传 title/kicker/body/current）照常出页，并自动带上 SEO 基本面
        doc = render.page("概率校准", "复盘 · Brier 分 · 命中率", BODY, "calibration")
        self.assertEqual(_title(doc), "概率校准 · geointel")
        desc = _desc(doc)
        self.assertTrue(desc)
        self.assertIn("概率校准", desc)
        self.assertIn("复盘 · Brier 分 · 命中率", desc)
        self.assertEqual(_meta(doc, "property", "og:title"), "概率校准 · geointel")
        self.assertEqual(_meta(doc, "property", "og:description"), desc)
        self.assertEqual(_meta(doc, "property", "og:type"), "website")
        # 页内大标题仍是裸栏目名，后缀只进 <title>
        self.assertIn(">概率校准</h1>", doc)

    def test_explicit_description_overrides_auto_and_truncates(self):
        doc = render.page("概率校准", "复盘 · Brier 分 · 命中率", BODY, "calibration",
                          description="手写摘要：Brier 分越低越好")
        self.assertEqual(_desc(doc), "手写摘要：Brier 分越低越好")
        self.assertEqual(_meta(doc, "property", "og:description"), "手写摘要：Brier 分越低越好")
        # 超长：截到 160 字以内，且是原文前缀
        long_desc = "校" * 200 + "尾巴"
        desc = _desc(render.page("概率校准", "复盘", BODY, description=long_desc))
        self.assertLessEqual(len(desc), 160)
        self.assertGreaterEqual(len(desc), 150)
        self.assertTrue(long_desc.startswith(desc.rstrip("…")))
        self.assertNotIn("尾巴", desc)

    def test_canonical_with_urlpath_no_double_base(self):
        doc = render.page("预测战绩", "复盘 · Brier · 预测 vs 结果", BODY,
                          "track-record", big=False, urlpath="/track-record.html")
        canon = _canonicals(_head(doc))
        self.assertEqual(canon, ["https://greatbeing.github.io/geointel/track-record.html"])
        self.assertNotIn("geointel/geointel", canon[0])

    def test_no_canonical_without_urlpath(self):
        doc = render.page("概率校准", "复盘 · Brier 分 · 命中率", BODY, "calibration")
        self.assertEqual(_canonicals(doc), [])
        self.assertNotIn('rel="canonical"', doc)
        # 空串同样视为没给：不猜页面路径
        self.assertNotIn('rel="canonical"', render.page("概率校准", "复盘", BODY, urlpath=""))

    def test_title_with_geointel_not_suffixed_twice(self):
        for title in ("概率校准 · geointel", "GeoIntel 周报"):
            got = _title(render.page(title, "每日简报", BODY))
            self.assertEqual(got, title)
            self.assertEqual(got.lower().count("geointel"), 1)

    def test_auto_description_plain_text_never_empty(self):
        # kicker 为空：只用 title
        self.assertEqual(_desc(render.page("概率校准", "", BODY)), "概率校准")
        # 显式 description 只剩空白/标签：回落到自动摘要，仍不为空
        desc = _desc(render.page("概率校准", "复盘", BODY, description="  <br>\n  "))
        self.assertTrue(desc)
        self.assertIn("概率校准", desc)
        # 去标签、压空白
        desc = _desc(render.page("概率校准", "复盘", BODY,
                                 description=" 第一行\n\n第二行 <br>\t第三行 "))
        self.assertEqual(desc, "第一行 第二行 第三行")
        # 自动摘要同样截到 160 字以内
        self.assertLessEqual(len(_desc(render.page("概率校准", "长" * 300, BODY))), 160)

    def test_lang_switch_in_top_nav(self):
        # EN 入口在顶栏（不在页脚）：中文页顶栏出现 EN，英文页顶栏出现「中文」
        doc = render.page("概率校准", "复盘", BODY, "calibration")
        nav = re.search(r"<nav>(.*?)</nav>", doc, re.S).group(1)
        self.assertIn('class="lang-switch"', nav)
        self.assertIn('href="/geointel/en/"', nav)
        self.assertIn(">EN<", nav)
        # 页脚不再重复放 EN（避免双入口）
        self.assertNotIn('href="/geointel/en/"', doc.split("colophon")[1])
        en_doc = render.page("Track record", "Review", BODY, "track-record", lang="en")
        en_nav = re.search(r"<nav>(.*?)</nav>", en_doc, re.S).group(1)
        self.assertIn('href="/geointel/index.html"', en_nav)
        self.assertIn(">中文<", en_nav)
        self.assertIn('<html lang="en">', en_doc)


if __name__ == "__main__":
    unittest.main()
