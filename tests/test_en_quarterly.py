"""English quarterly report: English evidence, validation, appendix and rendering."""
import os
import re
import sys
import unittest
from datetime import date, timedelta
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import en_quarterly_report as eq  # noqa: E402
import macro_journal  # noqa: E402

SNAP = {
    "countries": {"VN": {"english": "Viet Nam", "name": "越南", "indicators": {
        "gdp_growth": {"code": "NY.GDP.MKTP.KD.ZG", "observations": [
            {"year": 2022, "value": 8.0}, {"year": 2023, "value": 5.0},
            {"year": 2024, "value": 7.1}, {"year": 2025, "value": 8.0}]},
        "inflation": {"code": "FP.CPI.TOTL.ZG", "observations": [
            {"year": 2022, "value": 3.2}, {"year": 2023, "value": 3.3},
            {"year": 2024, "value": 3.6}, {"year": 2025, "value": 3.3}]},
        "current_account": {"code": "BN.CAB.XOKA.GD.ZS", "observations": [
            {"year": 2022, "value": -0.3}, {"year": 2023, "value": 4.0},
            {"year": 2024, "value": 5.5}, {"year": 2025, "value": 6.5}]},
        "government_debt": {"code": "GC.DOD.TOTL.GD.ZS", "observations": [
            {"year": 2022, "value": 35.0}, {"year": 2023, "value": 34.0},
            {"year": 2024, "value": 33.0}, {"year": 2025, "value": 32.0}]},
        "reserves_months": {"code": "FI.RES.TOTL.MO", "observations": [
            {"year": 2025, "value": 2.1}]},
        "unemployment": {"code": "SL.UEM.TOTL.ZS", "observations": [
            {"year": 2025, "value": 2.0}]},
    }}},
    "indicators": {
        "gdp_growth": {"label": "实际 GDP 增速", "unit": "%", "digits": 1},
        "inflation": {"label": "CPI 通胀", "unit": "%", "digits": 1},
        "current_account": {"label": "经常账户余额", "unit": "% GDP", "digits": 1},
        "government_debt": {"label": "中央政府债务", "unit": "% GDP", "digits": 1},
    },
}

PACKET = [
    {"id": "E1", "kind": "news", "title": "A headline", "source": "BBC World",
     "date": "2026-12-20"},
    {"id": "D1", "kind": "data", "text": "Viet Nam, Real GDP growth: 8.0% (observation year 2025)"},
    {"id": "M1", "kind": "market", "text": "US 10y Treasury (DGS10) = 5.07%; latest observation 2026-12-29"},
]

REPORT = """TITLE: Asia's currency stress is a buffer story, not a dollar story

## Highlights

- Most people read Asia's currency moves as a dollar story; the evidence says buffer [M1][D1].
- Second bullet with a number [E1].

## I. The dollar squeeze is a buffer story

Text [M1][D1].

[[FIG:growth]]

### Sub judgement one

More [E1].

[[FIG:inflation]]

> **Box 1.1 — What months of imports hides.** Reserves cover measures import cover only [D1].

[[FIG:debt]]

## II. Who is vulnerable

Text [D1].

Table 2.1 — Buffer metrics for selected economies

| Economy | Reserves (months) | Current account, % GDP |
|---|---|---|
| Viet Nam | 2.1 | 6.5 |
| Philippines | 7.3 | -3.5 |

[[FIG:buffer]]

## III. Structural constraint

Text [D1].

[[FIG:yields]]

[[FIG:fx_moves]]

## IV. Special topic: reserve adequacy

Text [D1].

[[FIG:reserves]]

[[FIG:unemployment]]

[[FIG:judgment]]

## Quarterly judgements

| ID | Judgement | Probability | Horizon | Falsifier | Settlement proposition | Evidence |
|---|---|---|---|---|---|---|
| Q1 | The 10y Treasury stays at or above 5.00% | 60% | 1 quarter | DGS10 closes below 4.80% | DGS10 >= 5.00 @2027-03-31 | [M1] |
| Q2 | The yen weakens past 165 | 45% | 1 quarter | USDJPY closes below 160 | USDJPY >= 165.0 @2027-03-31 | [M1] |

## Data and method

- Sources and frequencies [D1][M1].
"""


def _long_report(text):
    """Pad each chapter to the minimum word count so the length gate passes."""
    for mark, minimum in (("## I.", 1000), ("## II.", 750), ("## III.", 650), ("## IV.", 750)):
        i = text.find(mark)
        j = text.find("\n## ", i + 4)
        if j < 0:
            j = len(text)
        block = text[i:j]
        filler = " More evidence on the transmission channel is recorded in the pack [D1]."
        while len(block.split()) < minimum:
            block = block.rstrip() + filler
        text = text[:i] + block + text[j:]
    return text


REPORT_LONG = _long_report(REPORT)


