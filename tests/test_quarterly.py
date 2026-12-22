"""季度深度报告：季度边界、证据层、质检、渲染与页面。"""
import os
import sys
import tempfile
import unittest
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import quarterly_report as qr  # noqa: E402
import render  # noqa: E402

SNAPSHOT = {
    "countries": {
        "VN": {"name": "越南", "indicators": {
            "gdp_growth": {"code": "NY.GDP.MKTP.KD.ZG", "observations": [
                {"year": 2023, "value": 5.0}, {"year": 2024, "value": 7.1},
                {"year": 2025, "value": 8.0}]},
            "inflation": {"code": "FP.CPI.TOTL.ZG", "observations": [
                {"year": 2024, "value": 3.6}, {"year": 2025, "value": 3.3}]},
        }},
        "MM": {"name": "缅甸", "indicators": {}},
    },
    "indicators": {
        "gdp_growth": {"label": "实际 GDP 增速", "unit": "%", "digits": 1,
                       "code": "NY.GDP.MKTP.KD.ZG"},
        "inflation": {"label": "CPI 通胀", "unit": "%", "digits": 1,
                      "code": "FP.CPI.TOTL.ZG"},
    },
}

GOOD = """## 执行摘要

区域周期处于外需走弱与金融条件收紧的叠加段 [D1][M1]。增长动能分化明显 [D1]。

## 区域周期定位

### 增长

越南 2025 年实际 GDP 增速 8.0% [D1]，较 2024 年的 7.1% 上升 [D1]。

## 经济体分化

越南：增长与通胀 [D1][D2]。缅甸：无可用观测。

## 专题分析

美元周期与区域货币错配的机制 [M1][D1]。

## 风险矩阵

| 风险 | 概率 | 触发条件 | 区域影响 | 观察指标 | 证据 |
|---|---|---|---|---|---|
| 外需下行 | 30% | 出口转负 | 增长放缓 | 出口增速 | [D1] |

## 季度判断

| 编号 | 判断 | 概率 | 期限 | 证伪阈值 | 结算命题 | 证据 |
|---|---|---|---|---|---|---|
| Q1 | 越南增速维持在 7% 以上 | 60% | 2个季度 | 跌破 7% | USDJPY <= 165 @2027-06-30 | [D1] |

## 政策建议

区域层面应保留缓冲 [D1]。

## 方法论与数据说明

年度指标为年度频率，观测年不同 [D1][D2]。判断到期按行情自动结算 [M1]。
"""


class QuarterBoundsTest(unittest.TestCase):
    def test_bounds_for_each_quarter(self):
        self.assertEqual(qr.quarter_bounds(date(2026, 1, 15))[2], "2026Q1")
        self.assertEqual(qr.quarter_bounds(date(2026, 1, 15))[1], date(2026, 3, 31))
        self.assertEqual(qr.quarter_bounds(date(2026, 12, 31))[2], "2026Q4")
        self.assertEqual(qr.quarter_bounds(date(2026, 12, 31))[0], date(2026, 10, 1))
        self.assertEqual(qr.quarter_bounds(date(2026, 6, 1))[1], date(2026, 6, 30))


class AnnualEvidenceTest(unittest.TestCase):
    def test_series_and_year_are_present(self):
        rows = qr.build_annual_evidence(SNAPSHOT)
        self.assertTrue(rows)
        vn = [r for r in rows if "越南" in r["country"] and "GDP" in r["indicator"]]
        self.assertEqual(len(vn), 1)
        text = vn[0]["text"]
        self.assertIn("2025", text)
        self.assertIn("近五年序列", text)
        self.assertIn("2023:5.0", text)

    def test_missing_country_is_skipped_not_fabricated(self):
        rows = qr.build_annual_evidence(SNAPSHOT)
        self.assertFalse([r for r in rows if "缅甸" in r["country"]])

    def test_empty_snapshot_returns_explicit_gap(self):
        rows = qr.build_annual_evidence({})
        self.assertEqual(len(rows), 1)
        self.assertIn("缺失", rows[0]["text"])


