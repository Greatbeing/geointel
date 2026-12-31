"""render.decisions -- 决策备忘录页面相关的小工具（版本导航、材料出处）。

含 decisions/*.html 与 decisions.html 索引页的构建函数。
"""
import html
import os
import re

from md import md2html
from site_paths import href
from site_shell import page

from .common import _source_name, frontmatter, load_json, pkg, write
from .digest import strip_data_blocks, strip_lede, strip_ops

CONFIDENCE_CN = {"low": "低", "medium": "中", "high": "高"}


def _memo_nav_section(name, slug, by_slug):
    """同题前后衔接：上一版（更早日期）与下一版（更新日期），避免读完一版就断链。"""
    versions = by_slug.get(slug) or []
    names = [v[0] for v in versions]  # 倒序：最新在前
    try:
        idx = names.index(name)
    except ValueError:
        return ""
    left = ""
    if idx + 1 < len(names):
        prev_name = names[idx + 1]
        left = ('<div class="prev"><span class="label">上一版</span>'
                '<a href="%s">%s</a></div>'
                % (href("/decisions/%s.html" % prev_name),
                   html.escape(prev_name[:10])))
    right = ""
    if idx > 0:
        next_name = names[idx - 1]
        right = ('<div class="next"><span class="label">下一版</span>'
                 '<a href="%s">%s</a></div>'
                 % (href("/decisions/%s.html" % next_name),
                    html.escape(next_name[:10])))
    if not left and not right:
        return ""
    return ('<nav class="memo-nav" aria-label="同题历次版本">%s%s</nav>'
            % (left or "<div></div>", right or "<div></div>"))


def materials_section(extra):
    """备忘录尾部的「材料出处」清单：编号 → 原文链接 + 来源 + 日期。

    extra["materials"] 由 decide.py 落盘（编号/标题/来源/发布日期/链接）。
    没有该字段（旧备忘录）返回空串，页面不出现空节。
    """
    mats = extra.get("materials")
    if not isinstance(mats, list) or not mats:
        return ""
    items = []
    for m in mats:
        if not isinstance(m, dict):
            continue
        n = m.get("n")
        link = (m.get("link") or "").strip()
        original_title = str(m.get("title") or "").strip()
        try:
            import translate as _translate
            title = _translate.load_cache().get(original_title) or original_title
        except Exception:
            title = original_title
        title_attr = (' title="%s"' % html.escape(original_title)) if title != original_title else ""
        src = str(_source_name(str(m.get("source") or "").strip())).strip()
        day = str(m.get("published") or "").strip()
        bits = [b for b in (src, day) if b]
        note = "，".join(bits)
        if link:
            inner = '<a href="%s" rel="nofollow"%s>%s</a>' % (html.escape(link, quote=True),
                                                               title_attr, html.escape(title or link))
        else:
            inner = html.escape(title or "（无标题）")
        items.append(
            '<li><span class="mat-n">[%s]</span> %s%s</li>'
            % (html.escape(str(n)), inner,
               ' <span class="src">（%s）</span>' % html.escape(note) if note else ""))
    if not items:
        return ""
    return ('<details class="mat-details"><summary>材料出处（%d 条）</summary>'
            '<ul class="index-list mat-list">' % len(items) +
            "".join(items) + "</ul></details>")


