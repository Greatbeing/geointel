"""English edition: chrome, the four pages, English weekly parsing, graceful fallbacks."""
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import en_macro_weekly  # noqa: E402
import en_site  # noqa: E402
import macro_journal  # noqa: E402
import site_shell  # noqa: E402

WEEKLY_MD = """# 10+3 Weekly Macro Research — week ending 2026-12-27

> Monitoring window: 2026-12-21 to 2026-12-27 · Generated: 2026-12-27 03:00 UTC · Scope: 10+3

## This week's thesis
**Energy and Treasuries hit together, Asia still complacent**

Brent jumped 11.7% to 93.0 and the 10y Treasury sits at 5.02% [M1], yet VIX fell 34% [M2].

| ID | Judgement | Probability | Horizon | Falsifier | Settlement proposition | Evidence |
|---|---|---|---|---|---|---|
| J1 | 10y Treasury breaks 5.20% | 55% | 1 month | DGS10 back below 4.80% | DGS10 >= 5.20 @2027-01-25 | [M1] |
| J2 | VIX rises above 20 | 40% | 1 month | VIX falls below 13.0 | VIX >= 20.0 @2027-01-25 | [M2] |

## Core judgements this week

1. **Fact**: ... [M1]. **Inference**: ... [M2].

## Data notes and limitations

- Annual data; observation years differ [D1].
"""


class EnglishChromeTest(unittest.TestCase):
    def test_english_page_has_english_nav_and_footer(self):
        doc = site_shell.page("geointel", "kicker", "<p>x</p>", "home", lang="en")
        self.assertIn('<html lang="en">', doc)
        nav = doc.split("<nav>")[1].split("</nav>")[0]
        for label in ("Home", "10+3 Macro", "Track record", "Methodology", "中文"):
            self.assertIn(label, nav)
        # the quarterly report is part of 10+3 Macro, not a separate nav destination
        self.assertNotIn("Quarterly", nav)
        self.assertIn("Judgement on record, settled on schedule.", doc)
        self.assertIn("Based only on collected material", doc)
        self.assertNotIn("区域宏观研究", nav)

    def test_chinese_page_unchanged(self):
        doc = site_shell.page("测试", "副标题", "<p>正文</p>")
        self.assertIn('<html lang="zh-CN">', doc)
        self.assertIn("区域宏观研究", doc)
        self.assertIn(">EN</a>", doc)


