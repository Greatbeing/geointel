"""render.digest -- 每日简报正文清洗 + 告警文本清洗的共用工具。

含每日简报页（digest/*.html）、首页（index.html）与告警页（alerts.html）的构建函数。
"""
import html
import json
import os
import re
from datetime import datetime, timezone

import log
from md import md2html
from site_paths import href
from site_shell import page

from .common import (
    _fmt_brier, _localize_citations, _source_name, _strip_publisher, cn_date, frontmatter,
    pkg, write,
)
from .macro import _macro_fx_pointer


def strip_lede(body):
    """去掉正文开头的 h1、紧随的加粗日期行和分隔线——刊头已经承担了这些信息。"""
    lines = body.split("\n")
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines) and lines[i].startswith("# "):
        i += 1
        while i < len(lines) and not lines[i].strip():
            i += 1
        if i < len(lines) and re.match(r"^\*\*.+\*\*$", lines[i].strip()):
            i += 1
            while i < len(lines) and not lines[i].strip():
                i += 1
        if i < len(lines) and lines[i].strip() in ("---", "***", "___"):
            i += 1
    return "\n".join(lines[i:])


OPS_LINE = re.compile(r"^(源状态|抓取状态|统计窗口|覆盖率)\s*[:：]")
FENCE_RE = re.compile(r"```[a-zA-Z]*\s*\n(.*?)```", re.S)


def strip_ops(text):
    """删掉生成流程留在正文里的运维行（源状态、抓取条数等），读者不需要。"""
    return "\n".join(l for l in text.split("\n") if not OPS_LINE.match(l.strip()))


def strip_regional_panel(text):
    """剥掉旧版简报里贴的「## 10+3 区域汇率」整段。

    2026-12-19 之前 digest.py 会把区域汇率表贴进每份简报，于是首页与宏观页
    同质化（宏观页内部还出现了三次）。现在该栏目只归宏观页；历史简报 md 里
    那一段在渲染时剥掉，不必重写历史文件。
    """
    out, skip = [], False
    for line in (text or "").split("\n"):
        if line.startswith("## "):
            skip = line.strip().startswith("## 10+3 区域汇率")
        if not skip:
            out.append(line)
    return "\n".join(out)


def strip_data_blocks(text):
    """备忘录末尾常带一段 JSON（情景/触发条件的机读版），页面上已有正文化表达，不再重复展示。"""
    def drop(m):
        body = m.group(1).strip()
        return "\n" if body.startswith("{") or body.startswith("[") else m.group(0)
    return FENCE_RE.sub(drop, text)


LINK_LINE = re.compile(
    r"^-\s*(\d{4}-\d{2}-\d{2})\s+(.+?)\s*（([^）]*)）\s*(https?://\S+)\s*$")


def _display_title(title):
    """页面标题显示缓存中文译文；原文留在悬停属性，模型输入不受影响。"""
    try:
        import translate
        return translate.load_cache().get(title) or title
    except Exception:
        return title


