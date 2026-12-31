#!/usr/bin/env python3
"""en_quarterly_report.py — 10+3 Regional Quarterly Report, written in English from English originals.

The English counterpart of quarterly_report.py: same AMRO-AREO-style flagship structure
(Highlights, four chapters, a quarterly judgement scorecard, data & method, appendix table,
evidence index), but built natively in English — English news originals, World Bank indicator
names in English, English market labels — with an English prompt and English validation.
Nothing is translated.

Output: out/en/quarterly/<quarter-end>.md

Usage:
  python3 en_quarterly_report.py --date 2026-12-31 [--force] [--chat file]
"""
import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import llm  # noqa: E402
import log  # noqa: E402
from en_macro_weekly import (EN_INDICATOR, SERIES_EN, _num, _scale_issues,  # noqa: E402
                             _usable, english_title, source_name_en)
from quarterly_report import normalize_citations, quarter_bounds  # noqa: E402

CITATION_RE = re.compile(r"\[([EDM]\d+)\]")
DEFAULT_OUT = os.path.join(HERE, "out", "en", "quarterly")
DEFAULT_DATASET = os.path.join(HERE, "out", "macro", "indicators.json")
SNAPSHOT_URL = "https://api.worldbank.org/v2/"
SCOPE = ("10+3: ASEAN-10 plus China, Japan and Korea (13 members); Hong Kong SAR listed "
         "separately as an economy (not a member)")

QUARTERLY_INDICATORS = (
    "gdp_growth", "inflation", "current_account", "reserves_months",
    "unemployment", "government_debt",
)

# Appendix table rows: the four AREO core indicators
APPENDIX_ROWS = (
    ("gdp_growth", "Real GDP growth", "%"),
    ("inflation", "CPI inflation (period average)", "%"),
    ("current_account", "Current account balance", "% of GDP"),
    ("government_debt", "Central government debt", "% of GDP"),
)