class EnglishQuarterlyEvidenceTest(unittest.TestCase):
    def test_annual_evidence_is_english(self):
        rows = eq.build_annual_evidence(SNAP)
        gdp = [r for r in rows if r.get("indicator") == "Real GDP growth"]
        self.assertEqual(len(gdp), 1)
        self.assertIn("Viet Nam", gdp[0]["text"])
        self.assertIn("observation year 2025", gdp[0]["text"])
        self.assertIn("last five observations", gdp[0]["text"])
        self.assertNotIn("越南", gdp[0]["text"])
        self.assertNotIn("实际", gdp[0]["text"])

    def test_appendix_uses_english_names_and_labels(self):
        out = eq.build_appendix(SNAP)
        self.assertIn("| Economy / indicator |", out)
        self.assertIn("| Real GDP growth (%) |", out)
        self.assertIn("| Current account balance (% of GDP) |", out)
        self.assertIn("**Viet Nam**", out)
        self.assertEqual(re.findall(r"[\u4e00-\u9fff]", out), [])

    def test_market_evidence_is_english(self):
        rows = eq.build_quarterly_market_evidence(date(2026, 12, 31))
        if not rows:
            self.skipTest("no market data in this checkout")
        text = " ".join(r.get("text", "") for r in rows)
        self.assertIn("quarter average", text)
        self.assertEqual(re.findall(r"[\u4e00-\u9fff]", text), [])

    def test_evidence_text_lists_id_ranges_in_english(self):
        text = eq.evidence_text(PACKET)
        self.assertIn("[E1] A headline · BBC World · 2026-12-20", text)
        self.assertIn("Available E# IDs: E1 to E1", text)
        self.assertIn("Available D# IDs: D1 to D1", text)


class EnglishQuarterlyValidateTest(unittest.TestCase):
    def test_accepts_complete_report(self):
        self.assertTrue(eq.validate(REPORT_LONG, PACKET))

    def test_short_chapters_fail(self):
        with self.assertRaisesRegex(ValueError, "too short"):
            eq.validate(REPORT, PACKET)

    def test_missing_box_fails(self):
        bad = "\n".join(ln for ln in REPORT_LONG.splitlines() if not ln.startswith("> **Box"))
        with self.assertRaisesRegex(ValueError, "missing a Box"):
            eq.validate(bad, PACKET)

    def test_too_few_figures_fails(self):
        bad = re.sub(r"\[\[FIG:[a-z_]+\]\]", "", REPORT_LONG)
        bad = bad.replace("## II. Who is vulnerable", "## II. Who is vulnerable\n\n[[FIG:growth]]")
        bad = bad.replace("## III. Structural constraint", "## III. Structural constraint\n\n[[FIG:inflation]]")
        with self.assertRaisesRegex(ValueError, "too few figures"):
            eq.validate(bad, PACKET)

    def test_unknown_figure_marker_fails(self):
        bad = REPORT_LONG.replace("[[FIG:buffer]]", "[[FIG:buffer]]\n\n[[FIG:not_a_chart]]")
        with self.assertRaisesRegex(ValueError, "unknown figure markers"):
            eq.validate(bad, PACKET)

    def test_missing_chapter_table_fails(self):
        lines = REPORT_LONG.splitlines()
        out, skip = [], False
        for ln in lines:
            if ln.startswith("Table 2.1"):
                skip = True
                continue
            if skip and (ln.startswith("|") or not ln.strip()):
                continue
            skip = False
            out.append(ln)
        with self.assertRaisesRegex(ValueError, "missing a chapter table"):
            eq.validate("\n".join(out), PACKET)

    def test_scorecard_parsed_with_quarterly_title(self):
        rows = macro_journal.parse_scorecard(REPORT)
        self.assertEqual([r["id"] for r in rows], ["Q1", "Q2"])
        self.assertEqual(rows[0]["prob"], 60)
        self.assertEqual(rows[0]["horizon"], "1 quarter")
        self.assertEqual(rows[0]["spec"], "DGS10 >= 5.00 @2027-03-31")

    def test_rejects_missing_section(self):
        with self.assertRaises(ValueError) as ctx:
            eq.validate(REPORT_LONG.replace("## IV. Special topic: reserve adequacy", "## Topic"), PACKET)
        self.assertIn("missing sections", str(ctx.exception))

    def test_rejects_unknown_citation(self):
        with self.assertRaises(ValueError) as ctx:
            eq.validate(REPORT_LONG + "\nExtra claim [E99].\n", PACKET)
        self.assertIn("E99", str(ctx.exception))

    def test_rejects_missing_highlights_bullets(self):
        broken = REPORT_LONG.replace(
            "- Most people read Asia's currency moves as a dollar story; the evidence says "
            "buffer [M1][D1].\n- Second bullet with a number [E1].\n", "No bullets here.\n")
        with self.assertRaises(ValueError) as ctx:
            eq.validate(broken, PACKET)
        self.assertIn("Highlights", str(ctx.exception))


