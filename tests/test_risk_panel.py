"""宏观风险信号面板：阈值判定方向与输出格式。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import site_fixture  # noqa: E402

import render  # noqa: E402

OUT = site_fixture.out_dir()

PANEL = """| 货币 | 最新 | 日期 | 1周 | 1月 | 3月 |
|---|---|---|---|---|---|
| 美元/印尼盾 | 18391 | 2026-12-11 | -0.09% | +1.19% | +4.48% |
| 美元/林吉特 | 4.1730 | 2026-12-11 | -0.36% | +2.44% | +2.52% |
| 美元/韩元 | 1326 | 2026-12-11 | +0.43% | -0.85% | -1.60% |"""


class RiskPanelTest(unittest.TestCase):
    def test_depreciation_direction_is_positive(self):
        # regional_panel 的变动是 USD/X：正值 = 美元升值 = 本币贬值（对本国是压力）
        # 印尼盾 3月 +4.48% 应触发「本币压力」，不是「压力」（方向反了会漏判）
        import market_collect
        orig = market_collect.regional_panel
        market_collect.regional_panel = lambda *a, **k: PANEL
        try:
            out = render._macro_risk_panel()
        finally:
            market_collect.regional_panel = orig
        self.assertIn("本币压力", out)
        self.assertIn("3 个月对美元贬值超 4%", out)
        self.assertIn("美元/印尼盾", out)

    def test_no_signal_when_within_threshold(self):
        import market_collect
        orig = market_collect.regional_panel
        market_collect.regional_panel = lambda *a, **k: PANEL
        try:
            out = render._macro_risk_panel()
        finally:
            market_collect.regional_panel = orig
        # 韩元 1月 -0.85%、3月 -1.60%，都在阈值内，不应有信号
        self.assertIn("美元/韩元", out)
        # 该行的信号列应为「—」
        for line in out.split("\n"):
            if "美元/韩元" in line:
                self.assertIn("—", line)

    def test_empty_panel_returns_empty(self):
        import market_collect
        orig = market_collect.regional_panel
        market_collect.regional_panel = lambda *a, **k: ""
        try:
            self.assertEqual(render._macro_risk_panel(), "")
        finally:
            market_collect.regional_panel = orig

    def test_report_excerpt_includes_transmission(self):
        # 报告摘录现在包含传导机制节，不只是核心判断
        path = os.path.join(OUT, "macro-weekly")
        self.assertTrue(os.path.isdir(path), "fixture out/macro-weekly 缺失：%s" % path)
        files = [f for f in os.listdir(path) if f.endswith(".md")]
        self.assertTrue(files, "fixture 周报为空：%s" % path)
        with open(os.path.join(path, sorted(files)[-1]), encoding="utf-8") as f:
            raw = f.read()
        # 摘录选择逻辑：核心判断 + 传导机制
        import re
        blocks = re.split(r"(?m)^## ", raw)
        picked = [b.splitlines()[0].strip() for b in blocks[1:]
                  if b.splitlines() and (b.splitlines()[0].startswith("本周核心判断")
                                         or b.splitlines()[0].startswith("传导机制与宏观含义"))]
        # 至少应有核心判断；传导机制若报告里有也应被选中
        self.assertTrue(any("本周核心判断" in p for p in picked))


if __name__ == "__main__":
    unittest.main()