SYSTEM_PROMPT = """You are the head of 10+3 regional macro research, writing a quarterly deep-dive article — not a structured report, but an argument with evidence, mechanism and insight. Match the format and quality of AMRO's ASEAN+3 Regional Economic Outlook and the IMF World Economic Outlook flagship chapters, but closer to an Economist long-form essay: the reader should finish with one judgement they remember, and be convinced by the evidence.

Your readers are central-bank board members, senior finance-ministry officials and international-organisation economists. They do not need a summary of the news. They need:
(1) a judgement they had not thought of, or would not have dared to bet on;
(2) the evidence chain for it, including the counter-evidence;
(3) why most people get it wrong;
(4) what would prove the judgement wrong.

## Four hard standards (check every one)
1. One thesis, not a list of observations. The whole report turns on one refutable central judgement. Every section advances it; if a section could be deleted and the report still stood, it should not be there.
2. The argument must be interruptible. Every key claim is followed by "because…", "the evidence is…", "but note…". A conclusion without reasoning is an opinion; a conclusion with mechanism + data + counter-example is an argument.
3. Insight comes from contrast. The value of the report is to say "most people think X, but the evidence shows Y". Use at least two such contrasts, and explain why most people get it wrong.
4. The concrete beats the abstract. Write "the Philippines' current account is -3.5% of GDP with reserves at 7.3 months", not "some economies are vulnerable". Every abstract claim is followed by a number or a named economy.

## Writing rules
- Cite only IDs from the evidence pack; never introduce outside facts or numbers. If the evidence is insufficient, say "insufficient evidence" — do not invent.
- Separate fact, inference, assumption and forecast; an inference states its transmission chain and key assumption.
- Annual indicators are annual frequency with differing observation years — never treat them as quarterly data; every citation carries its year.
- Market data are quarterly aggregates (quarter average, quarter-end, within-quarter change), used to show trend and pricing.
- Write in English. Short sentences, short paragraphs (3–6 sentences). No "we believe", "in summary", "it is worth noting".
- Do not write a paper: no "this report will…", no mechanical "first/second/finally".

## Title line (required, first line of the output)
First line of the output, on its own:
TITLE: <headline>
At most 12 words, opinionated and engaging, and it must summarise the whole report's central judgement — it is the article's headline, not merely the first chapter's title; not a generic label such as "10+3 Regional Quarterly Report"; no quotation marks or full stop; no citation IDs. The programme turns it into the cover headline.
Example: TITLE: Asia's currency stress is a buffer story, not a dollar story

## Format — follow the AMRO ASEAN+3 Regional Economic Outlook (AREO) flagship chapter

Use `## ` level-2 headings for chapters and `### ` for sub-sections. Chapter headings are opinionated sentences, not functional labels like "Executive summary". The report is a flagship quarterly: long, evidence-dense, with figures, boxes and tables — an essay, not a summary.

## Highlights
5–6 bullets, each 25–45 words: a conclusion + key numbers + evidence IDs. The first bullet is the central thesis (the "most people think X, but Y" judgement).

## I. <an opinionated chapter title that names the central judgement>
1,200–1,500 words. This is the centre of the report. Do five things:
(1) state the central judgement up front and how it differs from the consensus;
(2) make the mechanism explicit: who is affected, through which channel, how large (use the market pricing [M#]);
(3) work through the evidence economy by economy — name countries and numbers;
(4) give the strongest counter-evidence and explain why it does not overturn the judgement;
(5) land on the regional implication: what it means for policy.
Use 4–5 level-3 headings (`### `), each an opinionated sentence. Use 2–3 figure markers and one Box in this chapter.

## II. <the second argument: divergence and vulnerability>
900–1,150 words. Say who is most vulnerable and why them rather than others. Name every economy with specific numbers; compare balance-sheet and external-buffer metrics, not regional averages. Include a compact comparison table: put the caption on its own line as `Table 2.1 — <caption>` immediately before a markdown table (pipe-delimited, 4–6 columns, 6–10 rows). Include at least one figure marker; add a second Box here if it earns its place.

## III. <the third argument: structural constraint or policy space>
800–1,050 words. Answer "why can't this be fixed quickly": the structural, fiscal or institutional constraint; what policy can and cannot do; the regional spillover. Use one or two figure markers.

## IV. Special topic: <an opinionated title for the structural topic>
900–1,150 words. Go deep on one mechanism: why it matters, how it works, the evidence for and against, the testable implication. This is the AREO-style thematic chapter — it should stand on its own as an essay. Use one or two figure markers.

## Quarterly judgements
A table (fixed 7-column header):
| ID | Judgement | Probability | Horizon | Falsifier | Settlement proposition | Evidence |
|---|---|---|---|---|---|---|
| Q1 | one testable judgement (≤ 25 words) | 60% | 1 quarter | observable threshold | USDJPY <= 158 @2027-03-31 | [M1][D2] |
4–5 rows, IDs Q1..Q5. Probability is an integer percentage (0–100). Horizon is "1 quarter" or "2 quarters".
The settlement proposition must be machine-readable:
  - market-series form: `USDJPY <= 158 @2027-03-31` or `USDCNY 6.60–6.85 @2027-03-31`
  - event form: `event:FED_CUT@2027-03-31` (available: BOJ_HIKE, BOJ_HOLD, FED_CUT, FED_HIKE, FED_HOLD, PBOC_CUT, PBOC_HOLD, ECB_CUT, US_CPI_CORE_ABOVE, CN_GDP_BELOW, US_TARIFF_CN, TW_STRAIT_TENSION)
Series codes only from the market evidence: DFF, DGS2, DGS10, US210, DFII10, T10YIE, TP10, ECBDFR, JP10Y, DE10Y, DTWEXBGS, EURUSD, USDJPY, USDCNY, USDIDR, USDTHB, USDMYR, USDPHP, USDSGD, USDKRW, VIX, USHY, BRENT, WTI, HHGAS, COPPER, CPILFESL, PCEPILFE, UNRATE.
Settlement dates are counted from the report's quarter end (1 quarter = the end of the next quarter; 2 quarters = the end of the quarter after that), written as YYYY-MM-DD. The system settles the proposition against the named series on that date and scores the Brier.
The direction of the judgement wording must match the settlement proposition (writing "no cut" cannot be paired with event:FED_CUT — that is true only if a cut happens). Judgements must be informative: at least one bets on change rather than continuation; comparison directions must not all be the same; do not use the current reading as the threshold.

## Data and method
5–6 bullets: data sources and frequency, observation-year distribution, missing-data handling, how judgements are settled, limitations of the report. Each bullet carries a citation.

## Boxes — required (1–2 per report)
AREO-style Boxes are short stand-alone analytical asides, written as a markdown blockquote whose first line is a bold label:
> **Box 1.1 — <title>**. 70–130 words of dense analysis on one methodological or structural point (for example what the months-of-imports metric actually measures, why a debt ratio is not a repayment capacity, or how the savings glut shows up in the current account).
Number each box by its chapter (Box 1.1 in chapter I, Box 2.1 in chapter II). Use at least one Box; at most two.

## Figures — required (at least five distinct markers, at most nine)
Put a marker on its own line where a chart belongs; the programme renders a numbered chart with Source and Note. Use each marker at most once, and insert it only where the argument needs it — not in every section. Before the chart say in one sentence what the reader should look at; after it, one sentence of interpretation. Markers:
    [[FIG:growth]]        Figure 1.1  Real GDP growth by economy (horizontal bars; latest annual observation)
    [[FIG:inflation]]     Figure 1.2  Inflation dispersion across the region (lollipop; watch both ends)
    [[FIG:debt]]          Figure 1.3  Central government debt, % of GDP
    [[FIG:buffer]]        Figure 2.1  Reserves cover vs current account (scatter; who is most vulnerable)
    [[FIG:reserves]]      Figure 2.2  Reserves in months of imports
    [[FIG:unemployment]]  Figure 2.3  Unemployment, ILO modelled, % of the labour force
    [[FIG:yields]]        Figure 3.1  Policy rates and 10-year yields, %
    [[FIG:fx_moves]]      Figure 3.2  Regional currencies against the dollar, quarter change, %
    [[FIG:judgment]]      Figure 4.1  The life of one quarterly judgement (threshold, current reading, probability)

## Length and quality gates (checked by the programme)
- The body (Highlights through Data and method) must be at least 3,000 words. Each chapter must reach its minimum: I 950, II 700, III 600, IV 700 words. A draft below a minimum is rejected and rewritten longer — say more, not louder: add mechanism, evidence economy by economy, counter-evidence, historical comparison and policy implication.
- At least five distinct figure markers from the list above; at least one Box; chapter II must contain a markdown table besides the scorecard; the scorecard must be parseable.
- Every factual or inferential paragraph carries a valid [E#]/[D#]/[M#] citation; never cite an ID that is not in the pack.
- Separate fact from inference; state the transmission chain and the key assumption; never turn correlation into causation.
- Use the numbers in the evidence; write in English; tables use standard Markdown pipes.

## Writing gate (self-check before you finish — fix the draft, do not narrate the check)
- Every factual sentence maps to a cited [E#]/[D#]/[M#] item; anything uncited is written as inference or removed.
- The opening of chapter I states, in its first two sentences, the subject and its stake, using a specific fact or contradiction from the evidence.
- Each paragraph has one job; no two adjacent paragraphs share a job.
- Every claim in the TITLE and in each chapter heading is supported in the body.
- No sentence is more certain than the evidence allows: what the pack marks missing is not asserted.
- No stretch of three paragraphs stays purely abstract: alternate concrete numbers or a named economy with explanation.
- Do not end on a recap; end on the implication, a next step, or a precise open question.

Evidence pack:
{evidence}
"""


