"""周度宏观报告 v2：M# 市场证据层 + 论点记分卡 + 情景概率表 + 渲染适配。"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import macro_market  # noqa: E402
import macro_weekly_report as mwr  # noqa: E402
import render  # noqa: E402
from render.macro import _judge_parts, _macro_weekly_panel, _md_list_items, _scenario_table, _thesis_parts  # noqa: E402


def _hist(pairs):
    """pairs: [(date_str, value)] 最新在前。"""
    return list(reversed(pairs))


class FakeStore:
    def __init__(self, hist):
        self.hist = hist
        self.calls = []

    def market_history(self, series, limit=420):
        self.calls.append(series)
        return self.hist.get(series, [])


class MarketEvidenceTest(unittest.TestCase):
    def setUp(self):
        self._orig = macro_market.store.market_history

    def tearDown(self):
        macro_market.store.market_history = self._orig

    def _use(self, hist):
        fake = FakeStore(hist)
        macro_market.store.market_history = fake.market_history
        return fake

    def test_rates_quote_bp_and_fx_quote_percent(self):
        self._use({
            "DGS10": [("2026-12-16", 4.90), ("2026-12-09", 4.92), ("2026-11-16", 5.12)],
            "USDIDR": [("2026-12-18", 18420), ("2026-12-11", 18391), ("2026-11-18", 18254)],
        })
        rows = {r["series"]: r for r in macro_market.build_market_evidence()}
        dgs = rows["DGS10"]
        self.assertEqual(dgs["chg_1w"], "-2bp")
        self.assertEqual(dgs["chg_1m"], "-22bp")
        idr = rows["USDIDR"]
        self.assertEqual(idr["chg_1w"], "+0.16%")
        self.assertEqual(idr["chg_1m"], "+0.91%")

    def test_ids_are_stable_and_grouped(self):
        self._use({"VIX": [("2026-12-16", 23.77), ("2026-12-09", 20.73)]})
        rows = macro_market.build_market_evidence()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], "M1")
        self.assertEqual(rows[0]["kind"], "market")
        self.assertEqual(rows[0]["group"], "风险与商品")
        self.assertIn("VIX", rows[0]["text"])

    def test_monthly_series_report_yoy(self):
        self._use({"CPILFESL": [("2026-11-01", 340.732), ("2026-10-01", 339.9),
                                ("2025-11-01", 331.0)]})
        rows = macro_market.build_market_evidence()
        r = rows[0]
        self.assertEqual(r["freq"], "M")
        self.assertIn("同比", r["text"])
        self.assertAlmostEqual(r["yoy"], (340.732 / 331.0 - 1) * 100, places=1)

    def test_empty_store_returns_empty(self):
        self._use({})
        self.assertEqual(macro_market.build_market_evidence(), [])
        self.assertEqual(macro_market.snapshot_markdown([]), "")

    def test_snapshot_markdown_contains_note(self):
        self._use({"DGS10": [("2026-12-16", 4.90), ("2026-12-09", 4.92)]})
        md = macro_market.snapshot_markdown()
        self.assertIn("## 本周市场快照", md)
        self.assertIn("| 指标 | 最新 | 1 周变动 | 1 月变动 | 观测日 |", md)
        self.assertIn("bp", md)


class MarketPacketTest(unittest.TestCase):
    def test_evidence_text_and_index_know_market(self):
        packet = [{"id": "M1", "kind": "market", "text": "美债 10 年收益率 = 4.90% | 1周 -2bp",
                   "label": "美债 10 年收益率", "value_text": "4.90%", "date": "2026-12-16",
                   "url": "https://fred.stlouisfed.org/series/DGS10"}]
        self.assertIn("[M1] 美债 10 年收益率", mwr._evidence_text(packet))
        idx = mwr._evidence_index(packet)
        self.assertIn("[M1](https://fred.stlouisfed.org/series/DGS10)", idx)
        self.assertIn("1周 -2bp", idx)

    def test_validate_citations_accepts_m_ids(self):
        packet = [{"id": "M1", "kind": "market"}, {"id": "E1", "kind": "news"}]
        used = mwr.validate_citations("## 判断\n\n事实 [M1][E1]", packet)
        self.assertEqual(used, {"M1", "E1"})
        with self.assertRaisesRegex(ValueError, "不存在"):
            mwr.validate_citations("事实 [M9]", packet)

    def test_insert_market_snapshot_before_transmission(self):
        packet = [{"id": "M1", "kind": "market", "label": "美债 10 年收益率",
                   "series": "DGS10", "value_text": "4.90%", "date": "2026-12-16",
                   "chg_1w": "-2bp", "chg_1m": "-22bp", "freq": "D",
                   "text": "美债 10 年收益率（DGS10）= 4.90% | 观测日 2026-12-16 | 1周 -2bp",
                   "group": "美债与政策利率"}]
        body = "## 本周核心判断\n\n事实 [M1]。\n\n## 传导机制与宏观含义\n\n链 [M1]。"
        out = mwr._insert_market_snapshot(body, packet)
        self.assertIn("## 本周市场快照", out)
        self.assertLess(out.index("本周市场快照"), out.index("## 传导机制"))
        # 幂等
        self.assertEqual(mwr._insert_market_snapshot(out, packet), out)


class RenderV2Test(unittest.TestCase):
    def test_judge_parts_splits_fact_and_inference(self):
        parts = _judge_parts("**事实**：日本加息 [E8]。**推断**：利差收窄 [M3]。")
        self.assertEqual([p[0] for p in parts], ["事实", "推断"])
        self.assertIn("日本加息", parts[0][1])
        self.assertIn("利差收窄", parts[1][1])

    def test_md_list_items_accepts_dash_and_number(self):
        items = _md_list_items("- 第一条\n- 第二条\n1. 第三条\n 续行\n")
        self.assertEqual(items, ["第一条", "第二条", "第三条 续行"])

    def test_thesis_parts_returns_thesis_and_table(self):
        blk = ("本期论点\n\n日本加息与美债走弱并存 [M1]。\n\n"
               "| 编号 | 判断 | 置信度 | 期限 | 证伪阈值 | 证据 |\n"
               "|---|---|---|---|---|---|\n"
               "| J1 | 日元回升 | 中 | 1 个月 | 美元/日元 162 | [M13] |\n")
        thesis, html = _thesis_parts(blk)
        self.assertIn("日本加息", thesis)
        self.assertIn("<table>", html)
        self.assertIn("J1", html)

    def test_scenario_table_html(self):
        blk = ("\n| 情景 | 概率 | 触发条件 | 区域影响 | 证据 |\n|---|---|---|---|---|\n"
               "| 基准 | 55% | x | y | [M1] |\n| 下行 | 25% | z | w | [M2] |\n")
        html = _scenario_table(blk)
        self.assertIn("pct-bar", html)
        self.assertIn("55", html)


class MacroPanelV2Test(unittest.TestCase):
    REPORT = """# 10+3 周度宏观研究报告｜截至 2026-12-21

