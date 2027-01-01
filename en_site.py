#!/usr/bin/env python3
"""en_site.py — the English edition of geointel.

Four pages, built from the same live data as the Chinese site:
  /en/index.html        Home — what it is, the record so far, how a memo works
  /en/macro.html        10+3 Macro Research — the latest weekly edition, the charts and the
                        latest 10+3 Regional Quarterly Report in full (as on the Chinese site)
  /en/track-record.html Track record — the sub-forecast ledger and its Brier scores
  /en/methodology.html  Methodology

English-first: the weekly edition (en_macro_weekly.py) and the quarterly report
(en_quarterly_report.py) are written directly in English from English originals; nothing
is translated. Full report pages live under /en/macro-weekly/<date>.html and
/en/quarterly/<date>.html (archive: /en/quarterly/index.html). Missing data falls back
gracefully — never breaks the build.
"""
import html
import json
import os
import re
from datetime import date, timedelta

import md as _md

import log
import score
import site_shell
from site_paths import href

HERE = os.path.dirname(os.path.abspath(__file__))

# Market series → short English name (the code is kept in the table for precision)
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
OPS_EN = {">=": "≥", ">": ">", "<=": "≤", "<": "<"}

SECTIONS_EN = [
    ("This week's thesis", "the headline call, with a one-paragraph expansion"),
    ("Core judgements", "each tagged fact or inference, with numbered citations"),
    ("Market snapshot", "the hard-data table: rates, FX, risk and commodities"),
    ("Transmission mechanism", "shock → variable → regional impact → observable consequence"),
    ("Risk scenarios and falsifiers", "what would prove the call wrong"),
    ("Next week's watchlist", "the readings that would confirm or overturn it"),
    ("Data notes and limits", "annual vs weekly frequency, coverage, known gaps"),
    ("Evidence index", "every E#, D# and M# item, linked to its source"),
]


def _e(s):
    return html.escape(str(s if s is not None else ""))


def _read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as exc:
        log.debug("en_site.read_failed", path=str(path), error=str(exc)[:120])
        return default


def _call_class(text):
    """Font size class for the headline: long English headlines shrink to stay on one line."""
    n = len(text or "")
    if n <= 42:
        return "en-call lg"
    if n <= 55:
        return "en-call md"
    if n <= 68:
        return "en-call sm"
    if n <= 82:
        return "en-call xs"
    return "en-call xxs"


def _call_html(text):
    return '<p class="%s">%s</p>' % (_call_class(text), _e(text))


def _series_label(code):
    return SERIES_EN.get(code, code)


def _fmt_series(series, value):
    try:
        import market_collect
        return market_collect.SERIES[series]["fmt"].format(value)
    except Exception as exc:  # noqa: BLE001 — unknown series: plain number
        log.debug("en_site.series_fmt_failed", series=series, error=str(exc)[:120])
        return str(value)


