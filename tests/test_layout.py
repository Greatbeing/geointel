"""版面与导航回归：容器宽度、导航标签、宏观页不出现空节。"""
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import render  # noqa: E402


class LayoutTest(unittest.TestCase):
    def test_container_is_wide_enough(self):
        # 1280 屏下正文容器不该只有 760px（两侧各留 260px 空白）
        doc = render.page("测试", "副标题", "<p>正文</p>")
        m = re.search(r"\.wrap\{max-width:(\d+)px\}", doc)
        self.assertIsNotNone(m)
        self.assertGreaterEqual(int(m.group(1)), 1000)

    def test_prose_and_tables_share_container_width(self):
        # 正文/口径不限宽，与表格同占容器宽度，避免模块宽窄不一
        doc = render.page("测试", "副标题", "<p>正文</p>")
        self.assertNotRegex(doc, r"\.body p\{[^}]*max-width:\d+ch",
                            "正文不应再限宽，应与表格同宽")

    def test_nav_renders_from_single_definition(self):
        doc = render.page("测试", "副标题", "<p>正文</p>", "macro")
        nav = re.search(r"<nav>(.*?)</nav>", doc, re.S).group(1)
        labels = re.findall(r">([^<]+)</a>", nav)
        expected = [label for label, _path, _key in render.NAV_ITEMS] + ["EN"]
        self.assertEqual(labels, expected)

    def test_nav_list_defined_once_in_source(self):
        # 导航列表曾经在 render.py 里写了两遍（page() 一份、生成检索页一份），
        # 加一项要改两处、漏一处就让检索页导航与全站不一致。
        import io
        # 导航已搬到 site_shell.py（页面身份的唯一处）
        with io.open(os.path.join(ROOT, "site_shell.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertEqual(src.count('("区域宏观研究", "/macro.html"'), 1)
        self.assertEqual(src.count('"/decisions.html", "decisions")'), 1)

    def test_nav_label_is_regional_macro(self):
        doc = render.page("测试", "副标题", "<p>正文</p>", "macro")
        nav = re.search(r"<nav>(.*?)</nav>", doc, re.S).group(1)
        self.assertIn("区域宏观研究", nav)
        self.assertNotIn(">宏观研究</a>", nav)  # 旧标签不得残留


if __name__ == "__main__":
    unittest.main()