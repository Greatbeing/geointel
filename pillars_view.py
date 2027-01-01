"""pillars_view.py — 全球主线视图（G5）。

按 taxonomy.PILLARS 把三类东西聚到一起：
  判断：questions.json 里标了 pillar 的问题的最新备忘录（主情景 + 复核日）
  结算：scores.jsonl 里这些问题已复盘的份数、命中、平均 Brier
  材料：近期条目经 taxonomy.pillar_of 归类后的最新几条
纯函数，不读写磁盘以外的东西；输入缺失时各块显示「暂无」，不阻断建站。
"""
import html
import json
import os
import re

import score
import taxonomy

HERE = os.path.dirname(os.path.abspath(__file__))


def question_pillars(path=None):
    """slug -> pillar；读不到返回 {}。"""
    path = path or os.path.join(HERE, "questions.json")
    try:
        with open(path, encoding="utf-8") as f:
            qs = json.load(f)
    except (OSError, ValueError):
        return {}
    if isinstance(qs, dict):
        qs = qs.get("questions", [])
    return {q["slug"]: q["pillar"] for q in qs
            if isinstance(q, dict) and q.get("slug") and q.get("pillar") in taxonomy.PILLARS}


def _slug(name):
    m = re.match(r"^\d{4}-\d\d-\d\d-(.+)$", name or "")
    return m.group(1) if m else (name or "")


# R3：信源只给候选主线，内容必须命中该主线的词才算数——否则华为芯片会进「货币政策」
PILLAR_TERMS = {
    "monetary": ("central bank", "rate cut", "rate hike", "interest rate", "policy rate", "fed", "fomc",
                 "ecb", "boj", "pboc", "bank of england", "monetary", "imf", "央行", "利率", "降息", "加息"),
    "rates": ("yield", "treasury", "bond", "gilt", "bund", "curve", "term premium", "收益率", "国债"),
    "fx": ("dollar", "yuan", "yen", "euro", "currency", "exchange rate", "forex", "rupiah", "汇率", "美元"),
    "growth_inflation": ("gdp", "inflation", "cpi", "pmi", "recession", "growth", "economy", "jobs",
                         "unemployment", "通胀", "增长", "经济"),
    "commodities": ("oil", "crude", "brent", "opec", "gas", "lng", "copper", "commodit", "energy", "原油", "能源"),
    "credit": ("credit", "spread", "default", "high yield", "junk", "lending", "bank", "loan", "liquidity",
               "volatility", "vix", "信用", "违约"),
    "fiscal_sovereign": ("debt", "sovereign", "fiscal", "budget", "deficit", "rating", "imf", "world bank",
                         "aiib", "adb", "bond issue", "restructur", "债务", "财政", "主权"),
    "trade_geo": ("tariff", "trade", "export", "sanction", "war", "ceasefire", "conflict", "supply chain",
                  "关税", "贸易", "制裁"),
}
_PUB_RE = re.compile(r"\s+[-–|]\s+[^-–|]{2,60}$")


def clean_title(t):
    """去掉 Google News 标题尾部的「 - 发布方」。"""
    return _PUB_RE.sub("", (t or "").strip())


def _on_topic(it, p):
    hay = (" " + (it.get("title") or "") + " " + (it.get("summary") or "")[:300] + " ").lower()
    for t in PILLAR_TERMS.get(p, ()):
        if t.isascii():
            if re.search(r"(?<![a-z])" + re.escape(t), hay):
                return True
        elif t in hay:
            return True
    return False


def _publisher(t):
    m = _PUB_RE.search(t or "")
    return m.group(0).strip(" -–|") if m else ""