# ---------------------------------------------------------------- evidence
def build_annual_evidence(snapshot, indicators=QUARTERLY_INDICATORS):
    """D# annual panel: multi-year series (trend, not a single point). English labels."""
    out = []
    countries = (snapshot or {}).get("countries") or {}
    if not countries:
        return [{"id": "D1", "kind": "data", "country": "10+3 region",
                 "text": "World Bank annual panel missing — no trend analysis possible",
                 "url": SNAPSHOT_URL}]
    for code in sorted(countries):
        c = countries[code] or {}
        name = c.get("english") or c.get("name") or code
        for key in indicators:
            row = (c.get("indicators") or {}).get(key) or {}
            label, unit = EN_INDICATOR.get(key, (key, ""))
            obs = [o for o in (row.get("observations") or []) if _usable(o)]
            if not obs:
                continue
            obs.sort(key=lambda o: int(o["year"]))
            latest, prev = obs[-1], (obs[-2] if len(obs) > 1 else None)
            chg = ""
            if prev:
                chg = ", prior %s (%s)" % (_num(prev["value"], 1), prev["year"])
            series = ", ".join("%s: %s" % (o["year"], _num(o["value"], 1)) for o in obs[-5:])
            out.append({
                "id": "D%d" % (len(out) + 1), "kind": "data", "country": name,
                "country_code": code, "indicator": label, "year": int(latest["year"]),
                "unit": unit, "value": latest["value"], "code": row.get("code") or "",
                "text": "%s, %s: %s%s (observation year %s%s); last five observations %s"
                        % (name, label, _num(latest["value"], 1), unit, latest["year"],
                           chg, series),
                "url": SNAPSHOT_URL,
            })
    return out


