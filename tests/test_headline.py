"""首屏短标题：解析 headline/deck、补空行、周报改名、香港口径。"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import md  # noqa: E402
import render  # noqa: E402
from render.macro import _amro_lede_block, _macro_weekly_rows, _space_after_headline  # noqa: E402

WEEKLY = """# 10+3宏观研究周报｜截至 2026-12-20

> 监测区间：2026-12-14 至 2026-12-20 · 生成时间：2026-12-22 · 范围：10+3

## 本期论点
**日元加息反成贬值催化，亚洲货币承压**
日本央行 12 月 18 日加息至 31 年高位，但美元/日元仍升至 161.7 [M13]。

| 编号 | 判断 | 概率 | 期限 | 证伪阈值 | 结算命题 | 证据 |
|---|---|---|---|---|---|---|
| J1 | 美元/日元一个月内不回落至 158 以下 | 70% | 1个月 | 跌破 158 | USDJPY >= 158 @2027-01-20 | [M13] |
"""


class HeadlineParseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = (render.OUT, render.SITE)
        render.OUT = os.path.join(self.tmp.name, "out")
        render.SITE = os.path.join(self.tmp.name, "docs")
        os.makedirs(os.path.join(render.OUT, "macro-weekly"))
        with open(os.path.join(render.OUT, "macro-weekly", "2026-12-20.md"),
                  "w", encoding="utf-8") as f:
            f.write(WEEKLY)

    def tearDown(self):
        render.OUT, render.SITE = self._old
        self.tmp.cleanup()

    def test_bold_headline_becomes_thesis_and_deck_rest(self):
        rows = _macro_weekly_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["thesis"], "日元加息反成贬值催化，亚洲货币承压")
        self.assertIn("美元/日元", rows[0]["deck"])
        self.assertNotIn("[M13]", rows[0]["deck"])

    def test_lede_uses_short_headline(self):
        lede = _amro_lede_block()
        self.assertIn("日元加息反成贬值催化，亚洲货币承压", lede)
        self.assertIn('class="am-deck"', lede)

    def test_space_after_headline_makes_separate_paragraph(self):
        out = md.md2html(_space_after_headline(WEEKLY))
        self.assertIn("<p><strong>日元加息反成贬值催化", out)
        self.assertNotIn("<li><strong>", out, "短标题不应变成列表项")


class NamingTest(unittest.TestCase):
    def test_weekly_report_renamed(self):
        with open(os.path.join(ROOT, "macro_weekly_report.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn("10+3宏观研究周报", src)
        self.assertNotIn("10+3 周度宏观研究报告", src)

    def test_render_uses_new_name(self):
        with open(os.path.join(ROOT, "render", "macro.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("10+3 周度宏观研究报告", src)
        self.assertIn("10+3宏观研究周报", src)

    def test_hk_scope_explained(self):
        with open(os.path.join(ROOT, "render", "macro.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn("为什么单列中国香港", src)
        self.assertIn("不是 10+3 的成员", src)
        self.assertIn("联系汇率", src)


if __name__ == "__main__":
    unittest.main()