class EnglishBuildTest(unittest.TestCase):
    def test_build_writes_four_pages(self):
        with tempfile.TemporaryDirectory() as d:
            r = en_site.build(site_dir=d)
            self.assertEqual(r["en_pages"], 4)
            self.assertTrue(os.path.exists(os.path.join(d, "en", "quarterly", "index.html")))
            self.assertFalse(os.path.exists(os.path.join(d, "en", "quarterly.html")))
            for name in ("index.html", "macro.html", "track-record.html", "methodology.html"):
                p = os.path.join(d, "en", name)
                self.assertTrue(os.path.exists(p), name)
                with open(p, encoding="utf-8") as f:
                    h = f.read()
                self.assertIn('<html lang="en">', h)
                self.assertIn('<meta name="description"', h)
                self.assertIn('href="/geointel/en/', h)  # english nav links

    def test_build_does_not_raise_when_data_is_missing(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as here:
            with mock.patch.object(en_site, "HERE", here), \
                    mock.patch.object(en_site, "EN_WEEKLY_DIR", os.path.join(here, "wk")), \
                    mock.patch.object(en_site, "EN_JOURNAL_PATH", os.path.join(here, "j.json")), \
                    mock.patch.object(en_site, "EN_QUARTERLY_DIR", os.path.join(here, "q")):
                r = en_site.build(site_dir=d)
            self.assertEqual(r["en_pages"], 4)
            with open(os.path.join(d, "en", "quarterly", "index.html"), encoding="utf-8") as f:
                q = f.read()
            self.assertIn("No editions yet", q)
            self.assertFalse(os.path.exists(os.path.join(d, "en", "quarterly.html")))

    def test_methodology_mentions_brier_and_limitations(self):
        body = en_site._methodology_body()
        self.assertIn("Brier", body)
        self.assertIn("Limitations", body)
        self.assertIn("% of GDP", body)
        self.assertNotIn("%%", body)


class EnglishWeeklyParseTest(unittest.TestCase):
    def test_parse_headline_deck_and_window(self):
        head, deck, rng = en_site._parse_weekly(WEEKLY_MD)
        self.assertEqual(head, "Energy and Treasuries hit together, Asia still complacent")
        self.assertIn("Brent jumped", deck)
        self.assertEqual(rng, "2026-12-21 to 2026-12-27")

    def test_english_scorecard_is_parsed_by_macro_journal(self):
        rows = macro_journal.parse_scorecard(WEEKLY_MD)
        self.assertEqual([r["id"] for r in rows], ["J1", "J2"])
        self.assertEqual(rows[0]["claim"], "10y Treasury breaks 5.20%")
        self.assertEqual(rows[0]["prob"], 55)
        self.assertEqual(rows[0]["spec"], "DGS10 >= 5.20 @2027-01-25")
        st = macro_journal.parse_settle(rows[0]["spec"])
        self.assertEqual(st["series"], "DGS10")

    def test_english_weekly_builds_native_pages_from_files(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as wk:
            p = os.path.join(wk, "2026-12-27.md")
            with open(p, "w", encoding="utf-8") as f:
                f.write(WEEKLY_MD)
            with mock.patch.object(en_site, "EN_WEEKLY_DIR", wk), \
                    mock.patch.object(en_site, "EN_JOURNAL_PATH", os.path.join(wk, "journal.json")):
                r = en_site.build(site_dir=d)
            self.assertEqual(r["en_pages"], 4)
            self.assertTrue(os.path.exists(os.path.join(d, "en", "macro-weekly", "2026-12-27.html")))
            with open(os.path.join(d, "en", "macro-weekly", "2026-12-27.html"), encoding="utf-8") as f:
                h = f.read()
            self.assertIn("Energy and Treasuries hit together", h)
            self.assertIn("J1", h)
            # headline is a paragraph, not a bullet list item
            self.assertNotIn('<ul class="items"><li><strong>Energy', h)
            self.assertIn("<p><strong>Energy and Treasuries hit together", h)
            # markdown tables are wrapped and short columns marked nowrap
            self.assertIn('class="en-md-wrap"', h)
            self.assertIn('class="en-nw"', h)
            self.assertIn('class="pct-cell en-nw"', h)

    def test_long_english_headline_is_split_from_deck(self):
        md = ("## This week's thesis\n"
              "**Energy and Treasuries hit together, Asia still complacent**\n"
              "Brent jumped 11.7% to 93.0 and the 10y Treasury sits at 5.02% [M1].\n")
        html = en_site._en_report_html(md)
        self.assertNotIn('<ul class="items">', html)
        self.assertIn("<p><strong>Energy and Treasuries hit together, Asia still complacent</strong></p>",
                      html)


class EnglishWeeklyEvidenceTest(unittest.TestCase):
    def test_market_evidence_has_english_labels(self):
        rows = en_macro_weekly.build_market_evidence()
        if not rows:
            self.skipTest("no market data in this checkout")
        text = " ".join(r.get("text", "") for r in rows)
        self.assertNotIn("美债", text)

    def test_data_evidence_is_english(self):
        snap = {"countries": {"VN": {"english": "Viet Nam", "name": "越南", "indicators": {
            "gdp_growth": {"code": "x", "observations": [
                {"year": 2024, "value": 7.1}, {"year": 2025, "value": 8.0}]}}}},
            "indicators": {"gdp_growth": {"label": "实际 GDP 增速", "unit": "%", "digits": 1}}}
        rows = en_macro_weekly.build_data_evidence(snap)
        gdp = [r for r in rows if "Real GDP growth" in r["text"]]
        self.assertEqual(len(gdp), 1)
        self.assertIn("Viet Nam", gdp[0]["text"])
        self.assertNotIn("越南", gdp[0]["text"])


class EnglishAuditRegressionTest(unittest.TestCase):
    def test_headline_size_class_scales_with_length(self):
        short = "VIX is too low"
        long = "Japan's JGB curve is breaking down faster than the BOJ can defend"
        self.assertEqual(en_site._call_class(short), "en-call lg")
        self.assertEqual(en_site._call_class(long), "en-call sm")
        self.assertIn('class="en-call sm"', en_site._call_html(long))
        self.assertIn("&lt;b&gt;", en_site._call_html("<b>x</b>"))

    def test_source_name_en_prefers_english_name(self):
        name = en_macro_weekly.source_name_en("scmp")
        self.assertEqual(name, "South China Morning Post")
        self.assertEqual([c for c in name if "\u4e00" <= c <= "\u9fff"], [])

    def test_news_evidence_uses_english_source_names(self):
        from datetime import date
        items = [{"title": "BOJ holds rates", "source": "scmp",
                  "published": "2026-12-26 08:00:00", "summary": "x",
                  "link": "https://example.com/1"}]
        with mock.patch("render.amro_material", return_value={"published": items, "regional": []}):
            rows = en_macro_weekly.build_news_evidence(items, date(2026, 12, 21), date(2026, 12, 27))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["source"], "South China Morning Post")
        self.assertNotIn("南华", rows[0]["source"])


    def test_english_title_strips_chinese_publisher_suffix(self):
        self.assertEqual(
            en_macro_weekly.english_title(
                "Chang Junhong attends the 3rd BRICS Finance meeting - 中华人民共和国财政部"),
            "Chang Junhong attends the 3rd BRICS Finance meeting")
        self.assertEqual(en_macro_weekly.english_title("BOJ holds rates - Reuters"),
                         "BOJ holds rates - Reuters")
        self.assertEqual(
            en_macro_weekly.english_title("LPR (loan prime rate) - 人民银行 - 中国人民银行"),
            "LPR (loan prime rate)")


QUARTERLY_MD = """# Asia's currency stress is a buffer story, not a dollar story

> 10+3 Regional Quarterly Report · 2026Q4 · Reporting quarter: 2026-10-01 to 2026-12-31 · Generated: 2026-12-31 07:00 UTC · Scope: 10+3: ASEAN-10 plus China, Japan and Korea (13 members); Hong Kong SAR listed separately as an economy (not a member)

> Automated research aid; not an official view of AMRO or any institution.

## Highlights

- Most people read Asia's currency moves as a dollar story, but the evidence points to a buffer story [M11].
- Second bullet with evidence [D1].

## I. The dollar squeeze is a buffer story

Text before the figure [M11].

[[FIG:growth]]

Text after the figure [M1].

### Sub judgement one

More text [M2].

## II. Who is vulnerable

Text [D2].

## III. Structural constraint

Text [D3].

## IV. Special topic: reserve adequacy

Text [D4].

## Quarterly judgements

| ID | Judgement | Probability | Horizon | Falsifier | Settlement proposition | Evidence |
|---|---|---|---|---|---|---|
| Q1 | The 10y Treasury stays above 5.00% | 60% | 1 quarter | DGS10 closes below 4.80% | DGS10 >= 5.00 @2027-03-31 | [M4] |
| Q2 | The yen weakens past 165 | 45% | 1 quarter | USDJPY closes below 160 | USDJPY >= 165.0 @2027-03-31 | [M13] |

## Data and method

- Sources and frequencies [D1][M1].

## Appendix: Key macroeconomic and financial indicators

| Economy / indicator | 2022 | 2023 | 2024 | 2025 |
|---|---:|---:|---:|---:|
| **Viet Nam** | | | | |
| Real GDP growth (%) | 8.0 | 5.0 | 7.1 | 8.0 |

## Evidence index

- [E1](https://example.com/1) · Some headline · BBC World · 2026-12-20
- [D1](https://api.worldbank.org/v2/) · Viet Nam, Real GDP growth: 8.0% (observation year 2025)
- [M1](https://fred.stlouisfed.org/) · Fed funds rate (DFF) = 4.14%; latest observation 2026-12-16
"""


class EnglishQuarterlyPageTest(unittest.TestCase):
    def _build(self, quarterly_md=QUARTERLY_MD):
        d = tempfile.mkdtemp()
        qd = tempfile.mkdtemp()
        with open(os.path.join(qd, "2026-12-31.md"), "w", encoding="utf-8") as f:
            f.write(quarterly_md)
        with mock.patch.object(en_site, "EN_QUARTERLY_DIR", qd):
            r = en_site.build(site_dir=d)
        return r, d

    def test_quarterly_lives_in_macro_page_and_archive(self):
        r, d = self._build()
        self.assertEqual(r["en_pages"], 4)
        self.assertTrue(r["quarterly"])
        for name in (os.path.join("quarterly", "2026-12-31.html"),
                     os.path.join("quarterly", "index.html")):
            self.assertTrue(os.path.exists(os.path.join(d, "en", name)), name)
        self.assertFalse(os.path.exists(os.path.join(d, "en", "quarterly.html")))
        with open(os.path.join(d, "en", "macro.html"), encoding="utf-8") as f:
            h = f.read()
        # the quarterly report is a read-in-full card on the macro page (Chinese framework)
        self.assertIn("Quarterly · 2026Q4", h)
        # read card shows the report name; the article headline stays on the quarterly cover
        self.assertIn('<span class="am-card-t">10+3 Regional Quarterly Report</span>', h)
        self.assertNotIn("Asia&#x27;s currency stress is a buffer story, not a dollar story", h)
        self.assertIn("/geointel/en/quarterly/2026-12-31.html", h)
        self.assertIn("Read in full", h)
        with open(os.path.join(d, "en", "quarterly", "2026-12-31.html"), encoding="utf-8") as f:
            qh = f.read()
        self.assertIn("ql-cover", qh)
        self.assertIn('<h2 class="ql-title">Asia&#x27;s currency stress is a buffer story, '
                      'not a dollar story</h2>', qh)
        self.assertIn("Quarterly judgements", qh)
        self.assertIn("Appendix: Key macroeconomic and financial indicators", qh)
        self.assertIn('aria-current="page">10+3 Macro', qh)

    def test_toc_anchors_match_heading_ids(self):
        _, d = self._build()
        with open(os.path.join(d, "en", "quarterly", "2026-12-31.html"), encoding="utf-8") as f:
            h = f.read()
        ids = set(re.findall(r'<h[23] id="([^"]+)"', h))
        anchors = re.findall(r'ql-toc-l\d"><a href="#([^"]+)"', h)
        self.assertGreaterEqual(len(anchors), 8)
        self.assertEqual([a for a in anchors if a not in ids], [])
        self.assertNotIn("evidence-index", anchors)

    def test_toc_anchor_handles_escaped_characters_and_duplicates(self):
        md = ("## II. Who's exposed & why\n\nText.\n\n## III. Same\n\nA.\n\n"
              "## III. Same\n\nB.\n")
        anchors = [a for _lv, _t, a in en_site._en_toc(md)]
        html_out = en_site._en_report_html(md)
        ids = re.findall(r'<h2 id="([^"]+)"', html_out)
        self.assertEqual(anchors, ids)

    def test_quarterly_scorecard_is_parsed(self):
        rows = macro_journal.parse_scorecard(QUARTERLY_MD)
        self.assertEqual([r["id"] for r in rows], ["Q1", "Q2"])
        self.assertEqual(rows[0]["prob"], 60)
        st = macro_journal.parse_settle(rows[0]["spec"])
        self.assertEqual(st["series"], "DGS10")

    def test_macro_page_has_kpi_and_quarterly_section(self):
        _, d = self._build()
        with open(os.path.join(d, "en", "macro.html"), encoding="utf-8") as f:
            h = f.read()
        self.assertIn("am-kpis", h)
        self.assertIn("quarterly research", h)
        self.assertIn("Quarterly · 2026Q4", h)
        self.assertIn("Read in full", h)
        self.assertNotIn("/geointel/en/quarterly.html", h)
        # Chinese macro page framework: lede → read cards → notes (always present)
        for marker in ("am-lede", "am-read", "am-notes", "caliber"):
            self.assertIn(marker, h)

    def test_home_page_links_quarterly(self):
        _, d = self._build()
        with open(os.path.join(d, "en", "index.html"), encoding="utf-8") as f:
            h = f.read()
        self.assertIn("Latest 10+3 quarterly report", h)
        self.assertIn("/geointel/en/quarterly/2026-12-31.html", h)

    def test_flagship_figure_library_has_areo_numbering(self):
        lib = en_site._en_figure_library([], flagship=True)
        if not lib.get("growth"):
            self.skipTest("no macro snapshot in this checkout")
        for key in ("growth", "inflation", "debt", "buffer", "reserves", "unemployment"):
            self.assertIn(key, lib)
        self.assertIn("Figure 1.1", lib["growth"])
        self.assertIn("Figure 1.3", lib["debt"])
        self.assertIn("Figure 2.1", lib["buffer"])
        macro = en_site._en_figure_library([])
        self.assertIn("Figure 1<", macro["growth"])
        self.assertNotIn("Figure 1.1", macro["growth"])

    def test_figure_library_is_english(self):
        lib = en_site._en_figure_library([])
        if not lib.get("growth"):
            self.skipTest("no macro snapshot in this checkout")
        for key in ("growth", "inflation", "buffer"):
            self.assertIn(key, lib)
        text = " ".join(lib.values())
        self.assertIn("Vietnam", text)
        self.assertIn("China (mainland)", text)
        self.assertNotIn("中国内地", text)
        self.assertNotIn("国内生产总值", text)


class EnglishChartTest(unittest.TestCase):
    def test_scatter_aria_and_judgment_life_english(self):
        import charts
        svg = charts.scatter([("Vietnam", 2.1, 6.5, ""), ("Laos", 3.4, 4.8, ""),
                              ("Malaysia", 4.3, 1.6, "")], "Reserves", "Current account",
                             aria="Scatter plot")
        self.assertIn('aria-label="Scatter plot"', svg)
        row = {"claim": "c", "prob": 60, "series": "DGS10", "op": ">=", "lo": 5.0, "hi": None,
               "cur": 5.07, "due": "2027-03-31", "thr_text": "5.00", "cur_text": "5.07"}
        en = charts.judgment_life(row, lang="en")
        self.assertIn("Judgement lifecycle", en)
        self.assertIn("Threshold 5.00", en)
        self.assertIn("Current 5.07", en)
        self.assertIn("Probability 60%", en)
        self.assertIn("Due 2027-03-31", en)
        zh = charts.judgment_life(row)
        self.assertIn("阈值 5.00", zh)
        self.assertIn("当前 5.07", zh)


if __name__ == "__main__":
    unittest.main()
