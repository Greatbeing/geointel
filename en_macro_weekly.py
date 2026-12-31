#!/usr/bin/env python3
"""en_macro_weekly.py — 10+3 weekly macro research, written in English from English originals.

English-first, no translation layer: the evidence pack is built from the original English
titles/summaries of collected items (99% of the feed), World Bank indicator names in English,
and market series with English labels. Output: out/en/macro-weekly/<date>.md

Usage:
  python3 en_macro_weekly.py --date 2026-12-27 [--force] [--days 7]
"""
import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone

import log
import llm

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "out", "en", "macro-weekly")
DATA_PATH = os.path.join(HERE, "out", "macro", "indicators.json")
CITATION_RE = re.compile(r"\[([EDM]\d+)\]")

REPORT_INDICATORS = ("gdp_growth", "inflation", "current_account", "reserves_months",
                     "unemployment", "government_debt")
EN_INDICATOR = {
    "gdp_growth": ("Real GDP growth", "%"),
    "inflation": ("CPI inflation", "%"),
    "current_account": ("Current account balance", "% of GDP"),
    "reserves_months": ("Reserves (months of imports)", "months"),
    "unemployment": ("Unemployment, ILO modelled", "%"),
    "government_debt": ("Central government debt", "% of GDP"),
}
SERIES_EN = {
    "DFF": "Fed funds rate", "DGS2": "US 2y Treasury", "DGS10": "US 10y Treasury",
    "US210": "US 2s10s spread", "USDCNY": "USD/CNY", "EURUSD": "EUR/USD",
    "USDJPY": "USD/JPY", "DTWEXBGS": "Broad dollar index", "CPILFESL": "Core CPI index",
    "PCEPILFE": "Core PCE index", "ECBDFR": "ECB deposit rate", "BRENT": "Brent crude",
    "WTI": "WTI crude", "HHGAS": "Henry Hub gas", "USHY": "US high-yield spread",
    "VIX": "VIX", "DE10Y": "Germany 10y Bund", "JP10Y": "Japan 10y JGB",
    "COPPER": "Copper", "T10YIE": "10y breakeven inflation", "DFII10": "10y TIPS real yield",
    "TP10": "10y term premium", "UNRATE": "US unemployment rate",
    "USDIDR": "USD/IDR", "USDTHB": "USD/THB", "USDMYR": "USD/MYR", "USDPHP": "USD/PHP",
    "USDSGD": "USD/SGD", "USDKRW": "USD/KRW",
}
SCOPE = ("10+3: ASEAN-10 plus China, Japan and Korea (13 members); Hong Kong SAR listed "
         "separately as an economy (not a member)")

SYSTEM_PROMPT = (
    "You are the head of 10+3 regional macro and financial stability research. You write "
    "evidence-grounded research in English for senior economists at central banks and finance "
    "ministries. Use only the supplied evidence pack; never add outside facts, numbers, "
    "ratings or forecasts. Distinguish material fact from analytical inference; write the "
    "transmission chain and the key assumption. Cite with the bracketed IDs given."
)

