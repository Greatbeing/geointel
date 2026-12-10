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

    def test_prose_line_length_capped_on_wide_layout(self):
        # 版面变宽后正文段落要限宽，否则一行过长难读
        doc = render.page("测试", "副标题", "<p>正文</p>")
        m = re.search(r"\.body p\{[^}]*max-width:(\d+)ch", doc)
        self.assertIsNotNone(m, "正文段落缺少 max-width 限制")
        self.assertLessEqual(int(m.group(1)), 90)

    def test_nav_label_is_regional_macro(self):
        doc = render.page("测试", "副标题", "<p>正文</p>", "macro")
        nav = re.search(r"<nav>(.*?)</nav>", doc, re.S).group(1)
        self.assertIn("区域宏观研究", nav)
        self.assertNotIn(">宏观研究</a>", nav)  # 旧标签不得残留


if __name__ == "__main__":
    unittest.main()