def group(decision_entries, score_rows, items, qp):
    """返回 {pillar: {judgements, reviewed, hits, briers, materials}}，不含 offtopic。"""
    out = {p: {"judgements": [], "reviewed": 0, "hits": 0, "briers": [], "materials": []}
           for p in taxonomy.PILLARS if p != "offtopic"}
    for e in decision_entries or []:
        p = qp.get(_slug(e.get("name")))
        if p in out:
            out[p]["judgements"].append(e)
    # 只统计正式结算；提前登记（early）的演练结果不计入主线结算数字
    for r in score.formal_outcomes(score_rows):
        p = qp.get(_slug(r.get("memo")))
        o = r["outcome"]
        if p in out:
            out[p]["reviewed"] += 1
            out[p]["hits"] += 1 if o.get("top_hit") else 0
            if isinstance(o.get("brier"), (int, float)):
                out[p]["briers"].append(o["brier"])
    seen = {p: set() for p in out}
    for it in items or []:
        cands = [taxonomy.pillar_of(it)] + [p for p in PILLAR_TERMS if p != taxonomy.pillar_of(it)]
        for p in cands:
            if p in out and _on_topic(it, p):
                key = re.sub(r"\W+", "", clean_title(it.get("title")).lower())[:60]
                if key and key not in seen[p]:
                    seen[p].add(key)
                    out[p]["materials"].append(it)
                break
    for g in out.values():
        g["materials"].sort(key=lambda it: it.get("published") or "", reverse=True)
    return out


def _judgement_li(e):
    scen = (e.get("extra") or {}).get("scenarios") or []
    note = []
    if scen:
        top = max(scen, key=lambda s: s.get("prob") or 0)
        note.append("主情景 %s %s%%" % (html.escape(str(top.get("name", ""))), top.get("prob", "")))
    rd = (e.get("extra") or {}).get("review_date")
    if rd:
        note.append("复盘 %s" % html.escape(str(rd)))
    return ('<li><div class="when">%s</div><div><p class="what"><a href="%s">%s</a></p>'
            '<p class="note">%s</p></div></li>'
            % (html.escape(e.get("day") or "—"), e.get("url", "#"),
               html.escape(e.get("question") or ""), " · ".join(note) or "—"))


def body(groups, per_pillar=5):
    parts = ['<p class="lede">按全球宏观主线汇总：每条主线下的最新判断、到期结算和近期材料。'
             '判断来自问题集，结算来自预测战绩台账，材料按信源与类别自动归入主线。</p>']
    for p, label in taxonomy.PILLARS.items():
        if p not in groups:
            continue
        g = groups[p]
        if g["reviewed"]:
            mb = sum(g["briers"]) / len(g["briers"]) if g["briers"] else None
            settle = "已复盘 %d 份 · 主情景命中 %d/%d · 平均 Brier %s" % (
                g["reviewed"], g["hits"], g["reviewed"], "%.3f" % mb if mb is not None else "—")
        else:
            settle = "尚无到期结算"
        parts.append('<h2 id="%s">%s</h2>' % (p, html.escape(label)))
        parts.append('<p class="note" style="text-indent:0">%s · 材料 %d 条</p>'
                     % (settle, len(g["materials"])))
        parts.append("<h3>判断</h3>")
        if g["judgements"]:
            parts.append('<ul class="index-list">' + "".join(_judgement_li(e) for e in g["judgements"]) + "</ul>")
        else:
            parts.append("<p>暂无备忘录。</p>")
        parts.append("<h3>近期材料</h3>")
        mats = g["materials"][:per_pillar]
        if mats:
            parts.append('<ul class="items">' + "".join(_mat_li(it) for it in mats) + "</ul>")
        else:
            parts.append("<p>材料不足。</p>")
    return "".join(parts)


def _zh(title):
    try:
        import translate
        return translate.load_cache().get(title) or title
    except Exception:  # noqa: BLE001
        return title


def _mat_li(it):
    raw = it.get("title") or ""
    shown = clean_title(_zh(raw)) or clean_title(raw)
    pub = _publisher(raw) or (it.get("source") or "")
    return ('<li><a href="%s" title="%s">%s</a> <span class="src">%s · %s</span></li>' % (
        html.escape(it.get("link") or "#"), html.escape(clean_title(raw)), html.escape(shown),
        html.escape(pub), html.escape((it.get("published") or "")[:10])))


def summary_line(groups):
    covered = sum(1 for g in groups.values() if g["judgements"])
    return "%d 条主线 · %d 条已有判断" % (len(groups), covered)