def build_decision_pages(decisions, scores, kbl, lv_rows=None):
    """写 decisions/*.html 与 decisions.html；返回 (decision_entries, all_questions)。"""
    lv = pkg()._lv
    rows_lv = lv_rows or []
    decision_entries = []
    seen_slugs = set()
    all_questions = {}
    # 同题版本链（倒序）：先扫一遍文件名分组，详情页底部才能挂上一版/下一版，
    # 避免读完最新版就无路可退、或读旧版找不到更新版。
    by_slug = {}
    for _p in decisions:
        _n = os.path.splitext(os.path.basename(_p))[0]
        _m = re.match(r"^(\d{4}-\d\d-\d\d)-(.+)$", _n)
        _slug = _m.group(2) if _m else _n
        by_slug.setdefault(_slug, []).append((_n, _m.group(1) if _m else ""))
    for _slug in by_slug:
        by_slug[_slug].sort(reverse=True)
    for path in decisions:
        name = os.path.splitext(os.path.basename(path))[0]
        meta, body = frontmatter(path)
        extra = load_json(path[:-3] + ".json")
        question = meta.get("question") or extra.get("question") or name
        all_questions[name] = question
        day = name[:10] if re.match(r"^\d{4}-\d\d-\d\d", name) else ""
        conf_raw = str(extra.get("confidence") or "").strip()
        conf = CONFIDENCE_CN.get(conf_raw.lower(), conf_raw)
        under = []
        if conf:
            under.append("置信度 %s" % conf)
        if name in scores:
            under.append("结构分 %s/100" % scores[name])
        if isinstance((extra.get("analysis") or {}).get("score"), (int, float)):
            under.append("分析分 %s/100" % extra["analysis"]["score"])
        if extra.get("review_date"):
            under.append("复盘 %s" % extra["review_date"])
        if meta.get("horizon_days"):
            under.append("视界 %s 天" % meta["horizon_days"])
        _m2 = re.match(r"^\d{4}-\d\d-\d\d-(.+)$", name)
        _slug = _m2.group(1) if _m2 else name
        _lv_top = ""
        if lv:
            try:
                _lv_top = lv.thesis_html(extra.get("thesis"))
                _mine = [r for r in rows_lv if r["memo"] == name]
                if _mine:
                    _lv_top += "<h2>子预测（自动结算）</h2>" + lv.forecast_table(_mine, href("/decisions/"))
            except Exception:  # noqa: BLE001
                _lv_top = ""
        _body_html = (_lv_top + kbl(md2html(strip_data_blocks(strip_ops(strip_lede(body))))) +
                      '<p class="note">—— 正文完 ——</p>' +
                      materials_section(extra) +
                      _memo_nav_section(name, _slug, by_slug))
        write(os.path.join("decisions", name + ".html"),
              page(question, "决策备忘录", _body_html, "decisions",
                   under=under, big=False))
        # 旧日期的备忘录页面保留（可回看同一问题此前的判断），
        # 但索引只列每个 slug 的最新一条，否则周度重跑后首页会重复堆叠。
        m = re.match(r"^\d{4}-\d\d-\d\d-(.+)$", name)
        slug = m.group(1) if m else name
        if slug in seen_slugs:
            continue
        seen_slugs.add(slug)
        decision_entries.append({
            "name": name, "question": question, "day": day,
            "conf": conf, "score": scores.get(name), "extra": extra,
            "url": href("/decisions/" + name + ".html"),
        })

    # 决策索引：按日期倒序列出全部版本（不只每题最新一版）——
    # 判断留痕要能顺着日期看，缺日期会让人以为漏发了判断。
    latest_names = {e["name"] for e in decision_entries}
    all_entries = []
    for path in decisions:
        name = os.path.splitext(os.path.basename(path))[0]
        meta, _body = frontmatter(path)
        extra = load_json(path[:-3] + ".json")
        question = meta.get("question") or extra.get("question") or name
        day = name[:10] if re.match(r"^\d{4}-\d\d-\d\d", name) else ""
        conf_raw = str(extra.get("confidence") or "").strip()
        all_entries.append({
            "name": name, "question": question, "day": day, "extra": extra,
            "conf": CONFIDENCE_CN.get(conf_raw.lower(), conf_raw),
            "score": scores.get(name),
            "url": href("/decisions/" + name + ".html"),
            "is_latest": name in latest_names,
        })
    all_entries.sort(key=lambda e: (e["day"] or "", e["name"]), reverse=True)
    rows, old_rows = [], []
    for e in all_entries:
        note = []
        if e["conf"]:
            note.append("置信度 %s" % html.escape(e["conf"]))
        if e.get("score") is not None:
            note.append("结构分 %s/100" % e["score"])
        scen = e["extra"].get("scenarios") or []
        if scen:
            top = max(scen, key=lambda s: s.get("prob") or 0)
            note.append("主情景 %s %s%%" % (html.escape(str(top.get("name", ""))), top.get("prob", "")))
        if e["extra"].get("review_date"):
            note.append("复盘 %s" % e["extra"]["review_date"])
        if not e.get("is_latest"):
            note.append("旧版")
        li = (
            '<li><div class="when">%s</div><div><p class="what"><a href="%s">%s</a></p>'
            '<p class="note">%s</p></div></li>'
            % (html.escape(e["day"] or "—"), e["url"], html.escape(e["question"]),
               " · ".join(note) or "—"))
        (rows if e.get("is_latest") else old_rows).append(li)
    total_memos = len(decisions)
    latest_n = len(decision_entries)
    # 主列表只放「每题最新一版」：以前 53 版平铺，同一题出现 8 次，看起来就是重复循环。
    # 旧版不删——折叠在页尾，判断留痕仍在（每篇备忘录底部也有上一版/下一版链）。
    old_html = ""
    if old_rows:
        old_html = ('<details class="dec-archive"><summary>历次版本 · %d 条旧版'
                    '（同一问题的历史判断，按日期倒序）</summary>'
                    '<ul class="index-list">%s</ul></details>'
                    % (len(old_rows), "".join(old_rows)))
    write("decisions.html",
          page("决策备忘录", "情景 · 概率 · 行动建议",
               '<p class="lede">每个条目只回答一个问题：边界、已知事实、关键不确定性、'
               '情景与概率、选项评估、建议动作与触发条件、反面证据、复盘日期。'
               '本页每题只列最新一版（%d 个问题）；同一问题此前的 %d 版判断折叠在页尾，'
               '每篇备忘录底部有「上一版 / 下一版」链；'
               '完整台账与到期对账见<a href="%s">预测战绩</a>。</p>'
               '<ul class="index-list">%s</ul>%s'
               % (latest_n, total_memos - latest_n, href("/track-record.html"),
                  "".join(rows) or "<li>暂无</li>", old_html),
               "decisions"))
    return decision_entries, all_questions