class ValidateTest(unittest.TestCase):
    def _packet(self):
        return [{"id": "D1", "kind": "data", "text": "x"}, {"id": "D2", "kind": "data", "text": "y"},
                {"id": "M1", "kind": "market", "text": "z"}]

    def test_good_report_passes(self):
        self.assertTrue(qr.validate(GOOD, self._packet()))

    def test_missing_section_fails(self):
        bad = GOOD.replace("## 政策建议", "## 别的标题")
        with self.assertRaisesRegex(ValueError, "缺章节"):
            qr.validate(bad, self._packet())

    def test_unknown_citation_fails(self):
        bad = GOOD.replace("[D1]", "[D9]", 1)
        with self.assertRaisesRegex(ValueError, "不存在"):
            qr.validate(bad, self._packet())

    def test_no_citation_fails(self):
        bad = GOOD
        for tok in ("[D1]", "[D2]", "[M1]"):
            bad = bad.replace(tok, "")
        with self.assertRaisesRegex(ValueError, "没有任何证据引用"):
            qr.validate(bad, self._packet())

    def test_bad_settlement_spec_fails(self):
        bad = GOOD.replace("USDJPY <= 165 @2027-06-30", "看情况")
        with self.assertRaisesRegex(ValueError, "不可解析"):
            qr.validate(bad, self._packet())

    def test_polarity_conflict_fails(self):
        bad = GOOD.replace("| Q1 | 越南增速维持在 7% 以上 |",
                           "| Q1 | 美联储不降息 |").replace(
            "USDJPY <= 165 @2027-06-30", "event:FED_CUT@2027-06-30")
        with self.assertRaisesRegex(ValueError, "方向"):
            qr.validate(bad, self._packet())


class RenderReportTest(unittest.TestCase):
    def test_header_and_index(self):
        packet = [{"id": "D1", "kind": "data", "text": "越南 GDP", "url": "https://x"},
                  {"id": "E1", "kind": "news", "title": "新闻", "source": "s",
                   "date": "2026-12-01", "url": "https://y"}]
        out = qr.render_report(packet, GOOD, date(2026, 12, 31))
        self.assertIn("# 10+3 季度深度研究报告｜2026Q4", out)
        self.assertIn("2026-10-01 至 2026-12-31", out)
        self.assertIn("## 证据索引", out)
        self.assertIn("[D1](https://x)", out)
        self.assertIn("[E1](https://y)", out)


class QuarterlyPanelTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = (render.OUT, render.SITE)
        render.OUT = os.path.join(self.tmp.name, "out")
        render.SITE = os.path.join(self.tmp.name, "docs")
        os.makedirs(os.path.join(render.OUT, "quarterly"))
        with open(os.path.join(render.OUT, "quarterly", "2026-12-31.md"),
                  "w", encoding="utf-8") as f:
            f.write("# 10+3 季度深度研究报告｜2026Q4\n\n" + GOOD)

    def tearDown(self):
        render.OUT, render.SITE = self._old
        self.tmp.cleanup()

    def test_panel_and_archive_pages(self):
        out = render._quarterly_panel()
        self.assertIn("季度深度研究", out)
        self.assertIn("2026Q4", out)
        self.assertIn("执行摘要", out)
        self.assertIn("mh-score-wrap", out)
        page = os.path.join(render.SITE, "quarterly", "2026-12-31.html")
        self.assertTrue(os.path.exists(page))
        with open(page, encoding="utf-8") as f:
            html = f.read()
        self.assertIn("季度判断", html)
        self.assertTrue(os.path.exists(
            os.path.join(render.SITE, "quarterly", "index.html")))

    def test_panel_hidden_when_empty(self):
        import shutil
        shutil.rmtree(os.path.join(render.OUT, "quarterly"))
        self.assertEqual(render._quarterly_panel(), "")


