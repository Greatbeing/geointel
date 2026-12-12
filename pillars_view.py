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


def group(decision_entries, score_rows, items, qp):
    """返回 {pillar: {judgements, reviewed, hits, briers, materials}}，不含 offtopic。"""
    out = {p: {"judgements": [], "reviewed": 0, "hits": 0, "briers": [], "materials": []}
           for p in taxonomy.PILLARS if p != "offtopic"}
    for e in decision_entries or []:
        p = qp.get(_slug(e.get("name")))
        if p in out:
            out[p]["judgements"].append(e)
    for r in score_rows or []:
        p = qp.get(_slug(r.get("memo")))
        o = r.get("outcome")
        if p in out and o:
            out[p]["reviewed"] += 1
            out[p]["hits"] += 1 if o.get("top_hit") else 0
            if isinstance(o.get("brier"), (int, float)):
                out[p]["briers"].append(o["brier"])
    for it in items or []:
        p = taxonomy.pillar_of(it)
        if p in out:
            out[p]["materials"].append(it)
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
            parts.append('<ul class="items">' + "".join(
                '<li><a href="%s">%s</a> <span class="src">%s · %s</span></li>' % (
                    html.escape(it.get("link") or "#"), html.escape(it.get("title") or ""),
                    html.escape(it.get("source") or ""), html.escape((it.get("published") or "")[:10]))
                for it in mats) + "</ul>")
        else:
            parts.append("<p>暂无。</p>")
    return "".join(parts)


def summary_line(groups):
    covered = sum(1 for g in groups.values() if g["judgements"])
    return "%d 条主线 · %d 条已有判断" % (len(groups), covered)