def clean_alert(text, seen):
    """告警去噪：去掉统计窗口、触发 ID、命中计数；标题与来源展示中文。"""
    # 告警真值门：历史上 value 型触发因阈值字段被数量窗口误用（如 thr=3）
    # 生成过「观测值未达标却挂突破标题」的区块。渲染时按观测值 vs 标题数值复核：
    # 不满足比较关系（含年份误读为阈值）时整块下线，不让错误标题上页面。
    text = _drop_false_value_chunks(text)
    out, skip = [], False
    for line in text.split("\n"):
        s = line.strip()

        if s.startswith("## "):
            head = re.sub(r"^##\s*\[[^\]]+\]\s*", "", s).strip()
            skip = head in seen
            seen.add(head)
            if not skip:
                out.append("## " + head)
            continue
        if skip:
            continue

        if s.startswith("统计窗口"):
            continue
        if re.match(r"^-\s*命中\s*\d+\s*条", s):
            continue
        m = re.match(r"^-\s*关联决策：.*?（(\d{4}-\d\d-\d\d-[a-z0-9-]+)）", s)
        if m:
            out.append("- 相关备忘录：{{LINK:%s}}" % m.group(1))
            continue
        if re.match(r"^-\s*关联决策：", s):
            continue
        m = LINK_LINE.match(s)
        if m:
            # 来源列展示名而非内部 id（gn-fx-rates、nikkei-asia 这类不该上页面）
            original = m.group(2)
            try:
                import translate as _tr
                shown = _tr.load_cache().get(original) or original
            except Exception:
                shown = original
            # 统一走 markdown 链接：原始 <a> 会被告警链接保护逻辑拆成三个空列表项（R4）
            link_html = "[%s](%s)" % (shown.replace("[", "（").replace("]", "）"), m.group(4))
            out.append("- %s（%s，%s）" % (link_html, _source_name(m.group(3)), m.group(1)))
            continue
        m = re.match(r"^-\s*阈值：([^；\n]+)", s)
        if m:
            out.append("- 阈值：%s" % m.group(1).strip())
            continue
        out.append(line)

    text = "\n".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return _dedupe_alert_links(text)


# 告警真值门用：解析「观测值：<日期> <值>（<SERIES> >= <n>」这类老区块
_OBS_LINE_RE = re.compile(
    r"观测值[：:]\s*(\d{4}-\d\d-\d\d)\s+([0-9]+(?:\.[0-9]+)?)")
_OBS_CMP_RE = re.compile(r"（([A-Z0-9]+)\s*(>=|<=|>|<|==)\s*([0-9]+(?:\.[0-9]+)?)")
_VALUE_OPS = {">=": lambda v, t: v >= t, "<=": lambda v, t: v <= t,
              ">": lambda v, t: v > t, "<": lambda v, t: v < t,
              "==": lambda v, t: v == t}


def _drop_false_value_chunks(text):
    """下线「标题阈值与观测值不符」的 value 型告警块。

    判据：块内含「观测值：」且标题里能抽到声称阈值时，取首个观测值与块内
    比较符阈值比较；标题阈值与比较阈值不一致、或观测值未达标，任一成立整块丢弃。
    标题里没有可识别阈值（多为人工读数块）的块不在此列，原样保留。
    """
    if not text or "观测值" not in text:
        return text
    head, *chunks = re.split(r"(?m)^## ", text)
    kept = []
    for ch in chunks:
        body = "## " + ch
        if "观测值" not in body:
            kept.append(body)
            continue
        title = ch.splitlines()[0] if ch.splitlines() else ""
        # 去掉块首 [t1] 这类编号，避免把触发器编号当成阈值
        title = re.sub(r"^\s*\[[^\]]+\]\s*", "", title)
        claimed = set()
        for m in re.finditer(r"\d+(?:\.\d+)?", title):
            v = float(m.group(0))
            if 1900 <= v <= 2099 and float(v).is_integer():
                continue  # 年份不是阈值
            tail = title[m.end():m.end() + 4]
            if re.match(r"\s*(个|条|次|日|天|月|年|家|份)", tail):
                continue  # 计数类数字（连续 3 日、3 条）不是比较阈值
            claimed.add(v)
        obs_m = _OBS_LINE_RE.search(body)
        cmp_m = _OBS_CMP_RE.search(body)
        if claimed and obs_m and cmp_m:
            try:
                obs_v = float(obs_m.group(2))
                op, thr = cmp_m.group(2), float(cmp_m.group(3))
            except ValueError:
                kept.append(body)
                continue
            fn = _VALUE_OPS.get(op)
            if fn is None or thr not in claimed or not fn(obs_v, thr):
                continue  # 标题阈值与比较阈值不符，或观测值根本未达标：整块下线
        kept.append(body)
    return head + "".join(kept)


