"""宏观页与首页去重重构（2026-12-19）。

用户反馈：宏观页「内容冗余，重点不突出」，且首页与宏观页都有 10+3 区域汇率、
高度同质化。这里钉住新的信息架构：
- 区域汇率只在宏观页出现一次（原来宏观页 3 次、首页 1 次）；
- 首页不再带 10+3 区域汇率表，只留一句指向宏观页的链接；
- 宏观页首屏是「本周核心判断」徽标卡 + 关键读数，而不是长段落；
- 传导机制拆成 冲击 → 变量 → 影响 → 可观察后果 四段链。
"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import market_collect  # noqa: E402
import render  # noqa: E402
from render.macro import _macro_kpi_strip, _macro_weekly_panel, _md_ol_items, _split_chain  # noqa: E402

REPORT = """# 10+3 周度宏观研究报告｜截至 2026-12-13

> 监测区间：2026-12-07 至 2026-12-13 · 生成时间：2026-12-13 04:18 UTC · 范围：10+3

## 本周核心判断
1. **事实**：美国对电池进口发起调查 [E4][E5]。
2. **推断**：日本央行正常化进程延续 [E13][D21]。

## 传导机制与宏观含义
1. **冲击：美国贸易政策收紧 → 变量：区域电池出口订单 → 经济体/区域影响：越南、韩国 → 可观察后果：出口增速放缓**。理论框架：开放经济宏观；关键假设：措施落地 [E4][D66]。

## 本周事实与区域分化
这段不应出现在摘要里。

## 证据索引
[E4](https://example.org)
"""


class StripRegionalTest(unittest.TestCase):
    def test_legacy_digest_block_is_removed(self):
        md = ("## 核心利率 / 汇率（截至 2026-12-18）\n- 美联邦基金利率 4.14%\n\n"
              "## 10+3 区域汇率\n| 货币 | 最新 |\n|---|---|\n| 美元/印尼盾 | 18420 |\n\n"
              "## 今日要点\n- 要点一\n")
        out = render.strip_regional_panel(md)
        self.assertIn("核心利率", out)
        self.assertIn("今日要点", out)
        self.assertNotIn("10+3 区域汇率", out)
        self.assertNotIn("美元/印尼盾", out)

    def test_noop_when_absent(self):
        md = "## 今日要点\n- x\n"
        self.assertEqual(render.strip_regional_panel(md), md)

    def test_empty_and_none(self):
        self.assertEqual(render.strip_regional_panel(""), "")
        self.assertEqual(render.strip_regional_panel(None), "")


class DashboardStripTest(unittest.TestCase):
    def test_strip_no_longer_contains_regional_fx(self):
        # dashboard_strip 是简报顶部条，原来在末尾追加「## 10+3 区域汇率」
        src = market_collect.dashboard_strip()
        self.assertNotIn("10+3 区域汇率", src)
        self.assertNotIn("美元/印尼盾", src)


class WeeklyBriefTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = (render.OUT, render.SITE)
        render.OUT = os.path.join(self.tmp.name, "out")
        render.SITE = os.path.join(self.tmp.name, "docs")
        os.makedirs(os.path.join(render.OUT, "macro-weekly"))
        with open(os.path.join(render.OUT, "macro-weekly", "2026-12-13.md"),
                  "w", encoding="utf-8") as f:
            f.write(REPORT)

    def tearDown(self):
        render.OUT, render.SITE = self._old
        self.tmp.cleanup()

    def test_hero_cards_with_badges(self):
        out = _macro_weekly_panel()
        self.assertIn("mh-hero", out)
        self.assertIn("本周核心判断", out)
        self.assertIn('class="mh-b">事实<', out)
        self.assertIn("mh-infer", out)          # 推断用强调色徽标
        self.assertIn("2026-12-07 → 2026-12-13", out)
        self.assertIn("美国对电池进口发起调查", out)

    def test_transmission_chain_is_split_into_steps(self):
        out = _macro_weekly_panel()
        self.assertIn("mh-chain", out)
        self.assertEqual(out.count('class="mh-step"'), 4)
        for label in ("冲击", "变量", "经济体/区域影响", "可观察后果"):
            self.assertIn(">%s<" % label, out)
        self.assertIn("理论框架", out)

    def test_citations_are_marked(self):
        out = _macro_weekly_panel()
        self.assertIn('mh-cite', out)
        self.assertIn("[E4]", out)

    def test_excerpt_excludes_fact_section(self):
        out = _macro_weekly_panel()
        self.assertNotIn("本周事实与区域分化", out)
        self.assertNotIn("这段不应出现在摘要里", out)

    def test_falls_back_when_report_unstructured(self):
        with open(os.path.join(render.OUT, "macro-weekly", "2026-12-13.md"),
                  "w", encoding="utf-8") as f:
            f.write("# 报告\n\n## 本周核心判断\n\n只有一句话没有列表 [E1]。\n")
        out = _macro_weekly_panel()
        self.assertIn("macro-report-brief", out)   # 退回旧渲染，不空白
        self.assertIn("只有一句话", out)

    def test_links_present(self):
        out = _macro_weekly_panel()
        self.assertIn("阅读 2026-12-13 全文", out)
        self.assertIn("macro-weekly/index.html", out)


class ChainParserTest(unittest.TestCase):
    def test_split_chain(self):
        steps, tail = _split_chain(
            "**冲击：A → 变量：B → 经济体/区域影响：C → 可观察后果：D**。理论框架：X [E1]")
        self.assertEqual([s[0] for s in steps], ["冲击", "变量", "经济体/区域影响", "可观察后果"])
        self.assertEqual(steps[0][1], "A")
        self.assertIn("理论框架：X", tail)

    def test_md_ol_items_handles_wrapping(self):
        items = _md_ol_items("1. 第一行\n   续行\n2. 第二条\n\n不是列表")
        self.assertEqual(items, ["第一行 续行", "第二条"])


class KpiStripTest(unittest.TestCase):
    def test_kpis_render(self):
        orig = market_collect.regional_rows
        market_collect.regional_rows = lambda *a, **k: [
            {"label": "美元/印尼盾", "chg": {"7d": 0.1, "30d": 0.9, "90d": 3.35}},
            {"label": "美元/韩元", "chg": {"7d": 1.5, "30d": 0.9, "90d": -3.10}},
        ]
        try:
            out = _macro_kpi_strip()
        finally:
            market_collect.regional_rows = orig
        self.assertIn("mh-kpis", out)
        self.assertIn("+3.35%", out)          # 最大变动取绝对值
        self.assertIn("美元/印尼盾", out)
        self.assertIn("0<small> / 2</small>", out)   # 触发信号数

    def test_kpi_empty_when_no_data(self):
        orig = market_collect.regional_rows
        market_collect.regional_rows = lambda *a, **k: []
        old_out = render.OUT
        render.OUT = os.path.join(tempfile.mkdtemp(), "out")
        try:
            out = _macro_kpi_strip()
        finally:
            market_collect.regional_rows = orig
            render.OUT = old_out
        self.assertEqual(out, "")


if __name__ == "__main__":
    unittest.main()