# ------------------------------------------------------------------ state
def _state():
    """Numbers shown on the home page — read from the same files as the Chinese site."""
    out = {"sources_ok": None, "sources_total": None, "items": None, "items_24h": None,
           "memos": None, "avg_structural": None, "settled": None, "brier": None,
           "open": None, "reviewed": None, "scored": None}
    try:
        import store
        s = store.stats()
        out["items"] = s.get("total")
        out["items_24h"] = s.get("last_24h")
    except Exception as exc:  # noqa: BLE001
        log.debug("en_site.store_stats_failed", error=str(exc)[:120])
    try:
        runs = os.path.join(HERE, "data", "runs")
        names = sorted(n for n in os.listdir(runs) if n.endswith(".json"))
        if names:
            rep = _read_json(os.path.join(runs, names[-1]), {}) or {}
            out["sources_ok"] = rep.get("ok")
            out["sources_total"] = rep.get("sources")
    except OSError as exc:
        log.debug("en_site.runs_unreadable", error=str(exc)[:120])
    try:
        rows = []
        with open(os.path.join(HERE, "scores.jsonl"), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        rows.append(json.loads(line))
                    except ValueError as exc:
                        log.debug("en_site.score_row_bad", error=str(exc)[:120])
                        continue
        out["memos"] = len(rows)
        out["reviewed"] = len(score.formal_outcomes(rows))
        scores = [r["structural"]["score"] for r in rows
                  if isinstance(r.get("structural"), dict)
                  and isinstance(r["structural"].get("score"), (int, float))]
        if scores:
            out["avg_structural"] = round(sum(scores) / len(scores), 1)
        out["scored"] = len(scores)
    except OSError as exc:
        log.debug("en_site.scores_unreadable", error=str(exc)[:120])
    try:
        import ledger_view as lv
        rows = lv.load_all(today=date.today())
        summ = lv.summary(rows)
        out["settled"] = summ.get("settled")
        out["open"] = summ.get("open")
        out["brier"] = summ.get("brier")
    except Exception as exc:  # noqa: BLE001
        log.debug("en_site.ledger_failed", error=str(exc)[:120])
    return out


EN_WEEKLY_DIR = os.path.join(HERE, "out", "en", "macro-weekly")
EN_JOURNAL_PATH = os.path.join(HERE, "out", "en", "journal.json")
EN_QUARTERLY_DIR = os.path.join(HERE, "out", "en", "quarterly")


def _weekly_files():
    try:
        return sorted(n for n in os.listdir(EN_WEEKLY_DIR) if n.endswith(".md"))
    except OSError as exc:
        log.debug("en_site.weekly_dir_missing", error=str(exc)[:120])
        return []


def _parse_weekly(md):
    """headline / deck / monitoring window from an English weekly markdown."""
    head = deck = rng = ""
    m = re.search(r"(?m)^## This week's thesis\s*$", md or "")
    if m:
        block = md[m.end():].split("\n## ", 1)[0]
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if lines:
            mh = re.match(r"^\*\*(.+?)\*\*\s*(.*)$", lines[0])
            if mh:
                head = mh.group(1).strip()
                rest = mh.group(2).strip()
                lines = ([rest] if rest else []) + lines[1:]
            else:
                head = lines[0]
                lines = lines[1:]
            dl = []
            for ln in lines:
                if ln.startswith("|"):
                    break
                dl.append(ln)
            deck = " ".join(dl).strip().lstrip("—–-: ").strip()
    m2 = re.search(r"Monitoring window:\s*([^\n·]+)", md or "")
    if m2:
        rng = m2.group(1).strip()
    return head, deck, rng


def _weekly():
    """Latest English weekly edition: day, window, headline, deck (native English)."""
    names = _weekly_files()
    if not names:
        return None
    name = names[-1]
    day = name[:-3]
    try:
        with open(os.path.join(EN_WEEKLY_DIR, name), encoding="utf-8") as f:
            md = f.read()
    except OSError as exc:
        log.warn("en_site.weekly_unreadable", day=day, error=str(exc)[:160])
        return None
    head, deck, rng = _parse_weekly(md)
    return {"day": day, "range": rng, "headline": head, "deck": deck}


def _journal():
    """Latest English weekly judgement scorecard (J1..Jn), from the English ledger."""
    try:
        import macro_journal as mj
        ent = mj.load_journal(EN_JOURNAL_PATH)
    except Exception as exc:  # noqa: BLE001
        log.debug("en_site.journal_failed", error=str(exc)[:120])
        return [], ""
    if not ent:
        return [], ""
    latest = max(e.get("report") or "" for e in ent)
    mine = sorted((e for e in ent if e.get("report") == latest),
                  key=lambda e: str(e.get("id") or ""))
    rows = []
    today = date.today()
    for e in mine:
        due = str(e.get("due") or "")
        days = None
        try:
            days = (date.fromisoformat(due) - today).days
        except ValueError as exc:
            log.debug("en_site.bad_due", due=due, error=str(exc)[:80])
        status = e.get("status") or "open"
        if status == "open":
            status_txt = ("Open · %dd left" % days) if days is not None and days >= 0 else "Open"
        elif status == "resolved":
            status_txt = "Resolved"
        else:
            status_txt = str(status).capitalize()
        rows.append({"id": e.get("id") or "", "claim": e.get("claim") or "",
                     "prob": e.get("prob"), "spec": e.get("spec") or "",
                     "due": due, "status": status_txt,
                     "falsify": e.get("falsify") or "",
                     "report": e.get("report") or ""})
    return rows, latest


def _ledger():
    """Enriched sub-forecast ledger rows (settled + open)."""
    try:
        import ledger_view as lv
        return lv.load_all(today=date.today())
    except Exception as exc:  # noqa: BLE001
        log.debug("en_site.ledger_rows_failed", error=str(exc)[:120])
        return []


# ------------------------------------------------------------------ quarterly
def _quarterly_files():
    try:
        return sorted(n for n in os.listdir(EN_QUARTERLY_DIR)
                      if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.md", n))
    except OSError as exc:
        log.debug("en_site.quarterly_dir_missing", error=str(exc)[:120])
        return []


def _quarter_label(day):
    """2026-12-31 → 2026Q4."""
    try:
        d = date.fromisoformat(day)
    except ValueError as exc:
        log.debug("en_site.quarter_label_bad", day=str(day)[:20], error=str(exc)[:60])
        return day
    return "%dQ%d" % (d.year, (d.month - 1) // 3 + 1)


def _en_toc(md):
    """Level-2/3 headings → [(level, title, anchor)] for the English report contents.

    Anchors are computed the way md2html computes heading ids: the heading text is
    HTML-escaped first and duplicate slugs get a -2/-3 suffix.
    """
    out = []
    used = {}
    for line in (md or "").splitlines():
        m = re.match(r"^(#{2,3})\s+(.*)$", line)
        if not m:
            continue
        title = re.sub(r"\*\*|__|`", "", m.group(2)).strip()
        if not title or title == "Evidence index":
            continue
        anchor = _md._slugify(html.escape(m.group(2)))
        if not anchor:
            continue
        used[anchor] = used.get(anchor, 0) + 1
        if used[anchor] > 1:
            anchor = "%s-%d" % (anchor, used[anchor])
        out.append((len(m.group(1)), title, anchor))
    return out


def _strip_en_report_head(text):
    """Drop the report's H1 and leading blockquotes — the page supplies title and meta."""
    lines = (text or "").splitlines()
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines) and lines[i].startswith("# "):
        i += 1
    while i < len(lines) and (not lines[i].strip() or lines[i].lstrip().startswith(">")):
        i += 1
    return "\n".join(lines[i:]) if i else (text or "")


def _parse_quarterly(md):
    """meta / highlights / toc / evidence count of an English quarterly report."""
    meta = {}
    for line in (md or "").splitlines()[:12]:
        if not line.startswith(">"):
            continue
        for key, label in (("quarter", "Reporting quarter"), ("generated", "Generated"),
                           ("scope", "Scope")):
            m = re.search(label + r"[：:]\s*([^·>\n]+)", line)
            if m:
                meta.setdefault(key, m.group(1).strip())
    highlights = []
    m = re.search(r"(?m)^## Highlights\s*$", md or "")
    if m:
        block = md[m.end():].split("\n## ", 1)[0]
        for ln in block.splitlines():
            ln = ln.strip()
            if ln.startswith("- "):
                highlights.append(ln[2:].strip())
    title = ""
    for line in (md or "").splitlines():
        m = re.match(r"^#\s+(.+)$", line)
        if m:
            title = re.sub(r"\*\*|__|`", "", m.group(1)).strip()
            break
    if title.startswith("10+3 Regional Quarterly Report"):
        title = ""  # generic type name: the article has no headline yet
    return {"meta": meta, "highlights": highlights, "toc": _en_toc(md), "title": title,
            "n_src": len(re.findall(r"(?m)^- \[[EDM]\d+\]", md or ""))}


def _score_rows(md):
    """Q1..Qn rows parsed from a quarterly report's scorecard."""
    try:
        import macro_journal as mj
        return mj.parse_scorecard(md)
    except Exception as exc:  # noqa: BLE001
        log.debug("en_site.scorecard_failed", error=str(exc)[:120])
        return []


# ------------------------------------------------------------------ pages
def _wrap_en_tables(html_out):
    """Wrap markdown tables in a scroll region, add the table class and nowrap columns."""
    short_headers = ("id", "probability", "prob.", "horizon", "due", "brier", "evidence",
                     "settlement proposition")

    def fix_table(tm):
        table = tm.group(0)
        heads = [re.sub(r"<[^>]+>", "", h).strip().lower()
                 for h in re.findall(r"<th[^>]*>(.*?)</th>", table, flags=re.S)]
        nowrap_idx = {i for i, h in enumerate(heads) if h in short_headers}
        if nowrap_idx:
            for row in re.findall(r"<tr>.*?</tr>", table, flags=re.S):
                if "<td" not in row:
                    continue
                cells = re.findall(r"<td[^>]*>.*?</td>", row, flags=re.S)
                new_row = row
                for i, cell in enumerate(cells):
                    if i not in nowrap_idx:
                        continue
                    if 'class="' in cell[:cell.find(">")]:
                        new_cell = re.sub(r'class="([^"]*)"', r'class="\1 en-nw"', cell, count=1)
                    else:
                        new_cell = cell.replace("<td", '<td class="en-nw"', 1)
                    new_row = new_row.replace(cell, new_cell, 1)
                table = table.replace(row, new_row, 1)
        table = table.replace("<table>", '<table class="en-md-table">', 1)
        return ('<div class="en-md-wrap" role="region" aria-label="Report table" tabindex="0">'
                + table + "</div>")

    return re.sub(r"<table>.*?</table>", fix_table, html_out or "", flags=re.S)


_EN_BOLD_LINE_RE = re.compile(r"(?m)^(\*\*[^*\n]{2,120}\*\*)[ \t]*\n(?=[^\s|#>])")


def _space_after_headline_en(md_text):
    """Insert a blank line after a bold headline line.

    md2html folds consecutive non-blank lines into <ul class="items"><li>…, which turned the
    English weekly thesis headline and its deck into two bullet points. The Chinese helper in
    render.py caps the headline at 40 characters — fine for Chinese, too short for English
    headlines (up to ~70 characters).
    """
    return _EN_BOLD_LINE_RE.sub(lambda m: m.group(1) + "\n\n", md_text or "")


def _en_report_html(md_text, figures=None):
    """English report markdown → HTML: headline paragraphs, English figures, dataset tables."""
    try:
        from md import md2html
        from render.macro import _expand_figures
    except Exception as exc:  # noqa: BLE001
        log.warn("en_site.md_unavailable", error=str(exc)[:160])
        return ""
    text = _space_after_headline_en(md_text or "")
    blocks = []
    if figures:
        staged = _expand_figures(text, figures, keep=blocks)
    else:
        staged = re.sub(r"(?m)^[ \t]*\[\[FIG:[a-z_]+\]\][ \t]*$", "", text)
    html_out = md2html(staged)
    for i, block in enumerate(blocks):
        html_out = html_out.replace("<p>\x01FIG%d\x01</p>" % i, block)
        html_out = html_out.replace("\x01FIG%d\x01" % i, block)
    return _wrap_en_tables(html_out)


def _en_cover(day, label, parsed):
    """Report cover: masthead, issue, metadata and table of contents."""
    meta = parsed.get("meta") or {}
    toc_html = "".join(
        '<li class="ql-toc-l%d"><a href="#%s">%s</a></li>'
        % (min(lv, 3), _e(anchor), _e(title)) for lv, title, anchor in parsed.get("toc") or [])
    meta_rows = "".join(
        '<div class="ql-meta-row"><dt>%s</dt><dd>%s</dd></div>' % (_e(k), _e(v))
        for k, v in (
            ("Reporting quarter", meta.get("quarter") or label),
            ("Published", day),
            ("Scope", meta.get("scope") or "10+3: 13 members; Hong Kong SAR listed separately"),
            ("Evidence items", "%d (E# intelligence / D# annual panel / M# market pricing)"
             % parsed.get("n_src", 0))))
    return (
        '<section class="ql-cover">'
        '<p class="ql-kicker">10+3 REGIONAL QUARTERLY · QUARTERLY RESEARCH</p>'
        + (('<h2 class="ql-title">%s</h2>' % _e(parsed.get("title")))
           if parsed.get("title") else "")
        + '<p class="ql-sub">%s · 10+3 Regional Quarterly Report · Cycle position, economy '
        'divergence, special topic and quarterly judgements</p>'
        '<dl class="ql-meta">%s</dl>'
        '<nav class="ql-toc"><p class="ql-toc-h">Contents</p><ol>%s</ol></nav>'
        '</section>' % (_e(label), meta_rows, toc_html))


def _quarterly_page_body(day, label, parsed, md, chinese_url=None):
    lib = _en_figure_library(_score_rows(md), flagship=True)
    links = ['<p class="note"><a href="%s">← 10+3 Macro</a> · <a href="%s">All editions</a>'
             % (href("/en/macro.html"), href("/en/quarterly/index.html"))]
    if chinese_url:
        links.append(' · <a href="%s">Chinese edition</a>' % href(chinese_url))
    links.append('</p>')
    return ("".join(links) + '<section class="ql-report">' + _en_cover(day, label, parsed)
            + _en_report_html(_strip_en_report_head(md), lib) + '</section>')


def _en_fx_signals(chg):
    """Same deterministic FX thresholds as the Chinese macro page, English labels."""
    labels = []
    m1 = (chg or {}).get("30d")
    m3 = (chg or {}).get("90d")
    if m1 is not None and abs(m1) >= 2.0:
        labels.append("Volatile")
    if m3 is not None and m3 >= 6.0:
        labels.append("Depreciation pressure")
    elif m3 is not None and m3 >= 4.0:
        labels.append("FX stress")
    return labels


def _en_fx_panel():
    """Regional FX and risk signals — one table, same data as the Chinese macro page."""
    try:
        import market_collect
        rows = market_collect.regional_rows()
    except Exception as exc:  # noqa: BLE001
        log.debug("en_site.fx_unavailable", error=str(exc)[:120])
        return ""
    if not rows:
        return ""

    def pct(x):
        return "—" if x is None else "%+.2f%%" % x

    out = ['<div class="macro-table-wrap" role="region" aria-label="Regional FX and risk signals" '
           'tabindex="0"><table class="en-table"><thead><tr>'
           '<th>Currency</th><th>Latest</th><th>Date</th><th>1w</th><th>1m</th><th>3m</th>'
           '<th>Signal</th></tr></thead><tbody>']
    fired = []
    for r in rows:
        ch = r.get("chg") or {}
        labels = _en_fx_signals(ch)
        if labels:
            fired.append((SERIES_EN.get(r.get("series") or "", r.get("label") or ""),
                          " ".join(labels)))
        cls = ' class="risk-high"' if labels else ""
        label = SERIES_EN.get(r.get("series") or "", r.get("label") or "")
        out.append('<tr%s><th scope="row">%s%s</th><td class="en-num">%s</td>'
                   '<td class="en-num">%s</td><td class="en-num">%s</td><td class="en-num">%s</td>'
                   '<td class="en-num">%s</td><td class="en-status">%s</td></tr>'
                   % (cls, _e(label), " (stale)" if r.get("stale") else "",
                      _e(r.get("value_text") or ""), _e(r.get("date") or ""),
                      pct(ch.get("7d")), pct(ch.get("30d")), pct(ch.get("90d")),
                      _e(" ".join(labels) if labels else "—")))
    out.append("</tbody></table></div>")
    if fired:
        out.append('<p class="mh-fx-sum">This edition: <strong>%d</strong> of %d currencies '
                   'triggered a threshold signal — %s.</p>'
                   % (len(fired), len(rows),
                      ", ".join("%s (%s)" % (_e(n), _e(t)) for n, t in fired)))
    else:
        out.append('<p class="mh-fx-sum">This edition: none of the %d currencies triggered a '
                   'threshold signal.</p>' % len(rows))
    out.append('<p class="note">Signals are deterministic thresholds: a 1-month move of 2% or '
               'more is labelled volatile; a 3-month depreciation of 4% or more against the dollar '
               'is labelled FX stress and 6% or more depreciation pressure. A dash means inside '
               'the thresholds. A positive change means the dollar strengthened and the local '
               'currency weakened. Data as of each series’ latest observation date.</p>')
    return "".join(out)


def _en_notes():
    """口径 — the same notes as the Chinese macro page, in English."""
    return ('<section class="am-notes"><div class="am-sec-h"><span>Notes</span></div>'
            '<ul class="caliber">'
            '<li><b>Evidence</b> Reports cite numbered evidence (E# intelligence / D# annual '
            'panel / M# market pricing). No number without a source; “insufficient evidence” '
            'where the material is thin; a failed citation check refuses the report.</li>'
            '<li><b>Data</b> Annual indicators come from the World Bank with the observation year '
            'shown; the latest years differ across economies and are not a same-year '
            'cross-section. Market data come from public series and carry their observation '
            'date.</li>'
            '<li><b>Scoring</b> Every weekly judgement (J#) carries a probability and a '
            'machine-readable settlement proposition; the system settles it against market data '
            'on the due date and records the Brier score. The quarterly judgements (Q#) follow '
            'the same rule.</li>'
            '<li><b>Scope</b> 10+3 means the ten ASEAN economies plus China, Japan and Korea — '
            '13 members. Evidence is drawn from public sources, including official releases, '
            'AMRO and the ASEAN Secretariat.</li>'
            '<li><b>Why Hong Kong SAR is listed separately</b> Hong Kong SAR is not a 10+3 '
            'member — it is a special administrative region of China and does not occupy a '
            'member seat. Its dollar is pegged and it has its own monetary and statistical '
            'system; merging its data into the mainland would mix two different monetary '
            'arrangements. It is therefore shown separately and never merged into member '
            'aggregates or substituted for the mainland.</li>'
            '</ul></section>')


def _read_cards(weekly, quarterly):
    """深读 — read-in-full cards: the weekly report and the quarterly report."""
    cards = []
    if weekly and weekly.get("day"):
        cards.append(
            '<a class="am-card" href="%s">'
            '<span class="am-card-k">Weekly · %s</span>'
            '<span class="am-card-t">10+3 Weekly Macro Research</span>'
            '<span class="am-card-d">This week\'s thesis, fact and inference, transmission, '
            'risk scenarios, next week\'s watchlist and the evidence index.</span>'
            '<span class="am-card-go">Read in full →</span></a>'
            % (href("/en/macro-weekly/%s.html" % weekly["day"]),
               _e(weekly.get("range") or weekly.get("day") or "")))
    if quarterly and quarterly.get("day"):
        # card title = report name (like the weekly card); the article headline is on the cover
        cards.append(
            '<a class="am-card" href="%s">'
            '<span class="am-card-k">Quarterly · %s</span>'
            '<span class="am-card-t">10+3 Regional Quarterly Report</span>'
            '<span class="am-card-d">Cycle position, economy divergence, special topic, '
            'quarterly judgements and policy implications, with appendix tables.</span>'
            '<span class="am-card-go">Read in full →</span></a>'
            % (href("/en/quarterly/%s.html" % quarterly["day"]),
               _e(quarterly.get("label") or "")))
    if not cards:
        return ""
    chinese = []
    if weekly and weekly.get("day"):
        chinese.append('<a href="%s">weekly</a>'
                       % href("/macro-weekly/%s.html" % weekly["day"]))
    if quarterly and quarterly.get("day"):
        chinese.append('<a href="%s">quarterly</a>'
                       % href("/quarterly/%s.html" % quarterly["day"]))
    zh = ('<p class="note">Chinese editions: %s · <a href="%s">All quarterly editions</a></p>'
          % (" · ".join(chinese), href("/en/quarterly/index.html"))) if chinese else (
        '<p class="note"><a href="%s">All quarterly editions</a></p>'
        % href("/en/quarterly/index.html"))
    return ('<section class="am-read"><div class="am-sec-h"><span>Read in full</span>'
            '<span class="am-sec-r">Full reports and evidence index</span></div>'
            '<div class="am-cards">%s</div>%s</section>' % ("".join(cards), zh))


def _series_count():
    try:
        import macro_market
        return sum(len(g[1]) for g in macro_market.GROUPS)
    except Exception as exc:  # noqa: BLE001
        log.debug("en_site.series_count_failed", error=str(exc)[:120])
        return None


def _home_body(state, weekly, quarterly=None):
    k = state
    qurl = (("/en/quarterly/%s.html" % quarterly["day"])
            if quarterly and quarterly.get("day") else "/en/quarterly/index.html")
    tiles = []
    if k.get("sources_total"):
        tiles.append(("%s/%s" % (k.get("sources_ok"), k.get("sources_total")),
                      "sources healthy", "latest collection round"))
    if k.get("items"):
        tiles.append(("{:,}".format(k["items"]), "items collected", "public sources, every two hours"))
    if k.get("memos"):
        sub = ("mean structure %s/100" % k["avg_structural"]) if k.get("avg_structural") else "dated memos"
        tiles.append((str(k["memos"]), "decision memos", sub))
    if k.get("settled") is not None:
        sub = ("mean Brier %.3f" % k["brier"]) if isinstance(k.get("brier"), (int, float)) else "auto-settled"
        tiles.append((str(k["settled"]), "sub-forecasts settled", sub))
    tiles_html = "".join(
        '<div class="am-kpi"><b>%s</b><span>%s</span><small>%s</small></div>'
        % (_e(v), _e(l), _e(s)) for v, l, s in tiles)

    body = [
        '<p class="lede"><strong>geointel is a verifiable macro forecasting and calibration '
        'intelligence system.</strong> Most intelligence tools stop at “what happened”. geointel '
        'goes three steps further: it states probabilities, writes down how it could be wrong, and '
        'scores itself on the day the forecast matures — then folds the error back into the next '
        'judgement.</p>',
        '<h2>What it is</h2>',
        '<p>It runs a closed loop — <strong>Gather → Estimate → Outcome → Intelligence → '
        'Normalize → Track → Error → Ledger</strong> — on a zero-dependency stack (Python standard '
        'library + SQLite FTS5). Every two hours it collects %s public sources: official releases, '
        'central-bank and finance-ministry communications across the 14 economies of the 10+3 '
        'region (Hong Kong counted separately), AMRO publications and multilateral development '
        'bank announcements. Eight global pillars frame the reading; every judgement carries '
        'probabilities, falsifiers and a settlement date, and the settled score is published. '
        'It runs unattended on systemd timers.</p>'
        % _e(k.get("sources_total") or "75"),
    ]
    if tiles_html:
        body.append('<h2>The record so far</h2>')
        body.append('<div class="am-kpis">%s</div>' % tiles_html)
        body.append('<p class="note">Live from the same ledger the Chinese site publishes; '
                    'regenerated with every build.</p>')
    if weekly and weekly.get("headline"):
        body.append('<h2>Latest 10+3 weekly call</h2>')
        body.append(_call_html(weekly["headline"]))
        if weekly.get("deck"):
            body.append('<p class="en-sub">%s</p>' % _e(weekly["deck"]))
        body.append('<p><a href="%s">Read the English summary →</a></p>' % href("/en/macro.html"))
    if quarterly:
        body.append('<h2>Latest 10+3 quarterly report</h2>')
        body.append('<p class="en-src">10+3 REGIONAL QUARTERLY · %s</p>'
                    % _e(quarterly.get("label") or ""))
        if quarterly.get("title"):
            body.append(_call_html(quarterly["title"]))
        hl = quarterly.get("highlights") or []
        if hl:
            body.append('<p class="en-sub">%s</p>' % _e(hl[0]))
        body.append('<p><a href="%s">Read the full quarterly report →</a> · '
                    '<a href="%s">All editions</a></p>'
                    % (href(qurl), href("/en/quarterly/index.html")))
    body += [
        '<h2>How a memo works</h2>',
        '<ul>'
        '<li><strong>Boundaries first</strong> — the decision actually being made, what is excluded, '
        'the latest decision date.</li>'
        '<li><strong>Evidence with receipts</strong> — every factual claim carries a numbered citation '
        'that resolves to a source, date and original link. Market numbers come only from the '
        'hard-data table.</li>'
        '<li><strong>Probabilities, not adjectives</strong> — three mutually exclusive scenarios '
        'summing to 100, each anchored to cited evidence.</li>'
        '<li><strong>Falsifiable triggers</strong> — observable indicator, threshold, and the action '
        'that follows. Keyword triggers are decomposed as actor × action × object; numeric triggers '
        'bind to market series.</li>'
        '<li><strong>Sub-forecasts, settled by the system</strong> — each memo also carries 3–5 binary '
        'propositions bound to one daily market series (7 / 30 / 90 days). They settle automatically '
        'on their due date from market data and are scored with a Brier score — no human in the '
        'loop.</li>'
        '<li><strong>Scenario review</strong> — on the review date a human records what actually '
        'happened; the memo is scored with a Brier score, and misses stay on the public record.</li>'
        '</ul>',
        '<h2>Grounding checks</h2>',
        '<p>Claims are checked deterministically, without another model: numbers in the facts and '
        'historical-comparison sections must appear in the retrieved material, the trigger thresholds, '
        'or the hard-data table. Unsupported figures are flagged in the memo record. Each new version '
        'of a question receives the previous version and must explain why each scenario probability '
        'moved — revisions require stated evidence.</p>',
        '<h2>Read more</h2>',
        '<ul>'
        '<li><a href="%s">10+3 Macro Research</a> — the latest weekly edition, with its judgement '
        'scorecard.</li>'
        '<li><a href="%s">10+3 Regional Quarterly Report</a> — the quarterly flagship edition, with '
        'its judgement scorecard, appendix tables and evidence index (published in full on the '
        '10+3 Macro page).</li>'
        '<li><a href="%s">Track record</a> — every sub-forecast, what happened, and its Brier score.</li>'
        '<li><a href="%s">Methodology</a> — how judgements are written, checked and settled.</li>'
        '<li><a href="%s">中文站</a> — the full Chinese site: daily brief, decision memos, trigger '
        'alerts, calibration, knowledge base and search.</li>'
        '</ul>' % (href("/en/macro.html"), href(qurl),
                   href("/en/track-record.html"), href("/en/methodology.html"),
                   href("/index.html")),
        '<h2>Status</h2>',
        '<p>The system went live in November 2026. The first cohort of memos reaches its review date '
        'from mid-December 2026, so calibration statistics only become meaningful once settled '
        'outcomes accumulate. Until then, quality is tracked with structural scores, citation '
        'coverage and source-health metrics — all published on the site.</p>',
    ]
    return "".join(body)


EN_NAMES = {"BN": "Brunei", "KH": "Cambodia", "ID": "Indonesia", "LA": "Laos",
            "MY": "Malaysia", "MM": "Myanmar", "PH": "Philippines", "SG": "Singapore",
            "TH": "Thailand", "VN": "Vietnam", "CN": "China (mainland)", "HK": "Hong Kong SAR",
            "JP": "Japan", "KR": "Korea"}


FLAGSHIP_NUMBERS = {"growth": "1.1", "inflation": "1.2", "debt": "1.3", "buffer": "2.1",
                    "reserves": "2.2", "unemployment": "2.3", "yields": "3.1",
                    "fx_moves": "3.2", "judgment": "4.1"}
MACRO_NUMBERS = {"growth": "1", "inflation": "2", "buffer": "3", "judgment": "4",
                 "debt": "5", "reserves": "6", "unemployment": "7", "yields": "8",
                 "fx_moves": "9"}
USD_PAIRS = ("USDJPY", "USDCNY", "USDIDR", "USDTHB", "USDMYR", "USDPHP", "USDSGD", "USDKRW")
RATE_SERIES = ("DFF", "DGS2", "DGS10", "JP10Y", "DE10Y", "ECBDFR")


def _quarter_change(series, days=92):
    """Percent change over the last ~quarter: latest value vs the observation ~92 days earlier."""
    try:
        import store
        hist = store.market_history(series, limit=400)
    except Exception as exc:  # noqa: BLE001
        log.debug("en_site.history_failed", series=series, error=str(exc)[:100])
        return None
    pts = sorted((str(d)[:10], float(v)) for d, v in (hist or [])
                 if isinstance(v, (int, float)))
    if len(pts) < 2:
        return None
    last_d, last_v = pts[-1]
    try:
        cutoff = (date.fromisoformat(last_d) - timedelta(days=days)).isoformat()
    except ValueError as exc:
        log.debug("en_site.bad_market_date", value=last_d, error=str(exc)[:60])
        return None
    earlier = [pt for pt in pts if pt[0] <= cutoff] or [pts[0]]
    start_v = earlier[-1][1]
    if not start_v:
        return None
    return (last_v / start_v - 1.0) * 100.0


def _judgment_figure(charts, rows, number="4"):
    """The life of one judgement: threshold, current reading and stated probability."""
    try:
        import macro_journal as mj
        import store
        latest = store.latest_market()
    except Exception as exc:  # noqa: BLE001
        log.debug("en_site.judgment_data_failed", error=str(exc)[:120])
        return ""
    for r in rows or []:
        st = mj.parse_settle(r.get("spec") or "") or {}
        s = st.get("series")
        if not s:
            continue
        lv = (latest or {}).get(s)
        cur = lv.get("value") if isinstance(lv, dict) else None
        if not isinstance(cur, (int, float)):
            continue
        return charts.figure(
            number,
            "The life of one judgement: stated probability, current reading and falsifier",
            "(%s · %s)" % (s, r.get("spec") or ""),
            charts.judgment_life({
                "claim": r.get("claim") or "", "prob": r.get("prob") or 0,
                "series": s, "op": st.get("op"), "lo": st.get("lo"), "hi": st.get("hi"),
                "cur": cur, "due": st.get("due") or "",
                "thr_text": _fmt_series(s, st.get("lo")),
                "cur_text": _fmt_series(s, cur),
            }, lang="en"),
            "Market data feed · judgement ledger",
            "Dashed line: the falsifier threshold. Filled dot: the current reading. The bar at "
            "the bottom is the stated probability. The system settles it against market data on "
            "the due date and scores the Brier.")
    return ""


def _en_figure_library(rows=None, flagship=False):
    """English figures as a keyed library.

    growth / inflation / debt / buffer / reserves / unemployment / yields / fx_moves / judgment.
    Same World Bank snapshot and market data as the Chinese pages; English labels only.
    flagship=True uses AREO-style chapter numbering (Figure 1.1 ...); the macro page keeps
    plain numbers 1-3.
    """
    try:
        import charts
    except Exception as exc:  # noqa: BLE001
        log.warn("en_site.charts_unavailable", error=str(exc)[:160])
        return {}
    nums = FLAGSHIP_NUMBERS if flagship else MACRO_NUMBERS
    lib = {}
    snap = _read_json(os.path.join(HERE, "out", "macro", "indicators.json"), {}) or {}
    countries = snap.get("countries") or {}
    if countries:
        def obs(code, key):
            row = ((countries.get(code) or {}).get("indicators") or {}).get(key) or {}
            vals = [o for o in (row.get("observations") or [])
                    if o.get("value") is not None and o.get("year")]
            if not vals:
                return None, None
            vals.sort(key=lambda o: int(o["year"]))
            return vals[-1]["value"], int(vals[-1]["year"])

        names = {c: EN_NAMES.get(c, c) for c in countries}
        ecol = charts.colors_by_label(names)
        legend = charts.economy_legend(names)

        rows_g, years = [], set()
        for code, label in names.items():
            v, y = obs(code, "gdp_growth")
            if v is None:
                continue
            rows_g.append((label, float(v), str(y)))
            years.add(y)
        if len(rows_g) >= 5:
            rows_g.sort(key=lambda r: r[1], reverse=True)
            yr = ("%d" % max(years)) if len(years) == 1 else "mixed years"
            lib["growth"] = charts.figure(
                nums["growth"], "10+3 real GDP growth: layered, not synchronised",
                "(%%, annual observation %s)" % yr,
                charts.hbar(rows_g, unit="%", highlight="Vietnam", colors=ecol, label_w=128,
                            aria="Bar chart"),
                "World Bank annual indicators",
                "Sorted by growth. The observation year is shown under each economy; Myanmar is "
                "the only contraction. Hong Kong SAR is listed separately (not a 10+3 member).",
                legend_items=legend)

        inf = []
        for code, label in names.items():
            v, _y = obs(code, "inflation")
            if v is not None:
                inf.append((label, float(v)))
        if len(inf) >= 5:
            inf.sort(key=lambda r: r[1], reverse=True)
            lib["inflation"] = charts.figure(
                nums["inflation"], "Inflation has split in two: %s%% at one end, %s%% at the other"
                % (round(inf[0][1], 1), round(inf[-1][1], 1)),
                "(CPI inflation, %, latest observation year)",
                charts.lollipop(inf, unit="%", colors=ecol, label_w=128, aria="Lollipop chart"),
                "World Bank annual indicators",
                "Below zero is deflation. The two ends are more than 8 points apart — the region "
                "has no single monetary-policy stance.",
                legend_items=legend)

        db = []
        for code, label in names.items():
            v, y = obs(code, "government_debt")
            if v is not None:
                db.append((label, float(v), str(y)))
        if len(db) >= 5:
            db.sort(key=lambda r: r[1], reverse=True)
            lib["debt"] = charts.figure(
                nums["debt"],
                "Central government debt, % of GDP: the largest balance sheets leave the least room",
                "(central government debt, % of GDP; latest annual observation)",
                charts.hbar(db, unit="%", highlight=db[0][0], colors=ecol, label_w=128,
                            aria="Bar chart"),
                "World Bank annual indicators",
                "Latest observation year is shown under each label. Central-government debt is "
                "annual data; definitions and the coverage of subnational debt differ by economy.",
                legend_items=legend)

        pts = []
        for code, label in names.items():
            rv, _ = obs(code, "reserves_months")
            cv, _ = obs(code, "current_account")
            if rv is None or cv is None:
                continue
            pts.append((label, float(rv), float(cv), ""))
        if len(pts) >= 5:
            lib["buffer"] = charts.figure(
                nums["buffer"],
                "External buffers: thin reserves and a current-account deficit sit bottom-left",
                "(x: reserves in months of imports; y: current account, % of GDP)",
                charts.scatter(pts, "Reserves (months of imports)", "Current account",
                               colors=ecol, aria="Scatter plot"),
                "World Bank annual indicators",
                "The shaded lower-left quadrant is doubly weak: reserves below the median and a "
                "current-account deficit. Colour = economy, the same in every chart.",
                legend_items=legend)

        rv = []
        for code, label in names.items():
            v, y = obs(code, "reserves_months")
            if v is not None:
                rv.append((label, float(v), str(y)))
        if len(rv) >= 5:
            rv.sort(key=lambda r: r[1])
            lib["reserves"] = charts.figure(
                nums["reserves"], "Reserves cover: the thin end of the buffer",
                "(months of imports; latest annual observation; thinnest first)",
                charts.hbar(rv, unit=" mo", highlight=rv[0][0], colors=ecol, label_w=128,
                            aria="Bar chart"),
                "World Bank annual indicators",
                "Months of imports covered by official reserves. A current-account surplus does "
                "not by itself build cover — compare with Figure 2.1.",
                legend_items=legend)

        un = []
        for code, label in names.items():
            v, _y = obs(code, "unemployment")
            if v is not None:
                un.append((label, float(v)))
        if len(un) >= 5:
            un.sort(key=lambda r: r[1], reverse=True)
            lib["unemployment"] = charts.figure(
                nums["unemployment"],
                "Unemployment (ILO modelled): the stress sits in buffers, not in jobs",
                "(unemployment, % of the labour force; latest annual observation)",
                charts.lollipop(un, unit="%", colors=ecol, label_w=128, aria="Lollipop chart"),
                "World Bank annual indicators (ILO modelled estimates)",
                "ILO modelled estimates, not a current labour-force survey; the latest "
                "observation year differs by economy.",
                legend_items=legend)

    try:
        import store
        latest = store.latest_market() or {}
    except Exception as exc:  # noqa: BLE001
        log.debug("en_site.latest_market_failed", error=str(exc)[:120])
        latest = {}

    yl = []
    for series in RATE_SERIES:
        lv = latest.get(series)
        v = lv.get("value") if isinstance(lv, dict) else None
        if isinstance(v, (int, float)):
            yl.append(("%s (%s)" % (SERIES_EN.get(series, series), series), round(float(v), 2)))
    if len(yl) >= 4:
        yl.sort(key=lambda r: r[1], reverse=True)
        lib["yields"] = charts.figure(
            nums["yields"],
            "Policy rates and 10-year yields: the dollar funding floor stays high",
            "(policy rate or 10-year government yield, %, latest observation per series)",
            charts.lollipop(yl, unit="%", label_w=176, value_w=56, aria="Lollipop chart"),
            "Market data feed (FRED / ECB), latest observation per series",
            "Latest observation dates differ by series; 10-year JGB and Bund yields are monthly "
            "and lag the policy rates.")

    fx = []
    for series in USD_PAIRS:
        chg = _quarter_change(series)
        if chg is not None:
            fx.append(("%s (%s)" % (SERIES_EN.get(series, series), series), round(chg, 2), ""))
    if len(fx) >= 5:
        fx.sort(key=lambda r: r[1], reverse=True)
        lib["fx_moves"] = charts.figure(
            nums["fx_moves"],
            "Regional currencies against the dollar: quarter change, %",
            "(%, change in USD per local currency over the latest ~90 days; positive = local "
            "currency weaker)",
            charts.hbar(fx, unit="%", highlight=fx[0][0], label_w=150, value_w=52,
                        aria="Bar chart"),
            "Market data feed (ECB reference rates), latest observation per series",
            "Positive = the dollar buys more local currency (local currency weaker). The "
            "comparison is the dollar leg only; it is not a trade-weighted measure.")

    try:
        lib["judgment"] = _judgment_figure(charts, rows or [], number=nums["judgment"])
    except Exception as exc:  # noqa: BLE001
        log.debug("en_site.judgment_figure_failed", error=str(exc)[:120])
        lib["judgment"] = ""
    return lib


def _en_figures():
    lib = _en_figure_library()
    return "".join(lib.get(k, "") for k in ("growth", "inflation", "buffer"))


def _macro_body(weekly, jrows, figures="", quarterly=None, extras=None, jfigure=""):
    """10+3 Macro Research, following the Chinese macro page framework.

    定调 (am-lede) → 判断记分卡台账 (mh-journal, with the judgement-life figure) → 图证
    (am-figs) → 深读 (am-read cards for the weekly and the quarterly) → 区域汇率与风险信号
    (am-fx) → 口径 (am-notes). The quarterly report belongs to this page: it is not a separate
    nav item on the Chinese site either.
    """
    extras = extras or {}
    quarterly = quarterly or {}
    body = []
    # ---- 1. 定调: kicker, thesis, deck, KPIs, meta links ----
    if weekly or quarterly:
        body.append('<section class="am-lede">')
        if weekly:
            body.append('<p class="am-kicker">10+3 REGIONAL MACRO RESEARCH · %s</p>'
                        % _e(weekly.get("day") or ""))
            if weekly.get("headline"):
                body.append(_call_html(weekly["headline"]))
            if weekly.get("deck"):
                body.append('<p class="am-deck">%s</p>' % _e(weekly["deck"]))
        tiles = []
        if jrows:
            probs = [j["prob"] for j in jrows if isinstance(j.get("prob"), (int, float))]
            sub = ("probabilities %g–%g%%" % (min(probs), max(probs))) if probs else "this edition"
            tiles.append((str(len(jrows)), "judgements", sub))
        if extras.get("series"):
            tiles.append((str(extras["series"]), "market series",
                          "rates / FX / risk / commodities"))
        if quarterly:
            tiles.append((str(quarterly.get("label") or ""), "quarterly research",
                          "10+3 Regional Quarterly Report"))
        if tiles:
            body.append('<div class="am-kpis">%s</div>' % "".join(
                '<div class="am-kpi"><b>%s</b><span>%s</span><small>%s</small></div>'
                % (_e(v), _e(l), _e(s)) for v, l, s in tiles))
        meta = []
        if weekly and weekly.get("range"):
            meta.append(_e(weekly["range"]))
        if weekly and weekly.get("day"):
            meta.append('<a href="%s">This week’s full report</a>'
                        % href("/en/macro-weekly/%s.html" % weekly["day"]))
        if quarterly and quarterly.get("day"):
            meta.append('<a href="%s">Quarterly research</a>'
                        % href("/en/quarterly/%s.html" % quarterly["day"]))
        if meta:
            body.append('<p class="am-meta">%s</p>' % " · ".join(meta))
        body.append('</section>')

    # ---- 2. 判断记分卡台账 ----
    if jrows:
        body.append('<section class="mh-journal" id="journal">')
        body.append('<div class="mh-hero-top"><h2>Judgement scorecard</h2>'
                    '<span class="mh-range">Settled from market data · scored with Brier</span></div>')
        body.append('<p class="mh-jlede">Each weekly edition carries 3–4 numbered J judgements '
                    'with a probability, a horizon and a falsifier, bound to a machine-readable '
                    'settlement proposition (e.g. <code>USDJPY ≤ 158 @2027-01-20</code>). The '
                    'system settles them against the named market series on the due date — no '
                    'human in the loop — and the hit rate and Brier scores are public.</p>')
        if jfigure:
            body.append(jfigure)
        rows_html = []
        for j in jrows:
            rows_html.append(
                '<tr><td class="en-id">%s</td><td>%s</td><td class="en-num">%s%%</td>'
                '<td class="en-spec">%s</td><td class="en-due">%s</td>'
                '<td class="en-status">%s</td></tr>'
                % (_e(j["id"]), _e(j["claim"]),
                   _e("%g" % j["prob"]) if isinstance(j.get("prob"), (int, float)) else "—",
                   _e(j["spec"]), _e(j["due"]), _e(j["status"])))
        body.append(
            '<div class="macro-table-wrap" role="region" aria-label="Judgement scorecard" tabindex="0">'
            '<table class="en-table"><thead><tr><th>#</th><th>Judgement</th><th>Prob.</th>'
            '<th>Settlement proposition</th><th>Due</th><th>Status</th></tr></thead>'
            '<tbody>%s</tbody></table></div>' % "".join(rows_html))
        fals = [j for j in jrows if j.get("falsify")]
        if fals:
            body.append('<h3>What would prove each judgement wrong</h3><ul>')
            for j in fals:
                body.append('<li><strong>%s</strong> — %s</li>' % (_e(j["id"]), _e(j["falsify"])))
            body.append('</ul>')
        body.append(
            '<p class="note">Settlement basis: the last observation on or before the due date '
            '(up to seven days back) is compared with the threshold; range propositions check '
            'whether the reading falls inside the band. No usable observation is marked '
            'unresolvable — the system does not guess or backfill. Brier is lower-is-better '
            '(0.25 ≈ a coin flip).</p>')
        body.append('</section>')

    # ---- 3. 图证 ----
    if figures:
        body.append('<section class="am-figs"><div class="am-sec-h"><span>Charts</span>'
                    '<span class="am-sec-r">Data behind this edition’s judgements</span></div>'
                    '%s</section>' % figures)

    # ---- 4. 深读 (weekly + quarterly read-in-full cards) ----
    body.append(_read_cards(weekly, quarterly))

    # ---- 5. 区域汇率与风险信号 ----
    fx = _en_fx_panel()
    if fx:
        body.append('<section class="am-fx" id="fx"><div class="am-sec-h">'
                    '<span>Regional FX and risk signals</span>'
                    '<span class="am-sec-r">6 currencies · 1w / 1m / 3m change</span></div>'
                    '%s</section>' % fx)

    # ---- 6. 口径 ----
    body.append(_en_notes())
    return "".join(body)


def _track_body(rows, state, jrows=None):
    summ = {"settled": state.get("settled"), "brier": state.get("brier"), "open": state.get("open")}
    tiles = []
    if summ.get("settled") is not None:
        tiles.append((str(summ["settled"]), "sub-forecasts settled", "from the ledger"))
    if isinstance(summ.get("brier"), (int, float)):
        tiles.append(("%.3f" % summ["brier"], "mean Brier score", "lower is better; 0.25 = coin flip"))
    if summ.get("open") is not None:
        tiles.append((str(summ["open"]), "sub-forecasts open", "not yet due"))
    if state.get("avg_structural"):
        tiles.append(("%s" % state["avg_structural"], "mean structure score", "out of 100"))
    tiles_html = "".join(
        '<div class="am-kpi"><b>%s</b><span>%s</span><small>%s</small></div>'
        % (_e(v), _e(l), _e(s)) for v, l, s in tiles)
    body = ['<p class="lede">Every sub-forecast geointel has written, and what happened when its '
            'settlement date arrived. The system settles them from market data — no human in the '
            'loop — and scores each one with a Brier score.</p>']
    if tiles_html:
        body.append('<div class="am-kpis">%s</div>' % tiles_html)
    if rows:
        body.append('<h2>Sub-forecast ledger</h2>')
        body.append('<p>Each decision memo carries 3–5 binary propositions bound to one daily market '
                    'series. A row is settled from the last observation on or before its due date. '
                    '“Occurred” means the proposition came true — the Brier score measures whether '
                    'the stated probability was right.</p>')
        settled = [r for r in rows if r.get("settled")]
        open_rows = [r for r in rows if not r.get("settled")]
        settled.sort(key=lambda r: str((r.get("settled") or {}).get("settled_at") or ""), reverse=True)
        open_rows.sort(key=lambda r: str(r.get("due") or ""))
        trs = []
        for r in settled + open_rows:
            s = r.get("series") or ""
            prop = "%s (%s) %s %s" % (_series_label(s), s, OPS_EN.get(r.get("op"), r.get("op")),
                                      _fmt_series(s, r.get("thr")))
            st = r.get("settled")
            if st and st.get("status") == "resolved":
                outcome = "Occurred" if st.get("occurred") else "Did not occur"
                brier = "%.3f" % (st.get("brier") or 0)
            elif st:
                outcome, brier = "Unresolvable", "—"
            else:
                dl = r.get("days_left")
                outcome = ("Open · %d days left" % dl) if isinstance(dl, int) and dl >= 0 else "Open"
                brier = "—"
            cur = "—"
            if r.get("cur") is not None:
                cur = "%s <small>%s</small>" % (_e(_fmt_series(s, r["cur"])),
                                                _e(str(r.get("cur_date") or "")[5:]))
            trs.append(
                '<tr><td>%s</td><td class="en-num">%s%%</td><td class="en-num">%s</td>'
                '<td class="en-due">%s</td><td class="en-status">%s</td>'
                '<td class="en-num">%s</td></tr>'
                % (_e(prop), _e("%g" % r.get("prob", "")), cur, _e(str(r.get("due") or "")),
                   _e(outcome), _e(brier)))
        body.append(
            '<div class="macro-table-wrap" role="region" aria-label="Sub-forecast ledger" tabindex="0">'
            '<table class="en-table"><thead><tr><th>Proposition</th><th>Prob.</th><th>Current</th>'
            '<th>Due</th><th>Outcome</th><th>Brier</th></tr></thead><tbody>%s</tbody></table></div>'
            % "".join(trs))
    if jrows:
        body.append('<h2>Weekly judgement ledger (English edition)</h2>')
        body.append('<p>The English weekly edition writes its own judgement scorecard. Each row '
                    'is settled by the system on its due date against the named market series and '
                    'scored with a Brier score, exactly like the sub-forecasts above.</p>')
        jr = []
        for j in jrows:
            jr.append('<tr><td class="en-id">%s</td><td>%s</td><td class="en-num">%s%%</td>'
                      '<td class="en-spec">%s</td><td class="en-due">%s</td>'
                      '<td class="en-status">%s</td></tr>'
                      % (_e(j["id"]), _e(j["claim"]),
                         _e("%g" % j["prob"]) if isinstance(j.get("prob"), (int, float)) else "—",
                         _e(j["spec"]), _e(j["due"]), _e(j["status"])))
        body.append(
            '<div class="macro-table-wrap" role="region" aria-label="Weekly judgement ledger" '
            'tabindex="0"><table class="en-table"><thead><tr><th>#</th><th>Judgement</th>'
            '<th>Prob.</th><th>Settlement proposition</th><th>Due</th><th>Status</th></tr>'
            '</thead><tbody>%s</tbody></table></div>' % "".join(jr))
    body.append(
        '<h2>How the scoring works</h2>'
        '<p><strong>Brier = (1/N) × Σ (pᵢ − oᵢ)²</strong>, where p is the probability stated and o is '
        '1 if the proposition occurred, 0 otherwise. Lower is better; 0.25 is the score of an honest '
        'coin flip at p = 50%%. A row that cannot be settled from available observations is marked '
        'unsettled — the system does not guess.</p>'
        '<p>Scenario outcomes are reviewed by a human on the review date (the system does not '
        'decide “what happened” for natural-language scenarios); those reviews and the structural '
        'scores of the memos are on the Chinese <a href="%s">track record</a> and '
        '<a href="%s">calibration</a> pages.</p>'
        % (href("/track-record.html"), href("/calibration.html")))
    return "".join(body)


def _methodology_body():
    return (
        '<p class="lede">geointel is a verifiable macro forecasting and calibration intelligence '
        'system, not a news aggregator. It reads public material every day, writes probabilistic '
        'judgements across eight global pillars and the 14 economies of the 10+3 region, pins '
        'each one to a settlement date, and settles it. These are the rules.</p>'

        '<h2>1. What a judgement looks like</h2>'
        '<p>Each decision memo answers one question in nine fixed sections: question and boundaries; '
        'known facts; key uncertainties; scenarios and probabilities; options assessed; recommended '
        'action and triggers; counter-evidence and falsifiers; review date; historical-cycle '
        'comparison. Scenarios must be mutually exclusive and sum to 100. Recommendations must be '
        'actionable — “monitor closely” is not allowed. Every trigger states an observable indicator, '
        'a threshold and the action it commits to.</p>'

        '<h2>2. Only what is in the material</h2>'
        '<p>Every fact and every scenario observation carries a material number [n] that resolves at '
        'the end of the memo to a source, a date and the original link. When the material is '
        'insufficient the memo says so instead of filling the gap. The hard-data table (rates, FX) '
        'is the only admissible source of market levels, and numbers in the memo must match it. A '
        'deterministic grounding check flags numbers in the known-facts and historical-comparison '
        'sections that cannot be found in the retrieved material, trigger thresholds or hard-data '
        'table. Flagged figures are kept in the record for audit.</p>'

        '<h2>3. Probabilities, not adjectives</h2>'
        '<p>“May” and “might” are not judgements. Memos carry scenario probabilities, triggers, '
        'falsifiers and a review date. When a new version of a question is written, the previous '
        'version’s scenarios and probabilities are given to the model, and the new version must '
        'explain why each probability went up, down or stayed unchanged, and on what evidence. '
        'Probabilities cannot be reinvented from scratch each time.</p>'

        '<h2>4. Settlement</h2>'
        '<p>On the review date a human records what actually happened — the system does not guess. '
        'The memo is then scored with a Brier score: Brier = (1/N) × Σ(pᵢ − oᵢ)², lower is better; '
        'whether the highest-probability scenario occurred is recorded too. If the actual path is not '
        'among the listed scenarios it is recorded as a scenario-coverage failure: missing a '
        'possibility is worse than putting a low probability on it. Hits and misses both stay on '
        'the public track record.</p>'

        '<h2>5. Sub-forecasts — settled by the system</h2>'
        '<p>Each memo also carries 3–5 binary propositions bound to a single daily market series '
        '(7 / 30 / 90 days). They settle automatically on their due date from the last observation '
        'on or before it, and are scored with a Brier score. No human is in the loop. This is the '
        'fastest, hardest part of the record.</p>'

        '<h2>6. How triggers are monitored</h2>'
        '<p>Two kinds of trigger. Keyword (“count”) triggers count matching items; keywords are '
        'decomposed into actor × action × object groups (any within a group, all groups) with '
        'exclusions. Value triggers bind a market series and a comparison operator. After keyword '
        'screening, a model may verify each hit semantically; when the check is unavailable the '
        'alert falls back to the rule and is marked “unverified” — it is never silently dropped. '
        'Only questions currently in force produce alerts.</p>'

        '<h2>7. 10+3 macro monitoring</h2>'
        '<p>The regional board covers the 13 members of 10+3 — the ten ASEAN economies plus China, '
        'Japan and Korea. Hong Kong SAR is followed as a separately listed economy: it is not a '
        'member and its data are not merged with the mainland’s. The design borrows AMRO’s public '
        'monitoring framework (country vulnerability, regional spillovers, financial and fiscal '
        'risk, thematic work); this is an independent automated research aid, not AMRO and not a '
        'claim to cover its full mandate. Institutional material comes from AMRO and the ASEAN '
        'Secretariat. The annual comparison table uses the World Bank Indicators API: real GDP '
        'growth, CPI inflation, current account (%% of GDP), reserves in months of imports, '
        'ILO-modelled unemployment, central government debt (%% of GDP). These are annual, not '
        'real-time; latest observation years differ by economy, and missing values are not filled '
        'with zeros or read as low risk. The weekly report builds a numbered evidence pack from the '
        'past seven days of public intelligence and structured data, and uses open-economy macro, '
        'external vulnerability, fiscal space, monetary-policy trade-offs and regional-spillover '
        'frameworks to explain transmission. Reports with a failed citation check or uncited '
        'paragraphs are refused.</p>'

        '<p>The quarterly 10+3 Regional Quarterly Report follows the AMRO AREO format: highlights, '
        'four chapters, a quarterly judgement scorecard (Q1..Qn), an appendix of World Bank '
        'indicators and a numbered evidence index. It is written in English from English '
        'originals — English news titles, World Bank indicator names and market series — and its '
        'judgements pass the same citation, polarity and scale checks as the weekly.</p>'

        '<h2>8. Knowledge base</h2>'
        '<p>Terminology and thematic frameworks come from external references. Automatically '
        'maintained entries on institutions and indicators only accept facts that can be verified '
        'verbatim in the quoted source: the citation must exist, and numbers and dates in the fact '
        'must appear in the cited material. Edits that touch a number are marked “pending review”. '
        'Correct beats comprehensive.</p>'

        '<h2>9. Limitations</h2>'
        '<p>The system went live in November 2026; the first memos reach their review date from '
        'mid-December 2026. Until enough outcomes accumulate, calibration statements rest on '
        'structural scores and process indicators only — no claim about accuracy is made. Material '
        'comes from public RSS and official releases and is bounded by source availability. Keyword '
        'triggers miss synonyms; model verification reduces false positives but does not remove '
        'them. Where this page and the code disagree, the code and its tests win.</p>'

        '<p class="note">The Chinese methodology page is at <a href="%s">方法论</a>. '
        'English pages are a condensed edition of the Chinese site; the full archive of daily '
        'briefs, decision memos and evidence indexes is in Chinese.</p>' % href("/methodology.html")
    )


# ------------------------------------------------------------------ build
def build(out_dir=None, site_dir=None):
    """Write the five English pages (plus report archives) into <site_dir>/en/."""
    site = site_dir or os.path.join(HERE, "docs")
    state = _state()
    weekly = _weekly()
    jrows, report_day = _journal()
    ledger = _ledger()

    en_dir = os.path.join(site, "en")
    os.makedirs(en_dir, exist_ok=True)
    wk_dir = os.path.join(en_dir, "macro-weekly")
    os.makedirs(wk_dir, exist_ok=True)
    q_dir = os.path.join(en_dir, "quarterly")
    os.makedirs(q_dir, exist_ok=True)

    def _write(name, html_text):
        with open(os.path.join(en_dir, name), "w", encoding="utf-8") as f:
            f.write(html_text)

    # English weekly full pages + archive (native English markdown -> html)
    wk_names = _weekly_files()
    wk_meta = []
    for name in wk_names:
        day = name[:-3]
        try:
            with open(os.path.join(EN_WEEKLY_DIR, name), encoding="utf-8") as f:
                md = f.read()
        except OSError as exc:
            log.warn("en_site.weekly_page_unreadable", day=day, error=str(exc)[:160])
            continue
        head, deck, rng = _parse_weekly(md)
        wk_meta.append((day, head))
        body = ('<p class="note"><a href="%s">← All English editions</a> · '
                '<a href="%s">10+3 Macro</a></p>' % (href("/en/macro-weekly/index.html"),
                                                    href("/en/macro.html"))
                + _en_report_html(md))
        with open(os.path.join(wk_dir, day + ".html"), "w", encoding="utf-8") as f:
            f.write(site_shell.page(
                "10+3 Weekly Macro Research", "week ending %s" % day, body, "macro",
                big=False, lang="en", urlpath="/en/macro-weekly/%s.html" % day,
                description="10+3 weekly macro research, %s: %s" % (day, head or "English edition")))
    if wk_names:
        rows_html = "".join(
            '<li><a href="%s">%s</a> <span class="note">%s</span></li>'
            % (href("/en/macro-weekly/%s.html" % day), _e(day), _e(head))
            for day, head in reversed(wk_meta))
        with open(os.path.join(wk_dir, "index.html"), "w", encoding="utf-8") as f:
            f.write(site_shell.page(
                "10+3 Weekly Macro Research — archive", "English editions · weekly",
                '<p class="lede">Every English edition of the 10+3 weekly macro research, newest '
                'first. Each edition is written directly in English from the English originals '
                'of the collected material.</p><ul class="index-list">%s</ul>' % rows_html,
                "macro", big=False, lang="en", urlpath="/en/macro-weekly/index.html",
                description="Archive of the English 10+3 weekly macro research editions."))

    # English quarterly report: dated pages, archive and /en/quarterly.html (nav target)
    q_meta = []
    for name in reversed(_quarterly_files()):
        day = name[:-3]
        try:
            with open(os.path.join(EN_QUARTERLY_DIR, name), encoding="utf-8") as f:
                md = f.read()
        except OSError as exc:
            log.warn("en_site.quarterly_unreadable", day=day, error=str(exc)[:160])
            continue
        q_meta.append((day, _quarter_label(day), _parse_quarterly(md), md))
    quarterly = None
    if q_meta:
        day, label, parsed, first_md = q_meta[0]
        chinese = ""
        if os.path.exists(os.path.join(site, "quarterly", day + ".html")):
            chinese = "/quarterly/%s.html" % day
        elif os.path.exists(os.path.join(site, "quarterly", "index.html")):
            chinese = "/quarterly/index.html"
        quarterly = {"day": day, "label": label, "highlights": parsed["highlights"],
                     "n_src": parsed["n_src"], "chinese_url": chinese,
                     "title": parsed.get("title") or "",
                     "parsed": parsed, "md": first_md}
        for d, lab, par, text in q_meta:
            c_url = ("/quarterly/%s.html" % d
                     if os.path.exists(os.path.join(site, "quarterly", d + ".html")) else None)
            body = _quarterly_page_body(d, lab, par, text, c_url)
            dtitle = par.get("title") or ""
            with open(os.path.join(q_dir, d + ".html"), "w", encoding="utf-8") as f:
                f.write(site_shell.page(
                    "10+3 Regional Quarterly Report", "%s · Quarterly research" % lab, body,
                    "macro", big=False, lang="en",
                    urlpath="/en/quarterly/%s.html" % d,
                    doc_title=("%s · 10+3 Regional Quarterly Report · geointel" % dtitle)
                    if dtitle else None,
                    description="10+3 Regional Quarterly Report %s: cycle position, economy "
                                "divergence, special topic and quarterly judgements." % lab))
    rows_html = "".join(
        ('<li><a href="%s">%s · %s</a> <span class="note">10+3 Regional Quarterly Report · '
         'published %s · %d evidence items</span></li>'
         % (href("/en/quarterly/%s.html" % d), _e(lab), _e(par["title"]), _e(d), par["n_src"]))
        if par.get("title") else
        ('<li><a href="%s">%s</a> <span class="note">10+3 Regional Quarterly Report · '
         'published %s · %d evidence items</span></li>'
         % (href("/en/quarterly/%s.html" % d), _e(lab), _e(d), par["n_src"]))
        for d, lab, par, _t in q_meta)
    with open(os.path.join(q_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(site_shell.page(
            "10+3 Regional Quarterly Report — archive", "English editions · quarterly",
            '<p class="lede">Every English edition of the 10+3 Regional Quarterly Report. '
            'Each edition is written directly in English from the English originals: '
            'highlights, four chapters, a quarterly judgement scorecard, appendix tables and '
            'an evidence index.</p><ul class="index-list">%s</ul>'
            % (rows_html or "<li>No editions yet.</li>"),
            "macro", big=False, lang="en", urlpath="/en/quarterly/index.html",
            description="Archive of the English 10+3 Regional Quarterly Report editions."))

    # The quarterly report lives inside the 10+3 Macro page; a standalone /en/quarterly.html
    # is not a nav destination (the Chinese site has no /quarterly.html either).
    stale_q = os.path.join(en_dir, "quarterly.html")
    if os.path.exists(stale_q):
        try:
            os.remove(stale_q)
            log.info("en_site.stale_quarterly_page_removed", path=stale_q)
        except OSError as exc:
            log.warn("en_site.stale_quarterly_remove_failed", error=str(exc)[:160])

    _write("index.html", site_shell.page(
        "geointel", "Verifiable macro intelligence · settled on schedule",
        _home_body(state, weekly, quarterly), "home", big=False, lang="en",
        description="geointel is a verifiable macro forecasting and calibration intelligence "
                    "system: probabilities stated in advance, settled by machine on schedule, "
                    "scored in public, errors folded back into the next judgement.",
        urlpath="/en/index.html"))

    figlib = _en_figure_library(jrows)
    figures = "".join(figlib.get(k, "") for k in ("growth", "inflation", "buffer"))
    _write("macro.html", site_shell.page(
        "10+3 Macro Research", "Report · judgements · data · intelligence",
        _macro_body(weekly, jrows, figures, quarterly, {"series": _series_count()},
                    figlib.get("judgment", "")),
        "macro", big=False, lang="en",
        description="A weekly, evidence-grounded read on the 10+3 region: growth, inflation, "
                    "external buffers, financial conditions, and falsifiable judgements with "
                    "settlement dates.",
        urlpath="/en/macro.html"))

    _write("track-record.html", site_shell.page(
        "Track record", "Brier · settled · on the record",
        _track_body(ledger, state, jrows), "track-record", big=False, lang="en",
        description="Every sub-forecast geointel has written, what happened when it settled, and "
                    "its Brier score.",
        urlpath="/en/track-record.html"))

    _write("methodology.html", site_shell.page(
        "Methodology", "Judgement on record, settled on schedule",
        _methodology_body(), "methodology", big=False, lang="en",
        description="How geointel — a verifiable macro forecasting and calibration intelligence "
                    "system — writes, checks and settles probabilistic judgements.",
        urlpath="/en/methodology.html"))

    return {"en_pages": 4, "weekly": bool(weekly), "quarterly": bool(q_meta),
            "jrows": len(jrows), "ledger_rows": len(ledger)}


if __name__ == "__main__":
    print(build())
