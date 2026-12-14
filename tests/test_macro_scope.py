"""宏观页取舍回归：只留报告+汇率+数据+口径，删掉主题错位的判断卡与链接墙。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import site_fixture  # noqa: E402

import render  # noqa: E402

DOCS = site_fixture.site_dir()


class MacroPageScopeTest(unittest.TestCase):
    def test_page_has_only_research_sections(self):
        # 直接查构建源码：宏观页只允许报告 / 区域汇率 / 硬数据 / 口径 四节，
        # 不得再挂「当前判断与结局」「情报材料」，避免退化成台账页或链接墙。
        with open(os.path.join(ROOT, "render.py"), encoding="utf-8") as f:
            src = f.read()
        start = src.find("def build_amro(")
        end = src.find("\ndef ", start + 10)
        body = src[start:end]
        for keep in ("10+3 宏观研究报告", "区域汇率", "硬数据与年度指标", "口径"):
            self.assertIn(keep, body, "缺少应有小节：" + keep)
        for gone in ("当前判断与结局", "情报材料（"):
            self.assertNotIn(gone, body, "不应再出现的旧小节：" + gone)

    def test_report_excerpt_keeps_judgement_only(self):
        # 报告摘录只留核心判断；事实段与年度指标表重复，不应再上页面
        path = os.path.join(DOCS, "macro.html")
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