"""宏观页取舍回归：只留报告+汇率+数据+口径，删掉主题错位的判断卡与链接墙。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import render  # noqa: E402


class MacroPageScopeTest(unittest.TestCase):
    def test_page_has_only_research_sections(self):
        # 用真实渲染产物断言：页面不得再出现「当前判断与结局」「情报材料」两节
        path = os.path.join(ROOT, "docs", "macro.html")
        if not os.path.exists(path):
            self.skipTest("docs/macro.html 未生成")
        with open(path, encoding="utf-8") as f:
            html = f.read()
        heads = __import__("re").findall(r'<div class="section-head">(.*?)</div>', html)
        self.assertIn("10+3 宏观研究报告", heads)
        self.assertIn("区域汇率", heads)
        self.assertIn("硬数据与年度指标", heads)
        self.assertIn("口径", heads)
        self.assertNotIn("当前判断与结局", heads)
        self.assertNotIn("情报材料", heads)

    def test_report_excerpt_keeps_judgement_only(self):
        # 报告摘录只留核心判断；事实段与年度指标表重复，不应再上页面
        path = os.path.join(ROOT, "docs", "macro.html")
        if not os.path.exists(path):
            self.skipTest("docs/macro.html 未生成")
        with open(path, encoding="utf-8") as f:
            html = f.read()
        self.assertIn("本周核心判断", html)
        self.assertNotIn("本周事实与区域分化", html)

    def test_fx_panel_degrades_without_data(self):
        out = render._macro_fx_panel()
        self.assertIsInstance(out, str)
        # 有数据时返回表格；无数据时返回空串，让调用方整节隐藏（不留空标题）
        self.assertTrue(out == "" or "<table" in out)


if __name__ == "__main__":
    unittest.main()