REPORT_PROMPT = """You are the head of 10+3 regional macro and financial stability research, writing a weekly research note benchmarked against AMRO's ASEAN+3 Regional Economic Outlook, the IMF Regional Economic Outlook and the BIS Quarterly Review.

Your readers are senior economists at regional central banks and finance ministries. They want: (1) one clear, falsifiable central judgement; (2) how the evidence supports it; (3) what would make it wrong; (4) what to watch next week to confirm or overturn it. Do not write a news round-up or a data list.

The evidence pack has three kinds of numbered citations: [E#] this week's news and official releases (English originals); [D#] World Bank annual indicators (annual frequency; the latest observation year differs by economy — never use them as weekly data); [M#] market pricing (rates and spreads in bp; FX, volatility and commodities in %; each with its observation date; monthly series carry YoY or MoM). Cite only IDs that exist in the pack.

Output exactly the following Markdown structure (do NOT write a report title or an evidence index — the programme adds them):

## This week's thesis
Line 1: **short headline** — bold, at most 10 words, a judgement with an edge, no full stop, no citation numbers. It must work as a stand-alone headline.
Line 2, a new paragraph: the expansion (at most 45 words, with citations) — the key numbers and facts that support the headline.
Then output the judgement scorecard table with this exact 7-column header (order fixed):
| ID | Judgement | Probability | Horizon | Falsifier | Settlement proposition | Evidence |
|---|---|---|---|---|---|---|
| J1 | one testable judgement (≤ 25 words) | 65% | 1 month | an observable, verifiable threshold or condition | USDJPY <= 158 @2027-01-20 | [M#][E#] |
Rules: IDs J1, J2… (3–4 rows).
- "Probability" is an integer percentage (0–100) — your probability that the judgement holds. Give a number, not high/medium/low.
- "Falsifier" must be observable (a market level, a policy action, the direction of a data release) — not "needs monitoring".
- "Settlement proposition" must be machine-readable: `SERIES op THRESHOLD @YYYY-MM-DD` (op in >=, <=, >, <) or a range `SERIES low–high @YYYY-MM-DD`. SERIES codes only from this week's market snapshot (DFF, DGS2, DGS10, US210, DFII10, T10YIE, TP10, ECBDFR, JP10Y, DE10Y, DTWEXBGS, EURUSD, USDJPY, USDCNY, USDIDR, USDTHB, USDMYR, USDPHP, USDSGD, USDKRW, VIX, USHY, BRENT, WTI, HHGAS, COPPER, CPILFESL, PCEPILFE, UNRATE). The settlement date is counted from the report's end date (1 week = +7 days, 1 month = +30 days, 1 quarter = +90 days). The system settles the proposition against the market series on that date and scores the Brier. Every row must carry a parseable settlement proposition (never "—"); if a judgement cannot be written as one series, pick another testable judgement.
- Policy-action judgements (rate decisions, tariffs, Taiwan Strait) use the event form `event:NAME@YYYY-MM-DD` with NAME one of: BOJ_HIKE, BOJ_HOLD, FED_CUT, FED_HIKE, FED_HOLD, PBOC_CUT, PBOC_HOLD, ECB_CUT, US_CPI_CORE_ABOVE, CN_GDP_BELOW, US_TARIFF_CN, TW_STRAIT_TENSION; add a threshold where needed: `event:US_CPI_CORE_ABOVE>=3.0@2027-01-20`.
- The wording's direction must match the proposition (do not pair "no cut" with event:FED_CUT — that is true only if a cut happens). Write negative judgements in positive form or use a market-series proposition.
- Keep the evidence IDs at the end of each row.

## Core judgements this week
3–4 numbered items (`1. …`). Each starts with **Fact**: … (with citations), then **Inference**: … (with citations). This is the most important section: give a direction, use the numbers in the evidence, and state the implication for the region.

## Transmission and macro implications
2–4 numbered items, each in exactly this shape: `1. **Shock: … → Variable: … → Economy/region impact: … → Observable consequence: …**. Framework: …; Key assumption: … [ID]`. Prefer the real market pricing in the evidence ([M#]) to calibrate direction and size; if the material is insufficient write "insufficient material" — do not invent.

## Risk scenarios and falsifiers
First a scenario probability table (three rows must sum to 100%; header fixed):
| Scenario | Probability | Trigger | Regional impact | Evidence |
|---|---|---|---|---|
| Base | 55% | … | … | [M#][E#] |
| Upside | 20% | … | … | … |
| Downside | 25% | … | … | … |
Then 3–5 bullets: which observation would overturn or strengthen which numbered judgement (J1…), with a checkable threshold or event (use the [M#] current level as the reference).

## Next week's watchlist
5–8 bullets starting with "- ": **Indicator/event**: the direction to watch, the current reference value (if any), why it matters, and which judgement it maps to (J1…) [ID]. Data that is out but thin (headline only) is also listed and marked for verification.

## Data notes and limitations
3–5 bullets, each with a citation: data frequency and latest observation year; observation years differ across economies; missing or unavailable observations; market series observation dates differ; coverage limits of the information; this report is not an official view. Each bullet carries a citation.

Hard constraints:
- every factual or inferential paragraph contains at least one valid [E#]/[D#]/[M#] citation; never cite an ID that is not in the pack; do not repeat the collection instructions.
- separate fact from inference; write the transmission chain and the key assumption; never turn correlation into causation.
- use numbers from the evidence; state the judgement directly, no filler.
- write in English; tables use standard Markdown pipes.
- every scorecard row's "Settlement proposition" column must be a parseable expression (the system settles it automatically).
- judgements must be informative: at least one bets on change rather than continuation (its threshold beyond the current reading); comparison directions must not all be the same; do not use the current reading as the threshold.

Writing gate — check the draft against these before you finish (fix it; do not narrate the check):
- Every factual sentence maps to a cited [E#]/[D#]/[M#] item; anything uncited is written as inference or removed.
- The headline and its expansion, in the first two sentences, name the subject and why it matters.
- Each paragraph has one job; no two adjacent paragraphs do the same job.
- Every claim in the headline is supported in the body.
- No sentence is more certain than the evidence allows: what the pack leaves unknown is not asserted.
- No stretch of three paragraphs stays purely abstract: alternate a concrete number or a named economy with explanation.
- Do not end on a recap; end on the next step, the implication, or a precise open question.

Evidence pack:
{evidence}
"""