def _dedupe_alert_links(text):
    """同一告警块内的重复条目只留一条。

    历史告警里同题转载被记了多次（如同一条 PBoC 中间价新闻出现两遍），
    页面上看着像独立证据。判重用归一化后的标题（小写、去空白、去尾部
    「 - 出版方」）：同一标题即使 Google News 跳转链接不同，也只留第一条，
    免得读者把转载当成多份独立证据。
    """
    if not text:
        return text
    head, *chunks = re.split(r"(?m)^## ", text)
    out_chunks = []

    def _norm_title(t):
        t = _strip_publisher(t or "")
        return re.sub(r"\s+", " ", t).strip().lower().rstrip(" .-")

    # 清洗之后是 markdown 链接行：- [标题](链接)（来源，日期）
    md_link_re = re.compile(r"\[\s*(.+?)\s*\]\((https?://[^)\s]+)\)")
    for ch in chunks:
        seen_local, lines = set(), []
        for ln in ch.splitlines():
            s = ln.strip()
            key = None
            m = LINK_LINE.match(s)
            if m:
                key = _norm_title(m.group(2))
            else:
                m2 = md_link_re.search(s)
                if m2:
                    key = _norm_title(m2.group(1))
            if key:
                if key in seen_local:
                    continue
                seen_local.add(key)
            lines.append(ln)
        out_chunks.append("## " + "\n".join(lines))
    return head + "".join(out_chunks)


def _only_active_chunks(text, active):
    """按「## 标题」切块，只保留关联到在役问题的块。

    active 为 None 时原样返回（没有 questions.json 就不做过滤）。
    一个告警块若没有任何可识别的备忘录引用，视为无法归属，保留（宁可多留，
    不静默丢告警）。同时认得两种写法：clean_alert 生成的 {{LINK:...}}，
    以及原始 markdown 的「（YYYY-MM-DD-slug）」。
    """
    if active is None:
        return text
    link_re = re.compile(r"\{\{LINK:([a-z0-9-]+)\}\}|（(\d{4}-\d\d-\d\d-[a-z0-9-]+)）")
    head, *chunks = re.split(r"(?m)^## ", text)
    kept = []
    for ch in chunks:
        names = [a or b for a, b in link_re.findall(ch)]
        slugs = {re.sub(r"^\d{4}-\d\d-\d\d-", "", n) for n in names}
        if not slugs or (slugs & active):
            kept.append("## " + ch)
    return head + "".join(kept)


def _active_question_slugs():
    """questions.json 里的在役 slug 集合；读不到返回 None（表示不做过滤）。

    告警页用：退役演示题的旧告警文件仍留在 out/alerts 里当历史，
    但页面上只展示当前在役问题的告警，避免旧规则噪音占满版面。
    """
    try:
        with open(os.path.join(pkg().HERE, "questions.json"), encoding="utf-8") as _f:
            qs = json.load(_f)
    except Exception:
        return None
    if isinstance(qs, dict):
        qs = qs.get("questions") or []
    slugs = {str(q.get("slug") or "").strip() for q in qs if isinstance(q, dict)}
    slugs.discard("")
    return slugs or None


def build_digest_pages(digests, kbl):
    """写 digest/<day>.html；返回 [(day, meta)]（首页、feed 复用）。"""
    digest_entries = []
    for path in digests:
        day = os.path.splitext(os.path.basename(path))[0]
        _meta, body = frontmatter(path)
        _digest_html = _localize_citations(
            kbl(md2html(strip_ops(strip_lede(strip_regional_panel(body))))))
        write(os.path.join("digest", day + ".html"),
              page(cn_date(day), "每日简报",
                   _digest_html + _macro_fx_pointer(), "digest"))
        digest_entries.append((day, _meta))
    return digest_entries