class EnglishQuarterlyTitleTest(unittest.TestCase):
    def test_extract_title(self):
        title, body = eq.extract_title("TITLE: Asia's currency stress is a buffer story\n\n## Highlights\n")
        self.assertEqual(title, "Asia's currency stress is a buffer story")
        self.assertTrue(body.startswith("## Highlights"))

    def test_missing_title_fails_validation(self):
        _title, body = eq.extract_title(REPORT_LONG)
        with self.assertRaisesRegex(ValueError, "title line"):
            eq.validate(body, PACKET)

    def test_render_report_falls_back_to_generic_title(self):
        out = eq.render_report([{"id": "D1", "kind": "data", "text": "x", "url": ""}],
                               "## Highlights\n- x [D1]\n", date(2026, 12, 31))
        self.assertIn("# 10+3 Regional Quarterly Report", out)


class EnglishQuarterlyRenderTest(unittest.TestCase):
    def test_report_head_is_english(self):
        out = eq.render_report(PACKET, REPORT, date(2026, 12, 31), appendix="| a | 1 |")
        self.assertTrue(out.startswith("# Asia's currency stress is a buffer story, not a dollar story"))
        self.assertNotIn("TITLE:", out)
        self.assertIn("> 10+3 Regional Quarterly Report · 2026Q4 · Reporting quarter: "
                      "2026-10-01 to 2026-12-31", out)
        self.assertIn("Automated research aid", out)
        self.assertIn("## Appendix: Key macroeconomic and financial indicators", out)
        self.assertIn("## Evidence index", out)
        self.assertIn("- [E1](", out)
        self.assertIn("A headline · BBC World · 2026-12-20", out)
        self.assertEqual(re.findall(r"[\u4e00-\u9fff]", out), [])


class EnglishQuarterlyNewsSamplingTest(unittest.TestCase):
    def test_news_sampled_across_quarter_weeks(self):
        from collections import Counter
        calls = []

        def fake_between(start, end, limit=1500, categories=None):
            calls.append((str(start)[:10], str(end)[:10]))
            end_d = date.fromisoformat(str(end)[:10])
            return [{"title": "Headline %s q%d" % (end, i), "source": "scmp",
                     "published": (end_d - timedelta(days=i)).isoformat() + "T08:00:00",
                     "link": "https://example.com/%d" % i, "region": "asia"}
                    for i in range(5)]

        def fake_material(items, decisions, **kw):
            return {"published": [], "regional": list(items)}

        with mock.patch("store.between", side_effect=fake_between), \
                mock.patch("render.amro_material", side_effect=fake_material):
            rows = eq.build_quarterly_news_evidence(date(2026, 12, 31), limit=90)
        self.assertEqual(len(calls), 14)
        self.assertEqual(set(Counter(r["date"][:7] for r in rows)),
                         {"2026-10", "2026-11", "2026-12"})
        self.assertEqual([r["id"] for r in rows], ["E%d" % i for i in range(1, len(rows) + 1)])
        self.assertEqual(rows[0]["source"], "South China Morning Post")
        self.assertEqual(rows, sorted(rows, key=lambda r: r["date"]))

    def test_off_topic_items_are_dropped(self):
        items = [
            {"title": "Vietnam inflation slows as the central bank holds rates",
             "source": "vnexpress", "region": "vn", "category": "macro_policy",
             "published": "2026-10-02T08:00:00", "link": "https://example.com/a",
             "summary": ""},
            {"title": "Announces the four animals that will feature on our next banknotes",
             "source": "boe", "region": "europe", "category": "official",
             "published": "2026-10-02T09:00:00", "link": "https://example.com/b",
             "summary": ""},
        ]

        def fake_between(start, end, limit=1500, categories=None):
            return list(items) if str(start)[:10] == "2026-10-01" else []

        with mock.patch("store.between", side_effect=fake_between):
            rows = eq.build_quarterly_news_evidence(date(2026, 12, 31), limit=90)
        self.assertTrue(any("Vietnam inflation" in r["title"] for r in rows))
        self.assertFalse(any("banknotes" in r["title"] for r in rows))


class EnglishQuarterlyGenerateTest(unittest.TestCase):
    def test_generate_passes_model_timeout_and_validates(self):
        calls = []

        def fake_chat(prompt, system=None, max_tokens=0, timeout=0, model=None):
            calls.append({"model": model, "max_tokens": max_tokens, "timeout": timeout})
            return REPORT_LONG

        out = eq.generate(PACKET, chat=fake_chat, model="group/steady", timeout=60)
        self.assertEqual(out.strip(), REPORT_LONG.strip())
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["model"], "group/steady")
        self.assertEqual(calls[0]["timeout"], 60)
        self.assertEqual(calls[0]["max_tokens"], 16000)


if __name__ == "__main__":
    unittest.main()