def _usable(o):
    if not isinstance(o, dict) or o.get("value") is None:
        return False
    try:
        y, v = int(o.get("year")), float(o.get("value"))
    except (TypeError, ValueError) as exc:
        log.debug("en_weekly.bad_observation", error=str(exc)[:80])
        return False
    return 1900 <= y <= 2200 and v == v


def _num(v, digits=1):
    try:
        return ("%." + str(digits) + "f") % float(v)
    except (TypeError, ValueError) as exc:
        log.debug("en_weekly.bad_number", value=repr(v), error=str(exc)[:80])
        return str(v)


def build_data_evidence(snapshot):
    """D# — World Bank annual indicators, English labels, explicit gaps."""
    out = []
    countries = (snapshot or {}).get("countries") or {}
    definitions = (snapshot or {}).get("indicators") or {}
    if not countries:
        return [{"id": "D1", "kind": "data",
                 "text": "World Bank annual snapshot missing — no trend analysis possible",
                 "url": "https://api.worldbank.org/v2/"}]
    for code in sorted(countries):
        c = countries[code] or {}
        name = c.get("english") or c.get("name") or code
        for key in REPORT_INDICATORS:
            row = (c.get("indicators") or {}).get(key) or {}
            spec = definitions.get(key) or {}
            label, unit = EN_INDICATOR.get(key, (spec.get("label") or key, spec.get("unit") or ""))
            obs = [o for o in (row.get("observations") or []) if _usable(o)]
            obs.sort(key=lambda o: int(o["year"]))
            icode = row.get("code") or spec.get("code") or ""
            url = (row.get("source_url") or
                   ("https://api.worldbank.org/v2/country/%s/indicator/%s?format=json"
                    % (code, icode) if icode else "https://api.worldbank.org/v2/"))
            if not obs:
                out.append({"id": "D%d" % (len(out) + 1), "kind": "data", "url": url,
                            "text": "%s — %s: no usable observation (status %s); World Bank "
                                    "annual indicator" % (name, label,
                                                          row.get("status") or "no-data")})
                continue
            latest = obs[-1]
            prev = obs[-2] if len(obs) > 1 else None
            chg = ""
            if prev:
                chg = "; prior %s (%s)" % (_num(prev["value"], spec.get("digits", 1)),
                                           prev["year"])
            series = ", ".join("%s: %s" % (o["year"], _num(o["value"], spec.get("digits", 1)))
                               for o in obs[-5:])
            out.append({"id": "D%d" % (len(out) + 1), "kind": "data", "url": url,
                        "text": "%s — %s: %s%s (observation year %s%s); last five observations "
                                "%s; World Bank annual indicator"
                                % (name, label, _num(latest["value"], spec.get("digits", 1)),
                                   unit, latest["year"], chg, series)})
    return out