def build_alerts_page(alerts, question_map):
    """写 alerts.html：同一触发条件只保留最近一次，条目改为可点标题，并跨链到对应备忘录。"""
    qmap = question_map
    seen = set()
    alert_chunks = []
    active = _active_question_slugs()
    for path in alerts[:12]:
        day = os.path.splitext(os.path.basename(path))[0]
        with open(path, encoding="utf-8") as _f:
            text = clean_alert(_f.read(), seen)
        if "## " not in text:
            continue
        # 只展示在役问题（questions.json 里的 slug）的告警：退役演示题的旧告警留在
        # out/alerts 里作为历史，但不再占用告警页——它们用的是早已废弃的扁平关键词规则。
        # 按「## 标题」逐块判定：同一天的文件里往往混着在役题和退役题的触发。
        text = _only_active_chunks(text, active)
        if not text.strip():
            continue
        body = md2html(text, demote=True, preserve_alert_links=True)
        body = re.sub(
            r"\{\{LINK:([a-z0-9-]+)\}\}",
            lambda m: '<a href="%s">%s</a>' % (
                href("/decisions/" + m.group(1) + ".html"),
                html.escape(qmap.get(m.group(1), "相关备忘录"))),
            body)
        alert_chunks.append("<h2>%s</h2>%s" % (cn_date(day), body))
    write("alerts.html",
          page("触发告警", "决策备忘录里的触发条件命中记录",
               "".join(alert_chunks) or '<p class="lede">暂时没有触发。</p>', "alerts"))


def build_homepage(digests, digest_entries, score_rows, pillar_card, kbl, lv_rows=None):
    """写首页 index.html：最新简报 + 战绩卡 + 档案。"""
    lv = pkg()._lv
    rows = lv_rows or []
    if digests:
        day = digest_entries[0][0]
        _meta, body = frontmatter(digests[0])
        body_html = _localize_citations(
            kbl(md2html(strip_ops(strip_lede(strip_regional_panel(body))))))
        # 显著入口：战绩卡（在最新简报正文之前）
        reviewed_n = sum(1 for r in score_rows if r.get("outcome"))
        pending_n = len(score_rows) - reviewed_n
        briers = [r["outcome"]["brier"] for r in score_rows
                  if r.get("outcome") and isinstance(r["outcome"].get("brier"), (int, float))]
        mean_brier = _fmt_brier(sum(briers) / len(briers)) if briers else "—"
        track_card = (
            '<div class="track-card"><a href="%s">'
            '<p class="kicker" style="margin:0 0 6px">预测战绩</p>'
            "<p>已复盘 %d 份 · 待复盘 %d 份 · 累计 Brier %s</p>"
            '<p class="note" style="margin:6px 0 0;color:var(--ink-3);text-indent:0">'
            "每条备忘录都在复核日对答案，预测准不准，看这一页。</p></a></div>"
            % (href("/track-record.html"), reviewed_n, pending_n, mean_brier))
        try:
            import review as _rv
            _due_n = len(_rv.due_reviews(score_rows, datetime.now(timezone.utc).date()))
        except Exception:  # noqa: BLE001 — 提示卡失败不能阻断建站
            _due_n = 0
        if _due_n:
            track_card += (
                '<div class="track-card" style="border-color:var(--accent)">'
                '<a href="%s#due"><p class="kicker" style="margin:0 0 6px">待复盘</p>'
                "<p><strong>%d 份</strong>备忘已到复核日，待登记实际走向</p></a></div>"
                % (href("/track-record.html"), _due_n))
        if lv:
            try:
                track_card = lv.home_strip(rows, href("/track-record.html")) + track_card
            except Exception as exc:  # noqa: BLE001
                log.warn("render.track_card_failed", error=str(exc)[:200])
        body_html = track_card + pillar_card + body_html + _macro_fx_pointer()
        archive = []
        # 列出全部（含今天）：只列 [1:] 时今天那份的独立页没有任何入口，成了孤立页。
        for d, _m in digest_entries:
            archive.append('<li><a href="%s">%s</a></li>'
                           % (href("/digest/" + d + ".html"), cn_date(d)))
        if archive:
            body_html += ('<div class="section-head">简报归档</div>'
                          '<ul class="plain-list">' + "".join(archive) + "</ul>")
        write("index.html", page(cn_date(day), "每日简报", body_html, "digest",
                                 tagline=True))
    else:
        write("index.html", page("全球情报简报", "每日简报",
                                 '<p class="lede">暂无简报。</p>', "digest"))