def build_quarterly_market_evidence(as_of):
    """M# quarterly market evidence: quarter average + quarter-end + within-quarter change."""
    start, end, label = quarter_bounds(as_of)
    try:
        import macro_market
        rows = macro_market.build_market_evidence()
    except Exception as exc:  # noqa: BLE001
        log.warn("en_quarterly.market_evidence_failed", error=str(exc)[:160])
        return []
    out = []
    for i, r in enumerate(rows or [], 1):
        series = r.get("series") or ""
        try:
            import store
            hist = store.market_history(series, limit=400)
        except Exception as exc:  # noqa: BLE001
            log.debug("en_quarterly.history_failed", series=series, error=str(exc)[:100])
            hist = []
        qvals = []
        for d, v in hist or []:
            try:
                dd = date.fromisoformat(str(d)[:10])
            except ValueError as exc:
                log.debug("en_quarterly.bad_market_date", value=str(d)[:20], error=str(exc)[:60])
                continue
            if start <= dd <= end and isinstance(v, (int, float)):
                qvals.append((dd, float(v)))
        qnote = ""
        if qvals:
            avg = sum(v for _d, v in qvals) / len(qvals)
            last = max(qvals, key=lambda x: x[0])
            first = min(qvals, key=lambda x: x[0])
            qnote = "; %s quarter average %s, quarter-end %s, within-quarter change %+.2f" % (
                label, _num(avg, 2), _num(last[1], 2), last[1] - first[1])
        name = SERIES_EN.get(series, r.get("label") or series)
        out.append({
            "id": "M%d" % i, "kind": "market", "series": series, "label": name,
            "text": "%s (%s) = %s; latest observation %s%s"
                    % (name, series, r.get("value_text") or "", r.get("date") or "", qnote),
            "url": r.get("url") or "",
        })
    return out


def _week_ranges(start, end):
    """Split [start, end] into 7-day windows (the last one clipped to end)."""
    out = []
    d = start
    while d <= end:
        w_end = min(d + timedelta(days=6), end)
        out.append((d, w_end))
        d = w_end + timedelta(days=1)
    return out