_SRC_EN = None


def source_name_en(sid):
    """Source id -> English display name (sources.json `name`), fallback to id."""
    global _SRC_EN
    if _SRC_EN is None:
        try:
            with open(os.path.join(HERE, "sources.json"), encoding="utf-8") as f:
                _SRC_EN = {x["id"]: (x.get("name") or x.get("name_zh") or x["id"])
                           for x in json.load(f).get("sources", [])}
        except (OSError, ValueError) as exc:
            log.warn("en_weekly.sources_unreadable", error=str(exc)[:160])
            _SRC_EN = {}
    return _SRC_EN.get(sid or "", sid or "")


_PUBLISHER_ZH_RE = re.compile(r"\s+[-\u2013\u2014]\s+[^-\u2013\u2014]{0,60}[\u4e00-\u9fff][^-\u2013\u2014]{0,60}$")


def english_title(title):
    """Strip a trailing Google-News publisher suffix written in Chinese.

    e.g. "Chang Junhong attends ... - 中华人民共和国财政部" -> "Chang Junhong attends ...".
    The title is an English original; only the feed-appended publisher name is Chinese.
    """
    t = title or ""
    while True:
        nxt = _PUBLISHER_ZH_RE.sub("", t).strip()
        if nxt == t:
            return t
        t = nxt


def build_news_evidence(items, start_day, end_day):
    """E# — English originals from the week's feed (selection mirrors the Chinese weekly)."""
    import render
    sd, ed = start_day.isoformat(), end_day.isoformat()
    rows = [it for it in (items or [])
            if sd <= str(it.get("published") or "")[:10] <= ed]
    try:
        selected = render.amro_material(rows, [], published_limit=24, regional_limit=52,
                                        decision_limit=0)
    except Exception as exc:  # noqa: BLE001 — selection failure falls back to recency
        log.warn("en_weekly.material_failed", error=str(exc)[:160])
        selected = {"published": rows[:40], "regional": []}
    out = []
    for item in list(selected.get("published") or []) + list(selected.get("regional") or []):
        title = english_title(re.sub(r"\s+", " ", item.get("title") or "").strip())
        if not title:
            continue
        out.append({
            "id": "E%d" % (len(out) + 1), "kind": "news", "title": title,
            "source": source_name_en(item.get("source")),
            "date": str(item.get("published") or "")[:10],
            "summary": re.sub(r"\s+", " ", item.get("summary") or "").strip()[:900],
            "url": item.get("link") or "",
        })
    return out


def build_market_evidence():
    """M# — market pricing with English labels (same numbers as the Chinese weekly)."""
    try:
        import macro_market
        rows = macro_market.build_market_evidence()
    except Exception as exc:  # noqa: BLE001
        log.warn("en_weekly.market_failed", error=str(exc)[:160])
        return []
    out = []
    for r in rows or []:
        s = r.get("series") or ""
        label = SERIES_EN.get(s, r.get("label") or s)
        bits = ["Market data", "%s (%s) = %s" % (label, s, r.get("value_text") or r.get("value")),
                "as of %s" % (r.get("date") or "")]
        if r.get("chg_1w"):
            bits.append("1w %s" % r["chg_1w"])
        if r.get("chg_1m"):
            bits.append("1m %s" % r["chg_1m"])
        if r.get("yoy_text"):
            bits.append("yoy %s" % r["yoy_text"])
        if r.get("mom_text"):
            bits.append("mom %s" % r["mom_text"])
        out.append({"id": r.get("id"), "kind": "market", "series": s, "url": r.get("url") or "",
                    "text": " | ".join(bits)})
    return out


def build_packet(items, snapshot, start_day, end_day):
    return (build_news_evidence(items, start_day, end_day)
            + build_data_evidence(snapshot) + build_market_evidence())


