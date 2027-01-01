"""季度研究报告（AREO 格式）：季度边界、证据层、附录、质检、渲染与页面。"""
import os
import sys
import tempfile
import unittest
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import quarterly_report as qr  # noqa: E402
import render  # noqa: E402
from render.macro import _amro_read_block, _quarter_title, _quarterly_panel, _strip_report_head  # noqa: E402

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

GOOD = """TITLE: 美元是真正的主导变量，不是本地需求

## Highlights

- 核心判断：区域金融条件被动收紧，但内需没有共同周期 [D1][M1]。
- 通胀分裂为双峰，区域不存在统一货币政策立场 [D2]。

## 一、真正的主导变量是美元，不是本地需求

多数人把本轮收紧归因于本地通胀，但证据指向美元 [D1][M1]。

### 美元渠道比本地需求更快

美元广义指数季内上行 4.56 至 125.9 [M1]，越南 2025 年增速 8.0% [D1]。

[[FIG:growth]]

这张图要读者看的是分层的宽度。

## 二、最脆弱的是储备薄且经常账户为负的经济体

菲律宾与柬埔寨同时满足两个条件 [D1]。

## 三、缓冲不足是结构性的，短期无法修复

储备积累依赖持续顺差 [D1]。

## 四、专题：美元周期如何约束区域政策空间

机制与证据 [M1][D1]。

## 季度判断

| 编号 | 判断 | 概率 | 期限 | 证伪阈值 | 结算命题 | 证据 |
|---|---|---|---|---|---|---|
| Q1 | 越南增速维持在 7% 以上 | 60% | 2个季度 | 跌破 7% | USDJPY <= 165 @2027-06-30 | [D1] |

## 数据与方法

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


class AppendixTest(unittest.TestCase):
    """AREO 附录表：逐经济体 × 指标 × 年份。"""

    def test_appendix_table_shape(self):
        out = qr.build_appendix(SNAPSHOT)
        self.assertIn("| 经济体 / 指标 |", out)
        self.assertIn("| **越南** |", out)
        self.assertIn("| 实际 GDP 增速 | 5.0 | 7.1 | 8.0 |", out)
        # 无观测的年份用 — 而不是留空或补零
        self.assertIn("—", out)

    def test_appendix_empty_when_no_data(self):
        self.assertEqual(qr.build_appendix({}), "")
        self.assertEqual(qr.build_appendix({"countries": {}}), "")

    def test_appendix_marks_missing_years_per_indicator(self):
        out = qr.build_appendix(SNAPSHOT)
        # 通胀只有 2024/2025 两年，2023 必须是 —
        self.assertIn("| CPI 通胀 | — | 3.6 | 3.3 |", out)


class ValidateTest(unittest.TestCase):
    def _packet(self):
        return [{"id": "D1", "kind": "data", "text": "x"},
                {"id": "D2", "kind": "data", "text": "y"},
                {"id": "M1", "kind": "market", "text": "z"}]

    def test_good_report_passes(self):
        self.assertTrue(qr.validate(GOOD, self._packet()))

    def test_missing_title_fails(self):
        _title, body = qr.extract_title(GOOD)
        with self.assertRaisesRegex(ValueError, "缺标题行"):
            qr.validate(body, self._packet())

    def test_missing_section_fails(self):
        bad = GOOD.replace("## 三、缓冲不足是结构性的，短期无法修复", "## 别的标题")
        with self.assertRaisesRegex(ValueError, "缺章节"):
            qr.validate(bad, self._packet())

    def test_highlights_must_be_bullets(self):
        # Highlights 整节改成普通段落（没有任何「- 」条目）才应被判失败
        head, rest = GOOD.split("## Highlights", 1)
        _hl, tail = rest.split("## 一、", 1)
        bad = head + "## Highlights\n\n区域增长 4.9%，内需仍是主引擎 [D1][M1]。\n\n## 一、" + tail
        with self.assertRaisesRegex(ValueError, "Highlights"):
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


class TitleTest(unittest.TestCase):
    def test_extract_title_takes_first_line_and_strips_it(self):
        title, body = qr.extract_title("TITLE: 贬值不是美元现象，是缓冲厚度的定价\n\n## Highlights\n")
        self.assertEqual(title, "贬值不是美元现象，是缓冲厚度的定价")
        self.assertTrue(body.startswith("## Highlights"))
        self.assertNotIn("TITLE:", body)

    def test_extract_title_without_line_returns_empty(self):
        title, body = qr.extract_title("## Highlights\n- x\n")
        self.assertEqual(title, "")
        self.assertIn("## Highlights", body)

    def test_render_report_falls_back_when_no_title(self):
        out = qr.render_report([{"id": "D1", "kind": "data", "text": "x", "url": ""}],
                               "## Highlights\n- x [D1]\n", date(2026, 12, 31))
        self.assertIn("# 10+3 区域季度研究报告", out)


class CitationNormalizeTest(unittest.TestCase):
    def test_bare_ids_become_bracketed(self):
        t = "增长分化，D32；菲律宾 4.4%，D54。"
        self.assertEqual(qr.normalize_citations(t), "增长分化，[D32]；菲律宾 4.4%，[D54]。")

    def test_already_bracketed_untouched(self):
        self.assertEqual(qr.normalize_citations("[D1][M2][E3]"), "[D1][M2][E3]")

    def test_report_with_bare_ids_passes(self):
        packet = [{"id": "D1", "kind": "data", "text": "x"},
                  {"id": "D2", "kind": "data", "text": "y"},
                  {"id": "M1", "kind": "market", "text": "z"}]
        bare = GOOD
        for tok in ("[D1]", "[D2]", "[M1]"):
            bare = bare.replace(tok, tok[1:-1] + "；")
        self.assertTrue(qr.validate(bare, packet))


class EvidenceIdRangeTest(unittest.TestCase):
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


class RenderReportTest(unittest.TestCase):
    def test_header_appendix_and_index(self):
        packet = [{"id": "D1", "kind": "data", "text": "越南 GDP", "url": "https://x"},
                  {"id": "E1", "kind": "news", "title": "新闻", "source": "s",
                   "date": "2026-12-01", "url": "https://y"}]
        out = qr.render_report(packet, GOOD, date(2026, 12, 31),
                               appendix="| 表头 |\n|---|\n| 值 |")
        # the TITLE line becomes the report's H1; it is no longer in the body
        self.assertIn("# 美元是真正的主导变量，不是本地需求", out)
        self.assertNotIn("TITLE:", out)
        self.assertIn("> 10+3 区域季度研究报告 · 2026Q4 · 报告季度：2026-10-01 至 2026-12-31", out)
        self.assertIn("2026-10-01 至 2026-12-31", out)
        self.assertIn("## 附录：主要宏观经济与金融指标", out)
        self.assertIn("## 证据索引", out)
        self.assertIn("[D1](https://x)", out)
        self.assertIn("[E1](https://y)", out)

    def test_no_appendix_when_empty(self):
        out = qr.render_report([{"id": "D1", "kind": "data", "text": "x", "url": ""}],
                               GOOD, date(2026, 12, 31), appendix="")
        self.assertNotIn("## 附录", out)


class QuarterlyPanelTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = (render.OUT, render.SITE)
        render.OUT = os.path.join(self.tmp.name, "out")
        render.SITE = os.path.join(self.tmp.name, "docs")
        os.makedirs(os.path.join(render.OUT, "quarterly"))
        title, body = qr.extract_title(GOOD)
        with open(os.path.join(render.OUT, "quarterly", "2026-12-31.md"),
                  "w", encoding="utf-8") as f:
            f.write("# %s\n\n" % title
                    + "> 10+3 区域季度研究报告 · 2026Q4 · 报告季度：2026-10-01 至 2026-12-31 · 生成时间：2026-12-22\n\n"
                    + body)

    def tearDown(self):
        render.OUT, render.SITE = self._old
        self.tmp.cleanup()

    def test_panel_embeds_report_inline(self):
        out = _quarterly_panel()
        self.assertIn("ql-report", out)
        self.assertIn("2026Q4", out)
        self.assertIn("ql-cover", out)
        self.assertIn("ql-toc", out)
        # 正文直接嵌入宏观页；封面用观点式标题而不是通用名
        self.assertIn("Highlights", out)
        self.assertIn("三、缓冲不足", out)
        self.assertIn('<h2 class="ql-title">美元是真正的主导变量，不是本地需求</h2>', out)

    def test_title_shows_on_page_archive_and_read_card(self):
        _quarterly_panel()
        with open(os.path.join(render.SITE, "quarterly", "2026-12-31.html"),
                  encoding="utf-8") as f:
            html = f.read()
        self.assertIn("美元是真正的主导变量，不是本地需求", html)
        self.assertIn("<title>美元是真正的主导变量，不是本地需求 · 10+3 区域宏观研究季报 · geointel</title>",
                      html)
        with open(os.path.join(render.SITE, "quarterly", "index.html"),
                  encoding="utf-8") as f:
            idx = f.read()
        self.assertIn("2026Q4 · 美元是真正的主导变量，不是本地需求", idx)
        # 深读卡片标题用报告名（观点式标题只在季报封面）
        card = _amro_read_block()
        self.assertIn('<span class="am-card-t">10+3 区域宏观研究季报</span>', card)
        self.assertIn("季报 · 2026Q4", card)
        self.assertNotIn("美元是真正的主导变量，不是本地需求", card)

    def test_archive_and_print_page(self):
        _quarterly_panel()
        self.assertTrue(os.path.exists(
            os.path.join(render.SITE, "quarterly", "index.html")))
        page = os.path.join(render.SITE, "quarterly", "2026-12-31.html")
        self.assertTrue(os.path.exists(page))
        with open(page, encoding="utf-8") as f:
            html = f.read()
        self.assertIn("季度判断", html)
        # 独立打印页不再作为导航入口
        self.assertFalse(os.path.exists(os.path.join(render.SITE, "quarterly.html")))

    def test_panel_hidden_when_empty(self):
        import shutil
        shutil.rmtree(os.path.join(render.OUT, "quarterly"))
        self.assertEqual(_quarterly_panel(), "")


class QuarterlyNavTest(unittest.TestCase):
    """季报是区域宏观研究的一部分，不单列导航（用户 2026-12-22 明确要求）。"""

    def test_nav_has_no_quarterly_entry(self):
        import site_shell
        urls = [u for _label, u, _key in site_shell.NAV_ITEMS]
        self.assertNotIn("/quarterly.html", urls,
                         "季报应融入区域宏观研究页，不单列导航")
        self.assertIn("/macro.html", urls)


class ReportHeadStripTest(unittest.TestCase):
    """真实故障：独立页已由 page() 渲染标题，正文 H1 与元信息块又重复出现一次。"""

    def test_h1_and_meta_are_stripped(self):
        raw = ("# 10+3 区域季度研究报告｜2026Q4\n\n"
               "> 报告季度：2026-10-01 至 2026-12-31 · 生成时间：x\n\n"
               "> 免责声明\n\n## Highlights\n\n- 要点 [D1]\n")
        out = _strip_report_head(raw)
        self.assertNotIn("# 10+3", out)
        self.assertNotIn("报告季度", out)
        self.assertIn("## Highlights", out)
        self.assertIn("- 要点", out)

    def test_body_without_head_is_unchanged(self):
        raw = "## Highlights\n\n- 要点 [D1]\n"
        self.assertEqual(_strip_report_head(raw), raw)

    def test_page_renders_title_once(self):
        tmp = tempfile.TemporaryDirectory()
        old = (render.OUT, render.SITE)
        render.OUT = os.path.join(tmp.name, "out")
        render.SITE = os.path.join(tmp.name, "docs")
        try:
            os.makedirs(os.path.join(render.OUT, "quarterly"))
            title, body = qr.extract_title(GOOD)
            with open(os.path.join(render.OUT, "quarterly", "2026-12-31.md"),
                      "w", encoding="utf-8") as f:
                f.write("# %s\n\n" % title
                        + "> 报告季度：2026-10-01 至 2026-12-31\n\n" + body)
            _quarterly_panel()
            with open(os.path.join(render.SITE, "quarterly", "2026-12-31.html"),
                      encoding="utf-8") as f:
                html = f.read()
            # 正文里不应再出现重复的元信息引用块（封面已有）
            self.assertEqual(html.count("报告季度：2026-10-01"), 0,
                             "元信息只由封面渲染，正文不应重复")
            # 正文标题层级从 h2 开始，不出现 h1 内容标题
            self.assertNotIn(">10+3 区域季度研究报告｜", html)
            # 页首 H1 用报告类型，封面用文章标题（不重复）
            self.assertIn('<h1 class="dateline q">10+3 区域宏观研究季报</h1>', html)
            self.assertEqual(
                html.count('<h2 class="ql-title">美元是真正的主导变量，不是本地需求</h2>'), 1)
        finally:
            render.OUT, render.SITE = old
            tmp.cleanup()


class QuarterTitleTest(unittest.TestCase):
    """文章标题取正文 H1（观点式、概括全文）；不再拿第一章标题充当全文标题。"""

    def test_generic_h1_yields_no_article_title(self):
        raw = ("# 10+3 区域季度研究报告｜2026Q4\n\n> 元信息\n\n"
               "## 一、贬值不是美元现象，是缓冲厚度的定价\n\n正文\n")
        self.assertEqual(_quarter_title(raw), "")

    def test_new_h1_is_used_as_title(self):
        raw = "# 贬值不是美元现象，是缓冲厚度的定价\n\n> 元信息\n\n## 一、别的标题\n"
        self.assertEqual(_quarter_title(raw), "贬值不是美元现象，是缓冲厚度的定价")

    def test_no_title_anywhere_yields_empty(self):
        self.assertEqual(_quarter_title("## Highlights\n- x\n"), "")

    def test_apply_title_inserts_headline_and_report_type(self):
        md = ("# 10+3 区域季度研究报告｜2026Q4\n\n"
              "> 报告季度：2026-10-01 至 2026-12-31 · 生成时间：x\n\n## Highlights\n\n- 要点 [D1]\n")
        out = qr.apply_title(md, "缓冲厚度才是亚洲货币的定价锚")
        self.assertTrue(out.startswith("# 缓冲厚度才是亚洲货币的定价锚\n"))
        self.assertIn("> 10+3 区域宏观研究季报 · 2026Q4 · 报告季度：2026-10-01 至 2026-12-31", out)
        self.assertEqual(_quarter_title(out), "缓冲厚度才是亚洲货币的定价锚")
        # idempotent: applying again does not duplicate the prefix
        again = qr.apply_title(out, "缓冲厚度才是亚洲货币的定价锚")
        self.assertEqual(again, out)


class StaleEntryCleanupTest(unittest.TestCase):
    """真实故障：季报并入宏观页后，旧的 docs/quarterly.html 残留，带过期导航，
    导致 CI「导航只能有一种」门禁失败。"""

    def test_stale_entry_page_is_removed(self):
        tmp = tempfile.TemporaryDirectory()
        old = (render.OUT, render.SITE)
        render.OUT = os.path.join(tmp.name, "out")
        render.SITE = os.path.join(tmp.name, "docs")
        try:
            os.makedirs(os.path.join(render.OUT, "quarterly"))
            os.makedirs(render.SITE)
            _title, body = qr.extract_title(GOOD)
            with open(os.path.join(render.OUT, "quarterly", "2026-12-31.md"),
                      "w", encoding="utf-8") as f:
                f.write("# 报告\n\n> 报告季度：x\n\n" + body)
            stale = os.path.join(render.SITE, "quarterly.html")
            with open(stale, "w", encoding="utf-8") as f:
                f.write("<html>old nav</html>")
            _quarterly_panel()
            self.assertFalse(os.path.exists(stale), "废弃的入口页必须被清掉")
        finally:
            render.OUT, render.SITE = old
            tmp.cleanup()


class NewsSamplingTest(unittest.TestCase):
    def test_news_is_sampled_across_weeks(self):
        from collections import Counter
        from datetime import timedelta
        from unittest import mock

        def fake_between(start, end, limit=1500, categories=None):
            end_d = date.fromisoformat(str(end)[:10])
            return [{"title": "标题 %s %d" % (end, i), "source": "scmp",
                     "published": (end_d - timedelta(days=i)).isoformat() + "T08:00:00",
                     "link": "https://example.com/%d" % i, "region": "asia"}
                    for i in range(5)]

        def fake_material(items, decisions, **kw):
            return {"published": [], "regional": list(items)}

        with mock.patch("store.between", side_effect=fake_between), \
                mock.patch("render.amro_material", side_effect=fake_material):
            rows = qr.build_quarterly_news_evidence(date(2026, 12, 31), limit=90)
        self.assertEqual(len(rows), 70)
        self.assertEqual(set(Counter(r["date"][:7] for r in rows)),
                         {"2026-10", "2026-11", "2026-12"})
        self.assertEqual([r["id"] for r in rows], ["E%d" % i for i in range(1, 71)])
        self.assertEqual(rows[0]["source"], "scmp")


if __name__ == "__main__":
    unittest.main()
