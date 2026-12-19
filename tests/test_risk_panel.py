"""宏观页「区域汇率与风险信号」：阈值方向、合并成一张表、空数据降级。

2026-12-19 重构后，原来的「区域汇率」表与「宏观风险信号」表合并为一张：
信号并到最后一列，不再把同样六个数字列三遍。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import render  # noqa: E402


def row(label, m1, m3, value="18391", day="2026-12-11", stale=False, w1=0.0):
    """构造 regional_rows() 形状的一行。"""
    return {"series": "USDX", "ccy": "X", "label": label,
            "value": 1.0, "value_text": value, "date": day, "stale": stale,
            "chg": {"7d": w1, "30d": m1, "90d": m3}}


class FxPanelTest(unittest.TestCase):
    def _patch(self, rows):
        import market_collect
        orig = market_collect.regional_rows
        market_collect.regional_rows = lambda *a, **k: rows
        self.addCleanup(setattr, market_collect, "regional_rows", orig)

    def test_depreciation_direction_is_positive(self):
        # regional 的变动是 USD/X：正值 = 美元升值 = 本币贬值（对本国是压力）
        # 印尼盾 3月 +4.48% 应触发「本币压力」，不是别的
        self._patch([row("美元/印尼盾", 1.19, 4.48)])
        out = render._macro_fx_panel()
        self.assertIn("本币压力", out)
        self.assertIn("美元/印尼盾", out)
        self.assertIn("risk-high", out)

    def test_six_percent_is_depreciation_pressure_not_shadowed(self):
        # 原实现把 >=4% 写在 >=6% 前面，导致「贬值压力」永远不可达——这里钉住修复
        self._patch([row("美元/印尼盾", 1.19, 6.5)])
        out = render._macro_fx_panel()
        # 信号列是 <td>贬值压力</td>；脚注里两种标签都会出现，所以只查单元格
        self.assertIn("<td>贬值压力</td>", out)
        self.assertNotIn("<td>本币压力</td>", out)

    def test_no_signal_when_within_threshold(self):
        self._patch([row("美元/韩元", -0.85, -1.60, value="1326")])
        out = render._macro_fx_panel()
        self.assertIn("美元/韩元", out)
        self.assertIn("均未触发阈值信号", out)
        # 阈值内：该行的信号列是「—」
        self.assertRegex(out, r"<td>—</td></tr>")

    def test_volatility_signal(self):
        self._patch([row("美元/泰铢", 2.4, 1.0)])
        self.assertIn("波动", render._macro_fx_panel())

    def test_merged_into_single_table(self):
        # 同一批数字不再列两遍：一张表，信号是最后一列
        self._patch([row("美元/印尼盾", 1.19, 4.48)])
        out = render._macro_fx_panel()
        self.assertEqual(out.count("<table"), 1)
        self.assertIn("信号", out)

    def test_empty_rows_returns_empty(self):
        self._patch([])
        self.assertEqual(render._macro_fx_panel(), "")

    def test_stale_row_is_marked(self):
        self._patch([row("美元/韩元", -0.85, -1.60, stale=True)])
        self.assertIn("（旧）", render._macro_fx_panel())

    def test_signals_helper_thresholds(self):
        self.assertEqual(render._fx_signals({"30d": 2.0, "90d": 0.0})[0], ["波动"])
        self.assertEqual(render._fx_signals({"30d": 0.0, "90d": 3.99})[0], [])
        self.assertEqual(render._fx_signals({"30d": 0.0, "90d": 4.0})[0], ["本币压力"])
        self.assertEqual(render._fx_signals({"30d": 0.0, "90d": 6.0})[0], ["贬值压力"])
        self.assertEqual(render._fx_signals({})[0], [])


class ReportExcerptTest(unittest.TestCase):
    def test_report_excerpt_includes_transmission(self):
        path = os.path.join(ROOT, "out", "macro-weekly")
        if not os.path.isdir(path):
            self.skipTest("无周报")
        files = [f for f in os.listdir(path) if f.endswith(".md")]
        if not files:
            self.skipTest("无周报文件")
        with open(os.path.join(path, sorted(files)[-1]), encoding="utf-8") as f:
            raw = f.read()
        import re
        blocks = re.split(r"(?m)^## ", raw)
        picked = [b.splitlines()[0].strip() for b in blocks[1:]
                  if b.splitlines() and (b.splitlines()[0].startswith("本周核心判断")
                                         or b.splitlines()[0].startswith("传导机制与宏观含义"))]
        self.assertTrue(any("本周核心判断" in p for p in picked))


if __name__ == "__main__":
    unittest.main()