def evidence_text(packet):
    lines = []
    for r in packet:
        if r["kind"] == "news":
            line = "[%s] NEWS | %s | %s | %s" % (r["id"], r["date"], r["source"], r["title"])
            if r.get("summary"):
                line += " | summary: " + r["summary"]
            if r.get("url"):
                line += " | " + r["url"]
            lines.append(line)
        else:
            lines.append("[%s] %s" % (r["id"], r.get("text") or ""))
    for kind in ("E", "D", "M"):
        ids = [r["id"] for r in packet if str(r.get("id") or "").startswith(kind)]
        if ids:
            nums = sorted(int(re.sub(r"\D", "", i) or 0) for i in ids)
            lines.append("")
            lines.append("Available %s# IDs: %s1 to %s%d (%d items; there are no higher numbers)"
                         % (kind, kind, kind, max(nums), len(nums)))
    return "\n".join(lines)


REQUIRED = ("## This week's thesis", "## Core judgements this week",
            "## Transmission and macro implications", "## Risk scenarios and falsifiers",
            "## Next week's watchlist", "## Data notes and limitations")


def _scale_issues(rows):
    """Settlement thresholds must be on the same scale as the series' latest reading.

    Caught in the first English edition: `PCEPILFE >= 3.0` compared a core-PCE *index level*
    (131.7) with a 3.0% rate — it would have settled trivially true. Reject and ask the
    model to rewrite it against a series whose current level is near the threshold.
    """
    import macro_journal
    try:
        import store
        latest = store.latest_market()
    except Exception as exc:  # noqa: BLE001
        log.debug("en_weekly.latest_market_failed", error=str(exc)[:120])
        return []
    out = []
    for r in rows:
        st = macro_journal.parse_settle(r.get("spec")) or {}
        s = st.get("series")
        if not s:
            continue
        cur = latest.get(s)
        v = cur.get("value") if isinstance(cur, dict) else None
        if not isinstance(v, (int, float)) or abs(v) < 1e-9:
            continue
        for thr in (st.get("lo"), st.get("hi")):
            if isinstance(thr, (int, float)) and not (0.4 * abs(v) <= abs(thr) <= 2.5 * abs(v)):
                out.append("%s: settlement threshold %s is out of scale for %s (latest reading %s) "
                           "— likely a rate written against an index level; pick a series whose "
                           "current level is near the threshold or drop the row"
                           % (r["id"], thr, s, v))
    return out


def validate(text, packet):
    """Hard checks: sections present, citations valid, scorecard parseable, polarity sane."""
    t = text or ""
    missing = [s for s in REQUIRED if s not in t]
    if missing:
        raise ValueError("missing sections: %s" % ", ".join(missing))
    ids = {r["id"] for r in packet}
    used = set(CITATION_RE.findall(t))
    bad = sorted(used - ids)
    if bad:
        raise ValueError("cited non-existent evidence IDs: %s" % ", ".join(bad[:8]))
    if not used:
        raise ValueError("no evidence citations in the report")
    import macro_journal
    rows = macro_journal.parse_scorecard(t)
    if not rows:
        raise ValueError("judgement scorecard missing or unparseable")
    for r in rows:
        if macro_journal.parse_settle(r.get("spec")) is None:
            raise ValueError("J%s settlement proposition not parseable: %s"
                             % (r["id"], r.get("spec")))
    parsed = []
    for r in rows:
        st = macro_journal.parse_settle(r.get("spec")) or {}
        parsed.append({"id": r["id"], "claim": r.get("claim"), "op": st.get("op"),
                       "event": st.get("event"), "series": st.get("series")})
    pol = macro_journal.polarity_issues(parsed)
    if pol:
        raise ValueError("; ".join(pol))
    scale = _scale_issues(rows)
    if scale:
        raise ValueError("; ".join(scale))
    return True


