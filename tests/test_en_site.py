"""English edition: chrome, the four pages, English weekly parsing, graceful fallbacks."""
import os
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
                    mock.patch.object(en_site, "EN_JOURNAL_PATH", os.path.join(here, "j.json")):
                r = en_site.build(site_dir=d)
            self.assertEqual(r["en_pages"], 4)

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


if __name__ == "__main__":
    unittest.main()