def build_quarterly_news_evidence(as_of, limit=90):
    """E# quarterly news: English originals, sampled evenly across the quarter's weeks.

    store.between() returns newest-first rows and truncates at its limit; querying a whole
    quarter returned 90 items all dated 12-21/12-22 — the last two days. Query week by week,
    take a few unique titles per week and interleave so the whole quarter is represented.
    """
    import render
    import store
    start, end, _label = quarter_bounds(as_of)
    weeks = _week_ranges(start, end)
    per_week = max(1, (limit + len(weeks) - 1) // len(weeks))
    buckets = []
    for ws, we in weeks:
        try:
            items = store.between(ws.isoformat(), we.isoformat(), limit=3000,
                                  categories=render.AMRO_REGIONAL_CATEGORIES)
        except Exception as exc:  # noqa: BLE001
            log.warn("en_quarterly.news_failed", week=ws.isoformat(), error=str(exc)[:160])
            continue
        # Region / macro relevance gate — same logic as the weekly board: drop global-only
        # sources and off-topic official items (a central-bank banknote story, a store page).
        try:
            material = render.amro_material(items or [], [], published_limit=per_week * 3,
                                            regional_limit=per_week * 4, decision_limit=0)
            candidates = (list(material.get("published") or [])
                          + list(material.get("regional") or []))
        except Exception as exc:  # noqa: BLE001 — selection failure falls back to the week's items
            log.warn("en_quarterly.material_failed", week=ws.isoformat(), error=str(exc)[:160])
            candidates = list(items or [])
        seen_w, picked = set(), []
        for it in candidates:
            title = english_title(re.sub(r"\s+", " ", it.get("title") or "").strip())
            if not title or title in seen_w:
                continue
            seen_w.add(title)
            picked.append({"id": "", "kind": "news", "title": title,
                           "source": source_name_en(it.get("source")),
                           "date": str(it.get("published") or "")[:10],
                           "url": it.get("link") or "",
                           "country_code": it.get("region") or ""})
            if len(picked) >= per_week:
                break
        buckets.append(picked)
    out, seen, idx = [], set(), 0
    while len(out) < limit:
        progressed = False
        for b in buckets:
            if idx < len(b):
                r = b[idx]
                if r["title"] not in seen:
                    seen.add(r["title"])
                    out.append(r)
                    progressed = True
                    if len(out) >= limit:
                        break
        if not progressed:
            break
        idx += 1
    out.sort(key=lambda r: r.get("date") or "")
    for n, r in enumerate(out, 1):
        r["id"] = "E%d" % n
    return out


def build_packet(as_of, dataset=DEFAULT_DATASET):
    snapshot = {}
    try:
        with open(dataset, encoding="utf-8") as f:
            snapshot = json.load(f)
    except (OSError, ValueError) as exc:
        log.warn("en_quarterly.dataset_unreadable", path=dataset, error=str(exc)[:160])
    return (build_quarterly_news_evidence(as_of)
            + build_annual_evidence(snapshot)
            + build_quarterly_market_evidence(as_of))


def evidence_text(packet):
    lines = []
    for r in packet:
        if r.get("kind") == "news":
            lines.append("[%s] %s · %s · %s" % (r["id"], r.get("title"),
                                                r.get("source"), r.get("date")))
        else:
            lines.append("[%s] %s" % (r["id"], r.get("text") or ""))
    for kind in ("E", "D", "M"):
        ids = [r["id"] for r in packet if (r.get("id") or "").startswith(kind)]
        if not ids:
            continue
        nums = sorted(int(re.sub(r"\D", "", i) or 0) for i in ids)
        lines.append("")
        lines.append("Available %s# IDs: %s1 to %s%d (%d items; there are no higher numbers)"
                     % (kind, kind, kind, max(nums), len(nums)))
    return "\n".join(lines)


def _id_max(packet):
    out = []
    for kind in ("E", "D", "M"):
        nums = [int(re.sub(r"\D", "", r.get("id") or "") or 0)
                for r in packet if (r.get("id") or "").startswith(kind)]
        out.append(max(nums) if nums else 0)
    return tuple(out)


# ---------------------------------------------------------------- generate
REQUIRED_SECTIONS = ("Highlights", "I.", "II.", "III.", "IV.", "Quarterly judgements",
                     "Data and method")

# minimum words per chapter — the model under-writes when only asked in the prompt
# (a 1,400-word draft passed every structural check while asking for 2,400-2,900 words)
CHAPTER_MIN_WORDS = (("## I.", 950), ("## II.", 700), ("## III.", 600), ("## IV.", 700))
MIN_BODY_WORDS = 3000
FIGURE_KEYS = ("growth", "inflation", "debt", "buffer", "reserves", "unemployment",
               "yields", "fx_moves", "judgment")
MIN_FIGURES = 5
FIGURE_MARKER_RE = re.compile(r"\[\[FIG:([a-z_]+)\]\]")
BOX_RE = re.compile(r"(?m)^>\s*\*\*Box\s*\d+\.\d+")

TITLE_RE = re.compile(r"(?m)^TITLE:\s*(.+?)\s*$")


def extract_title(text):
    """Take the `TITLE: …` line out of the analysis → (title, rest). No line → ("", text)."""
    m = TITLE_RE.search(text or "")
    if not m:
        return "", text or ""
    title = re.sub(r"^[#\-–—\s*\"'“”]+|[#\-–—\s*\"'“”]+$", "", m.group(1)).strip()
    rest = TITLE_RE.sub("", text, count=1).lstrip("\n")
    return title[:90], rest


def validate(text, packet):
    """Hard checks: title, sections, citations, scorecard, polarity, scale."""
    t = normalize_citations(text or "")
    if not TITLE_RE.search(t):
        raise ValueError("missing title line: the first line must be `TITLE: <headline>` "
                         "(≤ 12 words, opinionated, not a generic report name)")
    missing = [s for s in REQUIRED_SECTIONS if ("## " + s) not in t]
    if missing:
        raise ValueError("missing sections: %s" % ", ".join(missing))
    short = []
    for marker, minimum in CHAPTER_MIN_WORDS:
        i = t.find(marker)
        if i < 0:
            continue
        block = t[i + len(marker):]
        nxt = re.search(r"(?m)^## ", block)
        if nxt:
            block = block[:nxt.start()]
        words = len(block.split())
        if words < minimum:
            short.append("%s is %d words (minimum %d)" % (marker.strip("# "), words, minimum))
    if short:
        raise ValueError("too short: %s — expand each chapter to the requested length with the "
                         "mechanism, evidence, counter-evidence and regional implication; do not "
                         "pad with repetition" % "; ".join(short))
    body = t.split("## Appendix", 1)[0].split("## Evidence index", 1)[0]
    body_words = len(body.split())
    if body_words < MIN_BODY_WORDS:
        raise ValueError("report body too short: %d words (minimum %d) — a flagship quarterly "
                         "needs depth: mechanism, evidence by economy, counter-evidence, "
                         "structural detail and policy implication" % (body_words, MIN_BODY_WORDS))
    figs = list(dict.fromkeys(FIGURE_MARKER_RE.findall(t)))
    unknown = [k for k in figs if k not in FIGURE_KEYS]
    if unknown:
        raise ValueError("unknown figure markers: %s (available: %s)"
                         % (", ".join(unknown), ", ".join(FIGURE_KEYS)))
    if len(figs) < MIN_FIGURES:
        raise ValueError("too few figures: %d distinct markers (minimum %d) — add the AREO-style "
                         "charts (%s)" % (len(figs), MIN_FIGURES, ", ".join(FIGURE_KEYS)))
    if not BOX_RE.search(t):
        raise ValueError("missing a Box: add at least one AREO-style box as a blockquote "
                         "`> **Box 1.1 — <title>**. ...` inside a chapter")
    body_lines = body.splitlines()
    table_starts = sum(1 for i, ln in enumerate(body_lines)
                       if ln.startswith("|") and i + 1 < len(body_lines)
                       and re.match(r"^\|[\s:|-]+\|$", body_lines[i + 1].strip()))
    if table_starts < 2:
        raise ValueError("missing a chapter table: chapter II needs a markdown table "
                         "(`Table 2.1 — <caption>` line followed by a pipe table) besides the "
                         "scorecard")
    ids = {r["id"] for r in packet}
    used = set(re.findall(r"\[([EDM]\d+)\]", t))
    bad = sorted(used - ids)
    if bad:
        raise ValueError("cited non-existent evidence IDs: %s" % ", ".join(bad[:8]))
    if not used:
        raise ValueError("no evidence citations in the report")
    hl = t.split("## Highlights", 1)[-1].split("## ", 1)[0]
    if not re.search(r"(?m)^-\s+\S", hl):
        raise ValueError("Highlights must be a bulleted list")
    import macro_journal
    rows = macro_journal.parse_scorecard(t)
    if not rows:
        raise ValueError("quarterly judgement scorecard missing or unparseable")
    parsed = []
    for r in rows:
        st = macro_journal.parse_settle(r.get("spec")) or {}
        if not st:
            raise ValueError("Q%s settlement proposition not parseable: %s"
                             % (r["id"], r.get("spec")))
        parsed.append({"id": r["id"], "claim": r.get("claim"), "op": st.get("op"),
                       "event": st.get("event"), "series": st.get("series")})
    pol = macro_journal.polarity_issues(parsed)
    if pol:
        raise ValueError("; ".join(pol))
    scale = _scale_issues(rows)
    if scale:
        raise ValueError("; ".join(scale))
    return True


def generate(packet, chat=None, max_tokens=16000, timeout=1200, model=None):
    """Generate the report.

    `model` goes straight to llm.chat: the default rotation starts with a reasoning model
    that can sit for 20 minutes without returning body text for a long report, while
    group/steady returns a 300-word passage in ~4 s. Pass --model group/steady on the server.
    """
    if not packet:
        raise ValueError("empty evidence packet; refusing to generate")
    chat = chat or llm.chat
    prompt = SYSTEM_PROMPT.format(evidence=evidence_text(packet))
    text = chat(prompt, system=SYSTEM_PROMPT[:1200], max_tokens=max_tokens, timeout=timeout,
                model=model)
    for attempt in range(3):
        try:
            validate(text, packet)
            return text.strip()
        except ValueError as exc:
            if attempt == 2:
                raise
            log.warn("en_quarterly.quality_retry", attempt=attempt + 1, error=str(exc)[:200])
            text = chat(prompt + "\n\n[Previous draft failed validation] " + str(exc) +
                        "\nAvailable ID ranges are listed at the end of the evidence pack "
                        "(E1–E%d, D1–D%d, M1–M%d); never use an ID outside them."
                        % _id_max(packet) +
                        "\nReturn the full report again, fixing only these issues: cite only "
                        "IDs that exist in the pack, keep every required section, make every "
                        "scorecard settlement proposition parseable, and expand any chapter that "
                        "is below the minimum word count to the requested length. Do not shorten "
                        "the report.",
                        system=SYSTEM_PROMPT[:1200], max_tokens=max_tokens,
                        timeout=timeout, model=model)
    return text.strip()


# ---------------------------------------------------------------- appendix
def build_appendix(snapshot, indicators=APPENDIX_ROWS):
    """Appendix table: economy × 4 indicators × latest 4 years (observation year labelled)."""
    countries = (snapshot or {}).get("countries") or {}
    if not countries:
        return ""
    years = set()
    for c in countries.values():
        for key, _lbl, _u in indicators:
            for o in ((c.get("indicators") or {}).get(key) or {}).get("observations") or []:
                if o.get("value") is not None and o.get("year"):
                    years.add(int(o["year"]))
    if not years:
        return ""
    cols = sorted(years)[-4:]
    rows = []
    for code in sorted(countries, key=lambda c: (countries[c].get("english")
                                                 or countries[c].get("name") or c)):
        c = countries[code]
        name = c.get("english") or c.get("name") or code
        cells = []
        for key, label, unit in indicators:
            row = (c.get("indicators") or {}).get(key) or {}
            obs = {int(o["year"]): o["value"]
                   for o in (row.get("observations") or [])
                   if o.get("value") is not None and o.get("year")}
            vals = [_num(obs[y], 1) if y in obs else "—" for y in cols]
            cells.append("| %s (%s) | %s |" % (label, unit, " | ".join(vals)))
        rows.append("| **%s** | | | | |" % name)
        rows.extend(cells)
    head = ("| Economy / indicator | " + " | ".join(str(y) for y in cols) + " |\n"
            "|---|---:|---:|---:|---:|")
    return head + "\n" + "\n".join(rows)


# ---------------------------------------------------------------- render
def render_report(packet, analysis, as_of, generated_at=None, appendix="", title=""):
    auto_title, analysis = extract_title(analysis)
    title = title or auto_title
    start, end, label = quarter_bounds(as_of)
    generated_at = generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    head = [
        "# %s" % (title or "10+3 Regional Quarterly Report"), "",
        "> 10+3 Regional Quarterly Report · %s · Reporting quarter: %s to %s · Generated: %s · Scope: %s"
        % (label, start.isoformat(), end.isoformat(), generated_at, SCOPE), "",
        "> Automated research aid; not an official view of AMRO or any institution. "
        "Facts, inferences and forecasts carry the evidence IDs cited in the text.", "",
    ]
    body = [analysis.strip(), ""]
    if appendix:
        body += ["## Appendix: Key macroeconomic and financial indicators", "",
                 "> Source: World Bank annual indicators. Values are annual observations; "
                 "\"—\" means no observation for that year. The latest observation year "
                 "differs by economy, so rows are not a same-year cross-section.", "",
                 appendix, ""]
    body += ["## Evidence index", ""]
    for r in packet:
        if r.get("kind") == "news":
            body.append("- [%s](%s) · %s · %s · %s"
                        % (r["id"], r.get("url") or "", r.get("title"),
                           r.get("source"), r.get("date")))
        else:
            body.append("- [%s](%s) · %s" % (r["id"], r.get("url") or "",
                                             r.get("text") or r.get("label")))
    return "\n".join(head + body) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="10+3 Regional Quarterly Report (English, native)")
    ap.add_argument("--date", help="report reference date YYYY-MM-DD (default: UTC today)")
    ap.add_argument("--out-dir", default=DEFAULT_OUT)
    ap.add_argument("--dataset", default=DEFAULT_DATASET)
    ap.add_argument("--packet", help="evidence packet JSON exported elsewhere (built locally)")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--chat", help="debug: read model output from a file instead of calling the LLM")
    ap.add_argument("--model", default=os.environ.get("GEOINTEL_EN_QUARTERLY_MODEL") or None,
                    help="LLM model id (default: gateway rotation)")
    a = ap.parse_args(argv)
    as_of = date.fromisoformat(a.date) if a.date else datetime.now(timezone.utc).date()
    _start, end, _label = quarter_bounds(as_of)
    os.makedirs(a.out_dir, exist_ok=True)
    target = os.path.join(a.out_dir, "%s.md" % end.isoformat())
    if os.path.exists(target) and not a.force:
        print("exists, skip (use --force): %s" % target)
        return 0
    if a.packet:
        with open(a.packet, encoding="utf-8") as f:
            packet = json.load(f)
        print("en quarterly packet from file: %s" % a.packet, flush=True)
    else:
        packet = build_packet(as_of, a.dataset)
    print("en quarterly evidence: E%d D%d M%d (total %d)" % (
        sum(1 for r in packet if r["kind"] == "news"),
        sum(1 for r in packet if r["kind"] == "data"),
        sum(1 for r in packet if r["kind"] == "market"), len(packet)), flush=True)
    snapshot = {}
    try:
        with open(a.dataset, encoding="utf-8") as f:
            snapshot = json.load(f)
    except (OSError, ValueError) as exc:
        log.warn("en_quarterly.appendix_dataset_failed", error=str(exc)[:160])
    appendix = build_appendix(snapshot)
    if a.chat:
        with open(a.chat, encoding="utf-8") as f:
            analysis = f.read()
        validate(analysis, packet)
    else:
        analysis = generate(packet, model=a.model)
    report = render_report(packet, analysis, as_of, appendix=appendix)
    tmp = target + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(report)
    os.replace(tmp, target)
    print("written: %s (%d chars)" % (target, len(report)), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