class EvidenceIdRangeTest(unittest.TestCase):
    """真实故障：证据包 2 万字、编号到 M29，模型编出 M45。"""

    def _packet(self):
        return ([{"id": "E%d" % i, "kind": "news", "title": "t"} for i in range(1, 91)]
                + [{"id": "D%d" % i, "kind": "data", "text": "d"} for i in range(1, 76)]
                + [{"id": "M%d" % i, "kind": "market", "text": "m"} for i in range(1, 30)])

    def test_evidence_text_states_id_bounds(self):
        txt = qr.evidence_text(self._packet())
        self.assertIn("E1 到 E90", txt)
        self.assertIn("D1 到 D75", txt)
        self.assertIn("M1 到 M29", txt)
        self.assertIn("没有更大的编号", txt)

    def test_id_max(self):
        self.assertEqual(qr._id_max(self._packet()), (90, 75, 29))
        self.assertEqual(qr._id_max([]), (0, 0, 0))

    def test_out_of_range_still_rejected(self):
        packet = [{"id": "D1", "kind": "data", "text": "x"}, {"id": "M1", "kind": "market", "text": "z"}]
        bad = GOOD.replace("[D1]", "[M45]", 1)
        with self.assertRaisesRegex(ValueError, "不存在"):
            qr.validate(bad, packet)


class CitationNormalizeTest(unittest.TestCase):
    """真实故障：15,676 字合格报告全写成 `D32；`，被判「没有任何证据引用」丢弃。"""

    def test_bare_ids_become_bracketed(self):
        t = "增长分化，D32；菲律宾 4.4%，D54。"
        self.assertEqual(qr.normalize_citations(t), "增长分化，[D32]；菲律宾 4.4%，[D54]。")

    def test_already_bracketed_untouched(self):
        t = "[D1][M2][E3]"
        self.assertEqual(qr.normalize_citations(t), "[D1][M2][E3]")

    def test_mixed(self):
        t = "已有 [M11] 与裸 M12，还有 [D1][E9]。"
        out = qr.normalize_citations(t)
        self.assertIn("[M11]", out)
        self.assertIn("[M12]", out)
        self.assertIn("[D1]", out)
        self.assertIn("[E9]", out)
        self.assertNotIn("[[", out)

    def test_does_not_touch_normal_words_with_digits(self):
        t = "2025 年 GDP 增速 8.0%，A1 级评级，M2 货币供应。"
        out = qr.normalize_citations(t)
        # M2 会被当作引用（这是可接受的过度归一化），但年份和数字不能被改
        self.assertIn("2025", out)
        self.assertIn("8.0%", out)

    def test_report_with_bare_ids_now_passes(self):
        packet = [{"id": "D1", "kind": "data", "text": "x"},
                  {"id": "D2", "kind": "data", "text": "y"},
                  {"id": "M1", "kind": "market", "text": "z"}]
        bare = GOOD
        for tok in ("[D1]", "[D2]", "[M1]"):
            bare = bare.replace(tok, tok[1:-1] + "；")
        self.assertTrue(qr.validate(bare, packet))


class QuarterlyStandalonePageTest(unittest.TestCase):
    """真实故障：导航加了「季度研究 → /quarterly.html」，但页面没生成，503 死链。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = (render.OUT, render.SITE)
        render.OUT = os.path.join(self.tmp.name, "out")
        render.SITE = os.path.join(self.tmp.name, "docs")
        os.makedirs(os.path.join(render.OUT, "quarterly"))
        with open(os.path.join(render.OUT, "quarterly", "2026-12-31.md"),
                  "w", encoding="utf-8") as f:
            f.write("# 10+3 季度深度研究报告｜2026Q4\n\n" + GOOD)

    def tearDown(self):
        render.OUT, render.SITE = self._old
        self.tmp.cleanup()

    def test_standalone_page_exists(self):
        render._quarterly_panel()
        page = os.path.join(render.SITE, "quarterly.html")
        self.assertTrue(os.path.exists(page), "导航指向 /quarterly.html，必须生成")
        with open(page, encoding="utf-8") as f:
            html = f.read()
        self.assertIn("季度深度研究", html)
        self.assertIn("执行摘要", html)

    def test_nav_points_to_generated_page(self):
        import site_shell
        urls = [u for _label, u, _key in site_shell.NAV_ITEMS]
        self.assertIn("/quarterly.html", urls)
        render._quarterly_panel()
        self.assertTrue(os.path.exists(os.path.join(render.SITE, "quarterly.html")))


if __name__ == "__main__":
    unittest.main()