def generate(packet, chat=None, max_tokens=12000):
    if not packet:
        raise ValueError("empty evidence packet; refusing to generate")
    chat = chat or llm.chat
    prompt = REPORT_PROMPT.format(evidence=evidence_text(packet))
    text = chat(prompt, system=SYSTEM_PROMPT, max_tokens=max_tokens)
    for attempt in range(3):
        try:
            validate(text, packet)
            return text.strip()
        except ValueError as exc:
            if attempt == 2:
                raise
            log.warn("en_weekly.quality_retry", attempt=attempt + 1, error=str(exc)[:200])
            text = chat(prompt + "\n\n[Previous draft failed validation] " + str(exc) +
                        "\nReturn the full report again, fixing only these issues: use only "
                        "evidence IDs that exist in the pack, keep every required section, and "
                        "make every scorecard settlement proposition parseable. Do not shorten.",
                        system=SYSTEM_PROMPT, max_tokens=max_tokens)
    return text.strip()


def render_report(packet, analysis, start_day, end_day, generated_at=None):
    generated_at = generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    head = [
        "# 10+3 Weekly Macro Research — week ending %s" % end_day.isoformat(), "",
        "> Monitoring window: %s to %s · Generated: %s · Scope: %s"
        % (start_day.isoformat(), end_day.isoformat(), generated_at, SCOPE), "",
        "> Automated research aid; not an official view of AMRO or any institution. "
        "Facts and inferences carry numbered evidence IDs.", "",
    ]
    body = [analysis.strip(), "", "## Evidence index", ""]
    for r in packet:
        if r["kind"] == "news":
            body.append("- [%s](%s) · %s · %s · %s"
                        % (r["id"], r.get("url") or "", r.get("title"),
                           r.get("source"), r.get("date")))
        else:
            body.append("- [%s](%s) · %s" % (r["id"], r.get("url") or "", r.get("text") or ""))
    return "\n".join(head + body) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="10+3 weekly macro report (English, native)")
    ap.add_argument("--date", help="report end date YYYY-MM-DD (default: UTC today)")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--out-dir", default=OUT_DIR)
    ap.add_argument("--dataset", default=DATA_PATH)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    as_of = date.fromisoformat(a.date) if a.date else datetime.now(timezone.utc).date()
    start_day = as_of - timedelta(days=a.days - 1)
    os.makedirs(a.out_dir, exist_ok=True)
    target = os.path.join(a.out_dir, "%s.md" % as_of.isoformat())
    if os.path.exists(target) and not a.force:
        print("exists, skip (use --force): %s" % target)
        return 0
    try:
        import store
        items = store.recent(hours=a.days * 24 + 6, limit=None)
    except Exception as exc:  # noqa: BLE001
        log.warn("en_weekly.items_failed", error=str(exc)[:160])
        items = []
    snapshot = {}
    try:
        with open(a.dataset, encoding="utf-8") as f:
            snapshot = json.load(f)
    except (OSError, ValueError) as exc:
        log.warn("en_weekly.dataset_unreadable", error=str(exc)[:160])
    packet = build_packet(items, snapshot, start_day, as_of)
    print("en weekly evidence: E%d D%d M%d (total %d)" % (
        sum(1 for r in packet if r["kind"] == "news"),
        sum(1 for r in packet if r["kind"] == "data"),
        sum(1 for r in packet if r["kind"] == "market"), len(packet)), flush=True)
    analysis = generate(packet)
    report = render_report(packet, analysis, start_day, as_of)
    tmp = target + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(report)
    os.replace(tmp, target)
    print("written: %s (%d chars)" % (target, len(report)), flush=True)
    try:
        import macro_journal
        r = macro_journal.sync(weekly_dir=a.out_dir,
                               journal_path=os.path.join(HERE, "out", "en", "journal.json"))
        print("en journal:", r, flush=True)
    except Exception as exc:  # noqa: BLE001 — ledger sync failure must not lose the report
        log.warn("en_weekly.journal_sync_failed", error=str(exc)[:200])
    return 0


if __name__ == "__main__":
    sys.exit(main())
