"""宏观页取舍回归：只留报告+汇率+数据+口径，删掉主题错位的判断卡与链接墙。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from render.macro import _macro_fx_panel  # noqa: E402


class MacroPageScopeTest(unittest.TestCase):
    def test_page_has_only_research_sections(self):
        # 直接查构建源码：宏观页只允许报告 / 区域汇率 / 硬数据 / 口径 四节，
        # 不得再挂「当前判断与结局」「情报材料」，避免退化成台账页或链接墙。
        with open(os.path.join(ROOT, "render", "macro.py"), encoding="utf-8") as f:
            src = f.read()
        start = src.find("def build_amro(")
        end = src.find("\ndef ", start + 10)
        body = src[start:] if end < 0 else src[start:end]
        for keep in ("区域汇率与风险信号", "年度指标", "口径"):
            self.assertIn(keep, body, "缺少应有小节：" + keep)
        for gone in ("当前判断与结局", "情报材料（"):
            self.assertNotIn(gone, body, "不应再出现的旧小节：" + gone)
        # 2026-12-19 去重重构：宏观页不再重复首页的「核心利率 / 汇率」，
        # 也不再另起一张与区域汇率同数据的「宏观风险信号」表。
        for gone in ("_macro_market_panel", "_macro_risk_panel"):
            self.assertNotIn(gone, body, "宏观页不应再调用：" + gone)

    def test_report_excerpt_keeps_judgement_only(self):
        # 报告摘录只留核心判断；事实段与年度指标表重复，不应再上页面
        path = os.path.join(ROOT, "docs", "macro.html")
        if not os.path.exists(path):
            self.skipTest("docs/macro.html 未生成")
        with open(path, encoding="utf-8") as f:
            html = f.read()
        # 本地 out/macro-weekly 缺失时页面不会有摘录，此时无从校验摘录范围
        if "本周核心判断" not in html:
            self.skipTest("本地 docs/macro.html 无周报摘录（out/macro-weekly 缺失）")
        self.assertNotIn("本周事实与区域分化", html)

    def test_fx_panel_degrades_without_data(self):
        out = _macro_fx_panel()
        self.assertIsInstance(out, str)
        # 有数据时返回表格；无数据时返回空串，让调用方整节隐藏（不留空标题）
        self.assertTrue(out == "" or "<table" in out)


if __name__ == "__main__":
    unittest.main()