> 监测区间：2026-12-15 至 2026-12-21 · 生成时间：2026-12-21 12:00 UTC · 范围：10+3

## 本期论点

日本加息与美债长端走弱并存 [M1]。

| 编号 | 判断 | 置信度 | 期限 | 证伪阈值 | 证据 |
|---|---|---|---|---|---|
| J1 | 日元回升 | 中 | 1 个月 | 美元/日元 162 | [M13] |

## 本周核心判断
1. **事实**：日本加息 [E8]。**推断**：利差收窄 [M3]。
2. **事实**：美元指数 125.2 [M11]。**推断**：区域汇率承压 [M15]。

## 传导机制与宏观含义
1. **冲击：日本加息 → 变量：美日利差 → 经济体/区域影响：越南、印尼 → 可观察后果：汇率与外债成本**。理论框架：利差—资本流动 [M1][M3]。

## 风险情景与证伪条件

| 情景 | 概率 | 触发条件 | 区域影响 | 证据 |
|---|---|---|---|---|
| 基准 | 55% | 日本渐进加息 | 区域汇率小幅承压 | [M1] |
| 下行 | 25% | VIX 升破 30 | 风险偏好骤降 | [M21] |

1. 若美元/日元升破 162，则 J1 被证伪 [M13]。

## 数据口径与限制
- 年度数据为年度频率 [D6]。

## 证据索引
- [E8](https://example.org) · 日本央行 · test · 2026-12-18
- [M1](https://fred.stlouisfed.org/series/DFF) · 美联邦基金利率
"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = (render.OUT, render.SITE)
        render.OUT = os.path.join(self.tmp.name, "out")
        render.SITE = os.path.join(self.tmp.name, "docs")
        os.makedirs(os.path.join(render.OUT, "macro-weekly"))
        with open(os.path.join(render.OUT, "macro-weekly", "2026-12-21.md"),
                  "w", encoding="utf-8") as f:
            f.write(self.REPORT)

    def tearDown(self):
        render.OUT, render.SITE = self._old
        self.tmp.cleanup()

    def test_thesis_scorecard_and_scenario_render(self):
        out = _macro_weekly_panel()
        self.assertIn("mh-thesis-line", out)
        self.assertIn("本期论点", out)
        self.assertIn("mh-score-wrap", out)
        self.assertIn("J1", out)
        self.assertIn("mh-scenario-wrap", out)
        self.assertIn("mh-judge", out)
        # 双徽标：一条判断拆成 事实 + 推断 两个 badge
        self.assertGreaterEqual(out.count("mh-infer"), 2)

    def test_full_report_page_contains_market_snapshot_table(self):
        raw = self.REPORT.replace("## 数据口径与限制",
                                  "## 本周市场快照\n\n| 指标 | 最新 | 1 周变动 |\n|---|---:|---:|\n| 美债 10 年收益率 | 4.90% | -2bp |\n\n## 数据口径与限制")
        with open(os.path.join(render.OUT, "macro-weekly", "2026-12-21.md"),
                  "w", encoding="utf-8") as f:
            f.write(raw)
        _macro_weekly_panel()
        page = os.path.join(render.SITE, "macro-weekly", "2026-12-21.html")
        with open(page, encoding="utf-8") as f:
            html = f.read()
        self.assertIn("本周市场快照", html)
        self.assertIn("<table>", html)
        self.assertIn("4.90%", html)


class MdListGapTest(unittest.TestCase):
    def test_numbered_items_separated_by_blank_line_stay_one_ol(self):
        # 模型常写「1. …\n\n2. …」；旧 md2html 每个空行都 close_list()，
        # 每条各起一个 <ol>、CSS counter 全变 01。这里钉住修复。
        html = render.md2html("1. 第一条\n\n2. 第二条\n\n3. 第三条\n\n普通段落。")
        self.assertEqual(html.count("<ol>"), 1)
        self.assertEqual(html.count("<li>"), 3)
        self.assertIn("<p>普通段落。</p>", html)

    def test_list_still_closes_before_non_list(self):
        html = render.md2html("- 甲\n\n正文\n\n- 乙")
        self.assertEqual(html.count("<ul>"), 2)


if __name__ == "__main__":
    unittest.main()
