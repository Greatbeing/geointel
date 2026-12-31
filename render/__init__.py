#!/usr/bin/env python3
"""render.py -- 把 digest / decisions / alerts 渲染成静态站点。

设计取向：一份给人读的报告。单栏居中、衬线标题、发丝线分节、
正文首行缩进；只保留读者需要的信息，运维数字（库存条数、生成耗时、
触发 ID、命中计数）一律不上页面。

零外部依赖、零外链资源（CSS 内联）；支持 prefers-color-scheme 与打印。
"""
import html
import json
try:  # POSIX 有 fcntl；Windows 用 msvcrt.locking 做同一件事（跨进程建站锁）
    import fcntl as _fcntl
except ImportError:  # pragma: no cover — 平台分支
    _fcntl = None  # type: ignore[assignment]
import time
from contextlib import contextmanager
import site_style
from md import md2html
from site_paths import href
from site_shell import NAV_ITEMS, WORDMARK, page
import log
import math
import os
import re
import sys
from datetime import date, datetime, timezone
from typing import Any

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "out")
SITE = os.path.join(HERE, "docs")

CONFIDENCE_CN = {"low": "低", "medium": "中", "high": "高"}



# 判断账本层（可选模块）：导入失败时保持 None，相关板块自动降级不渲染。
# 它的 CSS 追加在 site_style 里做（样式归 site_style 管）。
_lv: Any = None
try:
    import ledger_view as _lv  # noqa: E402
except Exception as exc:  # noqa: BLE001
    log.debug("render.ledger_view_unavailable", error=str(exc)[:200])

_score: Any = None
try:
    import score as _score  # noqa: E402
except Exception as exc:  # noqa: BLE001
    log.debug("render.score_unavailable", error=str(exc)[:200])






def frontmatter(path):
    with open(path, encoding="utf-8") as _f:
        raw = _f.read()
    m = re.match(r"^---\n(.*?)\n---\n", raw, flags=re.S)
    meta, body = {}, raw
    if m:
        for line in m.group(1).split("\n"):
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
        body = raw[m.end():]
    return meta, body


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


def cn_date(day):
    try:
        d = datetime.strptime(day, "%Y-%m-%d")
        return "%d 年 %d 月 %d 日" % (d.year, d.month, d.day)
    except ValueError:
        return day












def read_dir(sub):
    d = os.path.join(OUT, sub)
    if not os.path.isdir(d):
        return []
    return sorted((os.path.join(d, f) for f in os.listdir(d) if f.endswith(".md")), reverse=True)


def write(rel, content):
    path = os.path.join(SITE, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as _f:
        _f.write(content)


def load_json(path):
    try:
        with open(path, encoding="utf-8") as _f:
            return json.load(_f)
    except Exception:
        return {}


def load_scores(path=None):
    """读 scores.jsonl：{memo 名: 结构分}。文件缺失返回 {}；坏行跳过，不阻断建站。"""
    path = path or os.path.join(HERE, "scores.jsonl")
    out = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                s = (row.get("structural") or {}).get("score")
                if row.get("memo") and isinstance(s, (int, float)):
                    out[row["memo"]] = s
    except OSError:
        return {}
    return out


def load_score_rows(path=None):
    """读 scores.jsonl 的整行（战绩页用：需要 outcome 与日期，不只结构分）。

    返回按 (memo_date, memo) 排序的行列表；坏行跳过。"""
    path = path or os.path.join(HERE, "scores.jsonl")
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and row.get("memo"):
                    rows.append(row)
    except OSError:
        return rows
    rows.sort(key=lambda r: (r.get("memo_date") or "", r.get("memo") or ""), reverse=True)
    return rows


def _fmt_brier(v):
    return "%.3f" % v if isinstance(v, (int, float)) else "—"


def _memo_scenarios(stem, row=None):
    """情景（名字 + 概率）。

    台账行里本来就带 scenarios（scores.jsonl 在入账时写了一份），
    所以先看行、读不到再回落到备忘录 JSON——少一次文件读，也不怕 JSON 被搬走。
    """
    scen = (row or {}).get("scenarios")
    if scen:
        return [(str(s.get("name")), s.get("prob")) for s in scen
                if isinstance(s, dict) and s.get("name")]
    path = os.path.join(OUT, "decisions", stem + ".json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for s in (data.get("scenarios") or []):
        if isinstance(s, dict) and s.get("name"):
            out.append((str(s["name"]), s.get("prob")))
    return out


def _due_reviews_block(rows):
    """到期待复盘区块：复核日已过、还没登记结果的备忘 + 自动建议。

    提醒必须落在**站面**上：这台部署没配 webhook，飞书推送那条路是关的，
    只靠「人会自己去看 out/reviews/」等于没有提醒。
    建议只作参考、不计分——确认仍走 review.py --occurred，否则等于自我打分。
    """
    try:
        import review
        import review_draft

        today = datetime.now(timezone.utc).date()
        due = review.due_reviews(rows, today)
        drafts = review_draft.load_drafts()
        nxt = review.next_review(rows, today)
    except Exception as exc:  # noqa: BLE001 — 站面提示失败不能阻断建站
        log.warn("render.due_reviews_failed", error=str(exc)[:200])
        return ""

    if not due:
        if not nxt:
            return ""
        return ('<h2 id="due">到期待复盘</h2><p class="lede">当前没有已过复核日的备忘录；'
                "最近一份将在 %s 到期。</p>" % cn_date(nxt[0].isoformat()))

    parts = ['<h2 id="due">到期待复盘（%d 份）</h2>' % len(due),
             '<p class="lede">复核日已到、还没登记实际走向的备忘录。'
             "下面是系统按库内材料给的建议，<strong>只作参考、不计分</strong>："
             "确认或改一个词之后才进台账。</p>"]
    muted = 'style="text-indent:0;color:var(--ink-3);font-size:13px;margin:4px 0 10px"'
    for row in due:
        stem = str(row.get("memo") or "")
        d = drafts.get(stem) or {}
        q = html.escape(str(d.get("question") or row.get("question") or stem))
        meta = "复核日 %s" % cn_date(str(row.get("review_date") or "")[:10])
        scen = _memo_scenarios(stem, row)
        if scen:
            meta += " · 当时情景：" + " / ".join(
                "%s %s%%" % (html.escape(name),
                             ("%g" % prob) if isinstance(prob, (int, float)) else "—")
                for name, prob in scen)
        parts.append('<p style="margin:14px 0 0"><strong><a href="%s">%s</a></strong></p>'
                     % (href("/decisions/" + stem + ".html"), q))
        parts.append("<p %s>%s</p>" % (muted, meta))

        suggested = d.get("suggested")
        reason = html.escape(str(d.get("reason") or ""))
        if suggested and suggested != "unclear":
            parts.append("<p>自动建议：<strong>%s</strong>（置信度 %s）%s</p>"
                         % (html.escape(str(suggested)),
                            html.escape(str(d.get("confidence") or "—")),
                            ("　理由：" + reason) if reason else ""))
        elif suggested == "unclear":
            parts.append("<p>自动建议：<strong>无法判断</strong>%s</p>"
                         % (("　" + reason) if reason else ""))
        else:
            parts.append("<p %s>还没有自动建议——每日任务会按库内材料生成草稿。</p>" % muted)

        window = d.get("window") or {}
        if window and window.get("complete") is False:
            gap = window.get("gap_days")
            parts.append("<p %s>⚠️ 材料只覆盖到 %s，距复核日还有 %s 天。"
                         "此时的「无法判断」是数据没到，不是没有证据。</p>"
                         % (muted, html.escape(str(window.get("latest_material") or "（无）")),
                            gap if gap is not None else "?"))

        evidence = d.get("evidence") or []
        if evidence:
            items = []
            for e in evidence[:6]:
                link = str(e.get("link") or "")
                title = html.escape(str(e.get("title") or ""))
                label = ('<a href="%s" rel="nofollow">%s</a>'
                         % (html.escape(link), title)) if link else title
                items.append("<li>%s %s｜%s</li>"
                             % (html.escape(str(e.get("published") or "")),
                                html.escape(str(e.get("source") or "")), label))
            parts.append('<ul class="plain-list">' + "".join(items) + "</ul>")

        occurred = (str(suggested) if suggested and suggested != "unclear"
                    else "<情景名或 none>")
        parts.append('<p %s>确认：<code>python3 review.py --memo out/decisions/%s.md '
                     '--occurred &quot;%s&quot;</code></p>'
                     % (muted, html.escape(stem), html.escape(occurred)))
    return "".join(parts)


def build_track_record(rows, question_map, unscored=0):
    """生成战绩页正文（render.build 调用；导航 key 为 track-record）。

    rows: load_score_rows 的结果；question_map: {memo stem: 首页问题文本}（无则用行里的 question）。
    unscored: 有页面但尚未进台账的备忘录份数。台账只收已评分的，
    这里必须把缺口说清，否则读者会以为 39 份文件凭空少了两份。
    累计 Brier 只对已复盘（outcome 非 None）的 memo 计算；预测 vs 结果
    逐条列出：主情景（最高概率）→ 实际走向 → 命中与否。
    """
    reviewed = [r for r in rows if r.get("outcome")]
    pending = [r for r in rows if not r.get("outcome")]
    briers = [r["outcome"]["brier"] for r in reviewed
              if isinstance(r["outcome"].get("brier"), (int, float))]
    n_hit = sum(1 for r in reviewed if r["outcome"].get("top_hit"))
    n_cover_fail = sum(1 for r in reviewed if r["outcome"].get("coverage_failure"))

    stats = []
    stats.append("已复盘 <strong>%d</strong> 份" % len(reviewed))
    stats.append("待复盘 <strong>%d</strong> 份" % len(pending))
    if briers:
        avg_brier = sum(briers) / len(briers)
        stats.append("累计 Brier <strong>%s</strong>（越低越好）" % _fmt_brier(avg_brier))
        # P4：Brier Skill Score（相对无信息基准）
        if _score is not None:
            # 情景数：用所有 reviewed 中各行情景数的众数（或平均值），不精确时退化
            sc_counts = [len(r.get("scenarios") or []) for r in reviewed if r.get("scenarios")]
            avg_n = round(sum(sc_counts) / len(sc_counts)) if sc_counts else None
            bss = _score.brier_skill_score(avg_brier, avg_n) if avg_n else None
            if bss is not None:
                bss_pct = "%.1f%%" % (bss * 100)
                bss_txt = (("优于无信息 <strong>+%s</strong>" % bss_pct)
                           if bss > 0 else ("劣于无信息 <strong>%s</strong>" % bss_pct))
                stats.append("相对无信息 BSS " + bss_txt)
    else:
        stats.append("累计 Brier <strong>—</strong>")
    if reviewed:
        stats.append("最高概率情景命中 <strong>%d/%d</strong>" % (n_hit, len(reviewed)))
        stats.append("覆盖失败 <strong>%d</strong> 次" % n_cover_fail)
    if unscored:
        stats.append("<strong>%d</strong> 份尚未入账（无结构分，不计入上数）" % unscored)
    parts = [
        '<p class="lede">每一条决策备忘录都要在复核日对答案：当时给的概率分布，'
        '和实际发生了什么。Brier 分累计越低，预测越准；没到期的先欠着，不猜。</p>',
        "<p>" + " · ".join(stats) + "</p>",
    ]
    # P4：样本不足警告（< MIN_CALIBRATION_SAMPLE 份时，Brier 无统计意义）
    if _score is not None:
        verdict = _score.calibration_verdict(len(reviewed))
        if verdict:
            parts.append(
                '<p class="note" style="text-indent:0;color:var(--warn,#b05d00);font-size:13px">'
                "⚠ " + html.escape(verdict) + "</p>")
    if unscored:
        parts.append(
            '<p class="note" style="text-indent:0;color:var(--ink-3);font-size:13px">'
            "本页只列已入台账的备忘录；另有 %d 份已有页面但尚未入账，"
            "补评后会自动进入本表，计数以台账为准。</p>" % unscored)

    # 到期未复盘：复核日已过的备忘 + 自动建议（提醒必须落在站面上）
    parts.append(_due_reviews_block(rows))

    # 每条备忘录：预测 vs 结果
    parts.append("<h2>预测 vs 结果</h2>")
    if not rows:
        parts.append("<p>还没有备忘录进入战绩表。</p>")
    else:
        items = []
        for r in rows:
            o = r.get("outcome")
            name = r.get("memo") or ""
            q = question_map.get(name) or r.get("question") or name
            day = r.get("memo_date") or (name[:10] if re.match(r"^\d{4}-\d\d-\d\d", name) else "")
            scen = r.get("scenarios") or []
            if not scen:
                # 旧战绩行/部分数据库没有 scenarios：退回备忘录自己的 json 取情景，
                # 否则备注里只剩一个悬空的「· 」。
                memo_extra = load_json(os.path.join(OUT, "decisions", name + ".json"))
                scen = memo_extra.get("scenarios") or []
                if not isinstance(scen, list):
                    scen = []
            top = max(scen, key=lambda s: s.get("prob") or 0) if scen else None
            link = href("/decisions/" + name + ".html")
            if o is None:
                state = "待复盘（%s）" % (r.get("review_date") or "复核日待定")
                detail = top and ("预测主情景：%s %s%%" % (top.get("name"), top.get("prob"))) or ""
            else:
                state = "已复盘"
                hit = "命中" if o.get("top_hit") else "未命中"
                lines = ["预测主情景：%s" % (top.get("name") if top else "—")]
                lines.append("实际走向：%s" % (o.get("occurred") or "—"))
                lines.append("Brier %s" % _fmt_brier(o.get("brier")))
                detail = " · ".join(lines) + " · %s" % hit
            note = state if not detail else "%s · %s" % (state, detail)
            note = note.rstrip(" ·")  # 兜底：绝不以「· 」或「·」结尾
            items.append(
                '<li><div class="when">%s</div><div><p class="what"><a href="%s">%s</a></p>'
                '<p class="note">%s</p></div></li>'
                % (html.escape(day or "—"), link, html.escape(str(q)),
                   html.escape(note)))
        parts.append('<ul class="index-list">' + "".join(items) + "</ul>")

    parts.append(
        '<p class="note" style="text-indent:0;color:var(--ink-3);font-size:13px">'
        "Brier 分对多情景概率分布打分（0 完美，2 最差）；只在复核日登记了实际走向后计入。"
        "登记由人完成——系统不猜「发生了什么」。</p>")
    return "".join(parts)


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


# ---- 10+3 宏观研究板块 ----
# 10+3 = 东盟十国 + 中国、日本、韩国（13 个成员）；中国香港作为单列经济体一并研究。
# 口径说明：AMRO 与东盟秘书处的会议文件、报告、讲话，是 10+3 宏观叙事的一手材料；
# 区域内的增长、物价、利率、外部账户变化是另一端。板块把两端放在一页上，再接上
# 自己已经写下的判断——读机构材料的人容易脱离当地事实，读新闻的人容易脱离框架。
INSTITUTION_CATEGORIES = ("amro", "asean3")
# 东盟秘书处一天十几条礼节性新闻（会见、访问、视频大赛），不是宏观研究材料。
# 只收命中研究/数据词的条目；AMRO 的产出本身是研究品，不过滤。
INSTITUTION_TERMS = (
    "report", "outlook", "survey", "assessment", "bulletin", "review",
    "study", "paper", "analysis", "statistics", "index", "data",
    "inflation", "growth", "gdp", "fiscal", "monetary", "budget", "debt",
    "economy", "economic", "financial", "trade", "investment", "forecast",
    "projection", "annual", "quarterly", "consultation", "connectivity",
)
# Google News 会返回空标题或页面标题（"Reserves Template - data.bnm.gov.my"）。
JUNK_TERMS = ("template", " - data.", "cookie", "subscribe", "newsletter",
              "privacy policy", "terms of use", "home -", "- data", "data - ",
              "index of", "site map", "404",
              # 网站栏目/索引页被 Google News 当成文章抓回：标题是页面名，不是新闻。
              # 每条都带固定短语或分隔符，尽量不误伤正常标题里的单词。
              "property details",   # 房产站栏目页，无新闻内容
              "annual report - ",   # 年报下载/索引页（"Annual Report - <机构>"）
              "quarterly - ",       # 季报索引页
              " - department of",   # 政府部门站内页（"... - Department of Statistics"）
              # 注意：monetary policy committee 的利率决定是正当政策新闻，不能当垃圾词。
              # 礼节性外事报道：命中宏观词纯属巧合（如代表团里有 Growth Lab）
              "received a delegation", "welcomed a delegation", "courtesy call",
              "courtesy visit", "paid a visit", "meets with", "meeting with",
              "award ceremony", "opening ceremony", "annual dinner")
# 国别官方源（央行 / 统计局 / 财政部）用 region 存国家代码，分组不靠标题里的国名，
# 否则「Bank of Thailand」这类标题会把条目落到 other。
COUNTRY_CODES = {
    "id": "Indonesia", "th": "Thailand", "my": "Malaysia", "sg": "Singapore",
    "ph": "Philippines", "vn": "Vietnam", "bn": "Brunei", "kh": "Cambodia",
    "la": "Laos", "mm": "Myanmar", "cn": "China", "hk": "Hong Kong",
    "jp": "Japan", "kr": "Korea",
}
COUNTRY_NAMES_ZH = {
    "bn": "文莱", "kh": "柬埔寨", "id": "印度尼西亚", "la": "老挝",
    "my": "马来西亚", "mm": "缅甸", "ph": "菲律宾", "sg": "新加坡",
    "th": "泰国", "vn": "越南", "cn": "中国内地", "hk": "中国香港",
    "jp": "日本", "kr": "韩国",
}
REGION_GROUP_TO_CODE = {
    "indonesia": "id", "thailand": "th", "malaysia": "my", "singapore": "sg",
    "philippines": "ph", "vietnam": "vn", "viet nam": "vn", "brunei": "bn",
    "cambodia": "kh", "laos": "la", "lao pdr": "la", "myanmar": "mm",
    "china": "cn", "mainland china": "cn", "china mainland": "cn",
    "hong kong": "hk", "hong kong sar": "hk", "hong kong, china": "hk",
    "hong kong sar, china": "hk", "japan": "jp", "korea": "kr",
}
# 区域信号只从财政/宏观/国际金融类信源里取，聚合类世界新闻不进板块。
AMRO_REGIONAL_CATEGORIES = ("official", "finance", "ifi", "macro_policy",
                             "policy", "trade")

# 区域侧：10+3（东盟十国 + 中国、日本、韩国）成员与区域机制，另含中国香港单列经济体。
REGION_TERMS = (
    "asean", "asean+3", "asean3", "cmim", "chiang mai", "aftn",
    "indonesia", "vietnam", "viet nam", "thailand", "philippines",
    "malaysia", "singapore", "cambodia", "laos", "lao pdr",
    "myanmar", "brunei", "hong kong sar, china", "hong kong, china",
    "hong kong", "hong kong sar", "japan", "korea", "mainland china", "china",
)
# 宏观侧：成员国名单独出现不足以说明是宏观新闻（体育、社会新闻也会出现），
# 必须再命中一个宏观变量词才进板块。变量覆盖增长、物价、货币、外部账户、劳动力。
# 宏观变量词分两档：核心词单独成立；弱词只对官方源（央行/统计局/财政部）成立。
# 不分档的话，「税收养了煤老板的私人飞机」这种报道靠一个 tax 就进板块了。
CORE_MACRO_TERMS = (
    "fiscal", "budget", "debt", "deficit", "spending", "subsidy",
    "growth", "gdp", "output", "recession", "stimulus", "productivity",
    "inflation", "cpi", "ppi", "deflation", "prices",
    "monetary", "interest rate", "policy rate", "central bank", "rate cut",
    "rate hike", "liquidity", "credit", "loan", "lending", "financing",
    "bond", "yield", "rating", "spread",
    "currency", "exchange rate", "capital flow", "reserves", "current account",
    "export", "import", "unemployment", "labour", "wage", "consumption",
    "retail sales", "industrial production", "manufacturing", "pmi",
)
WEAK_MACRO_TERMS = (
    "tax", "trade", "tariff", "surplus", "investment", "infrastructure",
    "housing", "property", "index", "indicator", "statistics", "outlook",
    "forecast", "estimates", "survey", "quarterly", "annual report",
    "fiscal year", "data",
)
# 判断侧：问题用中文写，所以匹配中文主题词，而不是成员国名。
DECISION_TERMS = (
    "东盟", "asean", "amro", "cmim", "财政", "主权", "债务", "外债",
    "汇率", "利率", "世界银行", "亚行", "亚投行", "国际金融组织", "多边开发银行",
)


# ---- G3：区域透镜配置驱动 ----
# 10+3 板块口径以 lenses/asean3.json 为准；文件缺失或损坏时退回上面的内置值，不让页面挂掉。
LENS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lenses")


def load_lens(lens_id):
    path = os.path.join(LENS_DIR, f"{lens_id}.json")
    try:
        with open(path, encoding="utf-8") as f:
            consts = json.load(f).get("constants") or {}
    except (OSError, ValueError):
        return {}
    return {k: (tuple(v) if isinstance(v, list) else v) for k, v in consts.items()}


ASEAN3_LENS = load_lens("asean3")
for _k, _v in ASEAN3_LENS.items():
    if _k in globals():
        globals()[_k] = _v


def _hit(text, terms):
    """词项命中：ASCII 词要求词边界（同 watch.hit），CJK 词仍用子串。

    裸子串会把 "BIS" 命中到 "Guinea-Bissau"、"data" 命中到 "database"；
    英文词尾允许可选复数 s（export control → export controls）。
    """
    t = (text or "").lower()
    for w in terms:
        wl = w.lower()
        if not wl:
            continue
        if all(ord(c) < 128 for c in wl):
            tail = r"s?" if not wl.endswith("s") else ""
            if re.search(r"(?<![a-z0-9])" + re.escape(wl) + tail + r"(?![a-z0-9])", t):
                return True
        elif wl in t:
            return True
    return False


def _strip_publisher(title):
    """去掉 Google News 标题尾部的「 - 出版方」，只用于词项匹配。

    出版方名常含宏观词（"Monetary Authority of Singapore"），不剥离的话
    一篇纯礼节新闻也会命中 monetary。只剥最后一段且该段不超过 6 个词；
    更长的段更可能是标题自身的一部分，保持原样。
    """
    title = title or ""
    head, sep, tail = title.rpartition(" - ")
    if not sep or not head.strip() or not tail.strip():
        return title
    if len(tail.split()) > 6:
        return title
    return head


def _region_group(it):
    """条目归属哪个经济体。国别官方源直接读 region 代码，其余按标题文本匹配。"""
    code = it.get("region") if isinstance(it, dict) else None
    if code in COUNTRY_CODES:
        return code
    blob = (it.get("title") or "") + " " + (it.get("summary") or "")
    t = blob.lower()
    for w in REGION_TERMS:
        if w in t:
            return w
    return "other"


def _country_code_for_item(it):
    """Map a selected signal to the 10+3 members plus separately listed Hong Kong economy."""
    group = _region_group(it)
    return group if group in COUNTRY_NAMES_ZH else REGION_GROUP_TO_CODE.get(group, "")


def _diversify(rows, per_group=2):
    """按成员轮转取数：单一经济体的新闻再多也只占 per_group 条。

    不这么做，中国/日本的宏观新闻会把区域一节刷满，板块标题里的
    「10+3」就名不副实了。
    """
    buckets, order = {}, []
    for it in rows:
        g = _region_group(it)
        if g not in buckets:
            buckets[g], _ = [], order.append(g)
        if len(buckets[g]) < per_group:
            buckets[g].append(it)
    out = []
    while any(buckets[g] for g in order):
        for g in order:
            if buckets[g]:
                out.append(buckets[g].pop(0))
    return out


def _acceptable(it):
    """标题质量门槛：空标题、纯机构名、模板页、订阅页不进板块。"""
    title = (it.get("title") or "").strip()
    if len(title) < 15 or title[0] in "-–—":
        return False
    low = title.lower()
    return not any(w in low for w in JUNK_TERMS)


try:
    from taxonomy import GLOBAL_ONLY_SOURCES as _GLOBAL_ONLY
except Exception:  # noqa: BLE001
    _GLOBAL_ONLY = frozenset()


def amro_material(items, decisions, published_limit=12, regional_limit=26,
                  decision_limit=8):
    """从条目与决策里挑出板块的三组材料。纯函数，便于单测。"""
    amro_items, asean_items, regional = [], [], []
    country_coverage = {code: {"count": 0, "latest": ""} for code in COUNTRY_NAMES_ZH}
    for it in items:
        if not _acceptable(it):
            continue
        if it.get("source") in _GLOBAL_ONLY:
            continue  # 全球主干信源不进 10+3 板块
        # 匹配用去掉出版方的标题：Google News 标题尾部的社名常含宏观词
        # （"Monetary Authority of Singapore"），会制造假命中；展示仍用原标题。
        blob = _strip_publisher(it.get("title") or "") + " " + (it.get("summary") or "")
        cat = it.get("category")
        if cat == "amro":
            amro_items.append(it)
        elif cat == "asean3":
            if _hit(blob, INSTITUTION_TERMS):
                asean_items.append(it)
        else:
            official = it.get("region") in COUNTRY_CODES
            in_region = official or _hit(blob, REGION_TERMS)
            # 官方源的摘要常是机构模板话术（含 monetary/statistics 等词），
            # 只看去掉出版方后缀的标题；非官方新闻仍用标题+摘要，保住召回率。
            macro_blob = _strip_publisher(it.get("title") or "") if official else blob
            macro = _hit(macro_blob, CORE_MACRO_TERMS) or (
                official and _hit(macro_blob, WEAK_MACRO_TERMS))
            if in_region and macro:
                regional.append(it)
                code = _country_code_for_item(it)
                if code:
                    country_coverage[code]["count"] += 1
                    published = it.get("published") or ""
                    if published > country_coverage[code]["latest"]:
                        country_coverage[code]["latest"] = published
    key = lambda i: i.get("published") or ""
    amro_items.sort(key=key, reverse=True)
    asean_items.sort(key=key, reverse=True)
    # AMRO 是研究机构，排前面；秘书处研究类条目补位，不让礼节新闻占满一屏。
    published = amro_items + asean_items
    # 先按日期排，保证轮转时每个经济体拿到的是最新两条。
    regional.sort(key=key, reverse=True)
    related = [d for d in decisions if _hit(d.get("question") or "", DECISION_TERMS)]
    regional = _diversify(regional, per_group=2)
    # 轮转决定「收哪些」（覆盖各经济体），日期决定「怎么读」：
    # 最终列表再按日期倒序，避免渲染后日期在 10-28 与 12-09 之间来回跳。
    regional.sort(key=key, reverse=True)
    shown = {
        "published": published[:published_limit],
        "regional": regional[:regional_limit],
        "decisions": related[:decision_limit],
    }
    # 计数用「本节实际列出多少条」，与括号里的数字对得上；材料池大小不上面。
    shown["counts"] = (len(shown["published"]), len(shown["regional"]),
                       len(shown["decisions"]))
    # 口径句里的上限直接用参数，不再手写第二份数字（手写数曾和实物对不上）。
    shown["published_limit"] = published_limit
    shown["regional_limit"] = regional_limit
    shown["decision_limit"] = decision_limit
    shown["country_coverage"] = country_coverage
    return shown


def _load_items(days=45, limit=1500):
    """读板块材料：机构分类直查 + 财政/宏观类信源的时间窗。

    不能只取全站最近 N 条：聚合源一天几百条，会把窗口挤满，AMRO 这类
    低频但重要的源就被截断在外（实测 38 条里只剩 6 条）。
    """
    try:
        import store
        if not os.path.exists(store.DB):
            return []
        inst = []
        for cat in INSTITUTION_CATEGORIES:
            inst.extend(store.by_category(cat, limit=120, days=120))
        return inst + store.window(days=days, limit=limit,
                                   categories=AMRO_REGIONAL_CATEGORIES)
    except Exception:
        return []


_SOURCE_ALIASES = None


def _source_aliases():
    """英文展示名 -> 中文展示名（含去掉尾部机构后缀的宽松匹配）。

    简报正文里的来源是生成时写下的英文名（Financial Times、Nikkei Asia），
    页面上要统一为中文名；映射只做等值匹配，绝不猜测。
    """
    global _SOURCE_ALIASES
    if _SOURCE_ALIASES is None:
        try:
            with open(os.path.join(HERE, "sources.json"), encoding="utf-8") as _f:
                data = json.load(_f)
        except Exception:
            data = {}
        rows = data.get("sources") or []
        m = {}
        for r in rows:
            en, zh = (r.get("name") or "").strip(), (r.get("name_zh") or "").strip()
            if en and zh:
                m[en.lower()] = zh
        # 简报正文常写短名（Financial Times / Google News Trade），补别名表
        for en, zh in (data.get("cite_aliases") or {}).items():
            m.setdefault(str(en).lower(), str(zh))
        _SOURCE_ALIASES = m
    return _SOURCE_ALIASES


CITE_SRC_RE = re.compile(r"（([^（）]{2,40})，(\s*)(\d{4}-\d{2}-\d{2}[^）]*)）")


def _localize_citations(html_text):
    """把「（Financial Times，2026-12-10 21:08Z）」里的英文来源换成中文名。

    只替换英文名部分，日期原样；查不到映射就保留原文。
    """
    alias = _source_aliases()

    def repl(m):
        name, sep, tail = m.group(1).strip(), m.group(2), m.group(3)
        zh = alias.get(name.lower())
        if not zh:
            return m.group(0)
        # 英文名换成中文名，原分隔符（半角逗号/空格）与日期原样保留
        return "（%s%s%s）" % (zh, sep or "，", tail)

    return CITE_SRC_RE.sub(repl, html_text or "")


_SOURCE_NAMES = None


def _source_name(sid):
    """信源 id → 展示名。一律取中文名（name_zh），缺失才退回英文名，
    最后才退回 id——页面上不该出现 amro-main 这种内部标识。"""
    global _SOURCE_NAMES
    if _SOURCE_NAMES is None:
        try:
            with open(os.path.join(HERE, "sources.json"), encoding="utf-8") as _f:
                _SOURCE_NAMES = {s["id"]: s.get("name_zh") or s.get("name") or s["id"]
                                 for s in json.load(_f)["sources"]}
        except Exception:
            _SOURCE_NAMES = {}
    return _SOURCE_NAMES.get(sid or "", sid or "")


def _is_english(text):
    letters = [c for c in (text or "") if c.isalpha()]
    if not letters:
        return False
    return sum(1 for c in letters if c.isascii()) / len(letters) > 0.9


def _item_rows(rows, tr=None):
    """板块条目行。tr: {原题: 中文译文}（translate.py 的缓存映射）。

    有译文时显示中文、原题放进链接 title 属性（悬停可核对，翻译不吞原文）；
    没有译文（LLM 不可用或新标题未翻）保持英文原题，绝不断站。
    """
    tr = tr or {}
    out = []
    for it in rows:
        day = (it.get("published") or "")[:10]
        title = it.get("title") or ""
        zh = tr.get(title) or ""
        show = zh or title
        lang = ' lang="en"' if (_is_english(title) and not zh) else ""
        hover = (' title="%s"' % html.escape(title)) if zh else ""
        out.append(
            '<li><div class="when">%s</div><div><p class="what"%s>'
            '<a href="%s"%s>%s</a></p><p class="note"%s>%s</p></div></li>'
            % (html.escape(day or "—"), lang, html.escape(it.get("link") or "#"),
               hover, html.escape(show), lang,
               html.escape(_source_name(it.get("source")))))
    return "".join(out) or "<li>暂无</li>"


def _decision_rows(entries):
    out = []
    for e in entries:
        bits = []
        if e.get("conf"):
            bits.append("置信度 %s" % html.escape(e["conf"]))
        if e.get("score") is not None:
            bits.append("结构分 %s/100" % e["score"])
        if (e.get("extra") or {}).get("review_date"):
            bits.append("复盘 %s" % e["extra"]["review_date"])
        out.append(
            '<li><div class="when">%s</div><div><p class="what">'
            '<a href="%s">%s</a></p><p class="note">%s</p></div></li>'
            % (html.escape(e.get("day") or "—"), e["url"],
               html.escape(e.get("question") or ""), " · ".join(bits) or "—"))
    return "".join(out) or "<li>暂无</li>"


def build_methodology():
    """方法论页正文（静态）。讲清这套系统怎么下判断、怎么被检验、边界在哪。"""
    return (
        '<p class="lede">geointel 不是新闻聚合站。它每天读公开材料，给主权外贷与区域宏观'
        "问题写带概率的判断，把判断钉在到期日上，到期认账。下面是这套做法的规则。</p>"

        "<h2>1. 判断长什么样</h2>"
        "<p>每份决策备忘录回答一个问题，固定九节：问题与边界、已知事实、关键不确定性、"
        "情景与概率、选项评估、建议与触发条件、反面证据与证伪条件、复盘日期、历史周期代价对照。"
        "情景必须互斥、概率合计 100；建议必须能执行，禁止「密切关注」这类空话；每个触发条件"
        "都要写明可观测指标、阈值与触发后动作。</p>"

        "<h2>2. 只说材料里有的</h2>"
        "<p>每条事实、每个情景观察点都必须带材料编号 [n]，编号在备忘录末尾对应来源、日期与原文链接。"
        "材料不足就直接写「材料不足」，不让模型补。硬数据表（利率/汇率）是唯一可用的市场数值来源，"
        "备忘录里的数字必须与表一致。另有一层确定性接地校验：已知事实与历史对照两节里出现的数字，"
        "若在材料、触发阈值和硬数据表里都找不到出处，会被标记并留在记录里——不改分，但可审计。</p>"

        "<h2>3. 给概率，不给形容词</h2>"
        "<p>「可能」「或将」不算判断。备忘录写情景概率、触发条件、证伪条件和复盘日期；"
        "同一问题每隔数日生成新版时，系统会把上一版的情景与概率一起交给模型，新版必须逐项说明"
        "概率为何上调、下调或不变、证据是什么——概率变化要有理由，不能每次从零编一套。</p>"

        "<h2>4. 到期对账</h2>"
        "<p>复核日到了，由人登记实际走向（系统不猜「发生了什么」），然后计算 Brier 分："
        "Brier = (1/N) × Σ(pᵢ − oᵢ)²，越低越准；同时记录最高概率情景是否命中。"
        "若实际走向不在列出的情景里，单独记为「情景覆盖失效」——漏掉一种可能比押错概率更严重。"
        "猜对猜错都留在预测战绩页上。</p>"

        "<h2>5. 触发器怎么监控</h2>"
        "<p>两类触发器：count 型靠关键词命中条数判定，关键词必须拆成「主体 × 动作 × 对象」词组"
        "（组内任一、组间全部），并设排除词；value 型靠硬数据数值判定，绑定市场序列与比较符。"
        "关键词粗筛之后可经 LLM 逐条语义复核；复核不可用时降级回规则口径并标注「未复核」，"
        "不会静默吞掉告警。这条规则只对当前在役的问题生效，退役题目的旧告警不再上页面。</p>"

        "<h2>6. 10+3 宏观监测</h2>"
        "<p>板块覆盖 10+3 的 13 个成员：东盟十国、中国、日本、韩国；中国香港作为单列经济体一并研究，不占成员名额，数据不与内地合并。监测设计借鉴 "
        '<a href="https://www.amro-asia.org/about-us/surveillance/">AMRO 公开的监测框架</a>：'
        "国别脆弱性、区域溢出、金融与财政风险，以及专题研究；这是独立的自动化研究辅助工具，"
        "不代表 AMRO，也不声称覆盖其完整职能。机构材料收 AMRO 与东盟秘书处研究产出；区域信号需同时命中成员/机制词和宏观变量词。</p>"

        "<p>年度比较表使用 World Bank Indicators API，指标名称链接至对应序列：实际 GDP 增速、CPI 通胀、"
        "经常账户余额占 GDP、外储覆盖进口月数、ILO 模型失业率、中央政府债务占 GDP。"
        "数据是年度频率而非实时值，各国最新观测年可能不同；政府债务序列覆盖有限，缺失值不补零、也不推断为低风险。"
        '接口说明见 <a href="https://datahelpdesk.worldbank.org/knowledgebase/articles/889392-about-the-indicators-api-documentation">World Bank API 文档</a>。</p>'

        "<p>周报从过去 7 日公开情报与结构化数据构建带编号的证据包，使用开放经济宏观、外部脆弱性、"
        "财政空间、货币政策权衡与区域溢出框架解释传导；引用编号校验失败或正文段落缺少引用时拒绝发布。"
        "年度数据不能用于推断周内变化，情报覆盖受公开源与关键词筛选约束。"
        "区域汇率（印尼盾、泰铢、林吉特、比索、新加坡元、韩元对美元，含 1 周/1 月/3 月变动）"
        "在每日简报的「10+3 区域汇率」面板呈现。</p>"

        "<h2>7. 知识库</h2>"
        "<p>术语与主题框架来自外部参考，自动维护的机构/指标词条只收能用原文逐字核验的事实："
        "引用必须存在，事实里的数字与日期必须在被引材料原文里出现；涉及数值的修改标记「待复核」。"
        "正确优先于全面。</p>"

        "<h2>8. 局限</h2>"
        "<p>这套系统 2026 年 11 月上线，首批备忘录的复核日在 2026 年 12 月中旬起陆续到期；"
        "在攒够已复盘样本之前，校准结论只能看结构分与过程指标，不能下「准不准」的结论。"
        "材料来自公开 RSS 与官方发布，覆盖面受各信源可得性限制；触发器的关键词口径会漏检同义表述，"
        "LLM 复核能减少误报但不能消除。本页规则如有变更，以代码与测试为准。</p>"

        '<p class="note">英文简介见 <a href="/geointel/en/">/en/</a>。</p>'
    )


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
        with open(os.path.join(HERE, "questions.json"), encoding="utf-8") as _f:
            qs = json.load(_f)
    except Exception:
        return None
    if isinstance(qs, dict):
        qs = qs.get("questions") or []
    slugs = {str(q.get("slug") or "").strip() for q in qs if isinstance(q, dict)}
    slugs.discard("")
    return slugs or None


def _unscored_memos(out_dir, score_rows):
    """有备忘录页面但还没入 scores.jsonl 台账的份数（战绩页计数要对得上文件数）。"""
    try:
        names = {os.path.splitext(n)[0] for n in os.listdir(out_dir) if n.endswith(".md")}
    except OSError:
        return 0
    scored = {r.get("memo") for r in score_rows or []}
    return len(names - scored)


def _source_count():
    """信源数从 sources.json 现算，避免文案里的数字和配置脱节。"""
    try:
        with open(os.path.join(HERE, "sources.json"), encoding="utf-8") as _f:
            return len(json.load(_f)["sources"])
    except Exception:
        return 0


def _prob_bars(scenarios, tr=None):
    """情景概率分布条：纯 HTML/CSS，不引入 JS。"""
    out = []
    for sc in scenarios or []:
        name = str(sc.get("name") or "—")
        name = (tr or {}).get(name) or name
        prob = sc.get("prob")
        try:
            w = max(0, min(100, int(round(float(prob)))))
            shown = "%g" % float(prob)
        except (TypeError, ValueError):
            w, shown = 0, "—"
        out.append(
            '<div class="sc-row"><span class="sc-n">%s</span>'
            '<span class="sc-bar"><i style="width:%d%%"></i></span>'
            '<span class="sc-p">%s%%</span></div>'
            % (html.escape(name), w, html.escape(shown)))
    return "".join(out) or '<p class="note">未记录情景。</p>'


def _macro_judgement_cards(entries, active, tr=None):
    """在役宏观判断：每题一张卡，主情景 + 概率分布 + 复盘日。"""
    cards = []
    for e in entries:
        name = (e.get("name") or "").strip()
        slug = name.split("-", 3)[-1] if name else ""
        if active is not None and slug not in active:
            continue
        extra = e.get("extra") or {}
        scen = extra.get("scenarios") or []
        top = max(scen, key=lambda s: s.get("prob") or 0) if scen else None
        bits = []
        if e.get("day"):
            bits.append(html.escape(e["day"]))
        if e.get("conf"):
            bits.append("置信度 %s" % html.escape(e["conf"]))
        if extra.get("review_date"):
            bits.append("复盘 %s" % html.escape(str(extra["review_date"])))
        lead_name = (tr or {}).get(top.get("name")) or top.get("name") if top else None
        lead = ("主情景：%s %s%%" % (lead_name, top.get("prob"))) if top else "主情景：待记录"
        cards.append(
            '<article class="judge-card"><h3><a href="%s">%s</a></h3>'
            '<p class="when">%s</p>%s'
            '<p class="card-lead">%s</p></article>'
            % (e.get("url") or "#", html.escape(e.get("question") or name),
               " · ".join(bits), _prob_bars(scen, tr), html.escape(lead)))
    if not cards:
        return '<p class="note">当前没有在役的宏观判断。</p>'
    return '<div class="judge-grid">%s</div>' % "".join(cards)


def _macro_settlement(score_rows, question_map, tr=None, active=None):
    """决策结局：只统计在役题的最新版本，与「当前判断」口径一致。

    每道在役题可能有若干历史版本；结局只认最新版（若最新版已复盘），
    否则显示待对账。退役题的旧结局留在台账页，不混进研究台。
    """
    latest = {}
    for r in score_rows:
        q = r.get("question") or ""
        if not _hit(q, DECISION_TERMS):
            continue
        slug = r.get("slug") or re.sub(r"^\d{4}-\d\d-\d\d-", "", str(r.get("memo") or ""))
        if active is not None and slug not in active:
            continue
        # memo 名含日期，字典序大的就是最新版
        if slug not in latest or (r.get("memo") or "") > (latest[slug].get("memo") or ""):
            latest[slug] = r
    reviewed, pending = [], []
    for r in latest.values():
        if r.get("outcome"):
            reviewed.append(r)
        else:
            pending.append(r)
    briers = [r["outcome"]["brier"] for r in reviewed
              if isinstance(r["outcome"].get("brier"), (int, float))]
    stats = ["已对账 <strong>%d</strong> 份" % len(reviewed),
             "待对账 <strong>%d</strong> 份" % len(pending)]
    stats.append("累计 Brier <strong>%s</strong>" % (
        _fmt_brier(sum(briers) / len(briers)) if briers else "—"))
    parts = ['<p class="note">%s。结局由人在复核日登记，系统不猜「发生了什么」；'
             '未到期的先欠着。</p>' % " · ".join(stats)]
    if reviewed:
        items = []
        for r in reviewed:
            o = r["outcome"]
            scen = r.get("scenarios") or []
            top = max(scen, key=lambda s: s.get("prob") or 0) if scen else None
            items.append(
                '<li><div class="when">%s</div><div><p class="what">'
                '<a href="%s">%s</a></p><p class="note">预测 %s · 实际 %s · Brier %s · %s</p>'
                '</div></li>'
                % (html.escape(r.get("memo_date") or ""),
                   href("/decisions/%s.html" % (r.get("memo") or "")),
                   html.escape(question_map.get(r.get("memo")) or q or r.get("memo") or ""),
                   html.escape(str((tr or {}).get(top.get("name")) or top.get("name")) if top else "—"),
                   html.escape(str(o.get("occurred") or "—")),
                   _fmt_brier(o.get("brier")), "命中" if o.get("top_hit") else "未命中"))
        parts.append('<ul class="index-list">%s</ul>' % "".join(items))
    elif pending:
        due = sorted(r.get("review_date") or "" for r in pending if r.get("review_date"))
        soon = due[0] if due else "—"
        parts.append(
            '<p class="lede">首批宏观判断尚未到期。最近复核日 <strong>%s</strong>，'
            '届时逐条登记实际走向并计算 Brier；在此之前不写「预测准不准」。</p>' % html.escape(soon))
    return "".join(parts)


SCOPE_ZH_CANON = "10+3：东盟十国加中国、日本、韩国（13 个成员），另单列中国香港经济体"
_SCOPE_OLD_RE = re.compile(r"ASEAN\+3[：:][^·\n]*?14 个经济体[^·\n]*")


def _normalize_scope(text):
    """旧周报里写死的范围口径（ASEAN+3…14 个经济体）统一为 10+3 口径。

    历史报告正文保留原样，只把「范围」这一行归一，避免同站点两套说法。
    """
    return _SCOPE_OLD_RE.sub(SCOPE_ZH_CANON, text or "")


# 汇率信号阈值（确定性、公开，页面脚注与这里同源）：
#   1 个月 |Δ|≥2% → 波动；3 个月对美元贬值 ≥4% → 本币压力；≥6% → 贬值压力。
FX_ABS_1M = 2.0
FX_DEP_3M = 4.0
FX_DEP_3M_HIGH = 6.0


def _fx_signals(chg):
    """把一条汇率变动翻成信号，返回 (labels, meanings)。

    chg 来自 market_collect.fx_changes：正 = 美元升值 = 本币贬值（对本国是压力）。
    先判 ≥6% 再判 ≥4%——原实现把 ≥4% 写在前面，让「贬值压力」永远不可达。
    """
    labels, meanings = [], []
    m1 = (chg or {}).get("30d")
    m3 = (chg or {}).get("90d")
    if m1 is not None and abs(m1) >= FX_ABS_1M:
        labels.append("波动")
        meanings.append("1 个月变动 ≥2%")
    if m3 is not None and m3 >= FX_DEP_3M_HIGH:
        labels.append("贬值压力")
        meanings.append("3 个月对美元贬值 ≥6%")
    elif m3 is not None and m3 >= FX_DEP_3M:
        labels.append("本币压力")
        meanings.append("3 个月对美元贬值 ≥4%")
    return labels, meanings


def _pct_text(x):
    return "—" if x is None else "%+.2f%%" % x


def _macro_fx_panel():
    """10+3 区域汇率 + 风险信号：**一张表**。

    原来这里是两张表（「区域汇率」与「宏观风险信号」），列的是同样的六个数字；
    信号表还把 1周/1月/3月 重列一遍，无触发时六行全是「—」。现在信号并成
    最后一列，无触发显示「—」，下面一行写明本期触发数。
    无数据时返回空串（调用方整节隐藏，不留空标题）。
    """
    try:
        import market_collect
        rows = market_collect.regional_rows()
    except Exception:  # noqa: BLE001 — 数据缺失不阻断页面
        return ""
    if not rows:
        return ""
    out = ['<div class="macro-table-wrap" role="region" '
           'aria-label="10+3 区域汇率与风险信号" tabindex="0">',
           '<table class="mh-fx"><thead><tr>'
           '<th scope="col">货币</th><th scope="col">最新</th><th scope="col">日期</th>'
           '<th scope="col">1周</th><th scope="col">1月</th><th scope="col">3月</th>'
           '<th scope="col">信号</th></tr></thead><tbody>']
    fired = []
    for r in rows:
        ch = r.get("chg") or {}
        labels, _meanings = _fx_signals(ch)
        if labels:
            fired.append((r.get("label") or "", " ".join(labels)))
        cls = ' class="risk-high"' if labels else ""
        out.append(
            '<tr%s><th scope="row">%s%s</th><td>%s</td><td>%s</td>'
            '<td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>'
            % (cls, html.escape(r.get("label") or ""),
               "（旧）" if r.get("stale") else "",
               html.escape(str(r.get("value_text") or r.get("value") or "")),
               html.escape(str(r.get("date") or "")),
               _pct_text(ch.get("7d")), _pct_text(ch.get("30d")), _pct_text(ch.get("90d")),
               html.escape(" ".join(labels) if labels else "—")))
    out.append("</tbody></table></div>")
    if fired:
        out.append('<p class="mh-fx-sum">本期 <strong>%d</strong> / %d 个货币触发阈值信号：%s。</p>'
                   % (len(fired), len(rows),
                      "、".join("%s（%s）" % (html.escape(n), html.escape(t))
                                for n, t in fired)))
    else:
        out.append('<p class="mh-fx-sum">本期 %d 个货币均未触发阈值信号。</p>' % len(rows))
    out.append(
        '<p class="note">信号由确定性阈值判定：1 个月 |Δ|≥2%% 记「波动」，'
        '3 个月对美元贬值 ≥4%% 记「本币压力」、≥6%% 记「贬值压力」；— 表示在阈值内。'
        '变动为正 = 美元升值、本币贬值。数据截至各序列最新观测日。'
        '全球利率与美元指数见 <a href="%s">每日简报「核心利率 / 汇率」</a>。</p>'
        % href("/index.html"))
    return "".join(out)


def _macro_fx_pointer():
    """首页指向宏观页的汇率栏目（首页不再重复那张 10+3 区域汇率表）。"""
    return ('<p class="note mh-fx-pointer">10+3 区域汇率与风险信号 → '
            '<a href="%s#fx">区域宏观研究</a></p>' % href("/macro.html"))


def _macro_kpi_strip():
    """宏观页「关键读数」：三块一眼能看的数。

    - 3 个月最大变动（哪个货币、多少）
    - 触发阈值信号的货币数
    - 有实际 GDP 增速的经济体数
    """
    try:
        import market_collect
        rows = market_collect.regional_rows()
    except Exception:  # noqa: BLE001 — 缺数据就不出这一条
        rows = []
    tiles = []
    best = None
    for r in rows:
        v = (r.get("chg") or {}).get("90d")
        if v is None:
            continue
        if best is None or abs(v) > abs(best[0]):
            best = (v, r.get("label") or "")
    if best:
        tiles.append('<div class="mh-kpi"><b>%+.2f%%</b>'
                     '<span>3 个月最大变动 · %s</span></div>'
                     % (best[0], html.escape(best[1])))
    if rows:
        n_fired = sum(1 for r in rows if _fx_signals(r.get("chg"))[0])
        tiles.append('<div class="mh-kpi"><b>%d<small> / %d</small></b>'
                     '<span>货币触发风险信号</span></div>' % (n_fired, len(rows)))
    snapshot = load_json(os.path.join(OUT, "macro", "indicators.json")) or {}
    countries = snapshot.get("countries") or {}
    have_gdp = sum(1 for c in countries.values()
                   if ((c.get("indicators") or {}).get("gdp_growth") or {}).get("observations"))
    if countries:
        tiles.append('<div class="mh-kpi"><b>%d<small> / %d</small></b>'
                     '<span>经济体有实际 GDP 增速</span></div>'
                     % (have_gdp, len(countries)))
    if not tiles:
        return ""
    return '<div class="mh-kpis">%s</div>' % "".join(tiles)


def _macro_indicator_panel(path=None):
    """10+3 年度指标：紧凑口径表 + 数据表（不再逐指标铺卡片）。"""
    path = path or os.path.join(OUT, "macro", "indicators.json")
    snapshot = load_json(path) or {}
    countries = snapshot.get("countries") or {}
    definitions = snapshot.get("indicators") or {}
    try:
        import macro_collect
        default_definitions = macro_collect.INDICATORS
    except ImportError:
        default_definitions = {}

    keys = ("gdp_growth", "inflation", "current_account", "reserves_months",
            "unemployment", "government_debt")
    labels = {
        "gdp_growth": "实际 GDP 增速", "inflation": "CPI 通胀",
        "current_account": "经常账户余额", "reserves_months": "储备覆盖进口",
        "unemployment": "失业率", "government_debt": "中央政府债务",
    }
    order = ("BN", "KH", "ID", "LA", "MY", "MM", "PH", "SG", "TH", "VN",
             "CN", "HK", "JP", "KR")
    economy_total = len(order)

    def valid_observations(row):
        valid = []
        if not isinstance(row, dict):
            return valid
        for obs in row.get("observations") or []:
            if not isinstance(obs, dict):
                continue
            try:
                year, value = int(obs.get("year")), float(obs.get("value"))
            except (TypeError, ValueError):
                continue
            if 1900 <= year <= 2200 and math.isfinite(value):
                valid.append((year, value))
        return valid

    def display_time(value):
        if not value:
            return "未知"
        text = str(value)
        if text.endswith("Z"):
            return text[:-1].replace("T", " ") + " UTC"
        return text.replace("T", " ")

    # --- 口径表：指标 / 定义 / 单位 / 覆盖 / 最新年份 ---
    spec_rows = []
    headers = ['<th scope="col">经济体</th>']
    for key in keys:
        spec = dict(default_definitions.get(key) or {})
        saved = definitions.get(key) or {}
        if isinstance(saved, dict):
            spec.update(saved)
        label = spec.get("label") or labels[key]
        unit = spec.get("unit") or ""
        definition = (spec.get("definition_zh") or spec.get("definition")
                      or "指标定义暂缺。")
        covered, years = [], []
        for code in order:
            row = ((countries.get(code) or {}).get("indicators") or {}).get(key) or {}
            valid = valid_observations(row)
            if valid:
                covered.append(code)
                years.append(max(y for y, _ in valid))
        year_text = "—"
        if years:
            lo, hi = min(years), max(years)
            year_text = str(lo) if lo == hi else "%d–%d" % (lo, hi)
        spec_rows.append(
            "<tr><th scope=\"row\">%s</th><td>%s</td><td>%s</td>"
            "<td>%d/%d</td><td>%s</td></tr>"
            % (html.escape(label), html.escape(definition), html.escape(unit or "—"),
               len(covered), economy_total, html.escape(year_text)))
        # 表头单行：只放指标名，单位已在上方口径表，避免两行表头
        headers.append('<th scope="col">%s</th>' % html.escape(label))
    headers.append('<th scope="col">主观测年</th>')

    caliber_table = (
        '<div class="macro-table-wrap" role="region" aria-label="指标口径表" tabindex="0">'
        '<table><thead><tr><th scope="col">指标</th><th scope="col">定义</th>'
        '<th scope="col">单位</th><th scope="col">覆盖</th>'
        '<th scope="col">最新观测年</th></tr></thead><tbody>%s</tbody></table></div>'
        % "".join(spec_rows))

    # --- 数据表：经济体 × 指标（年份只在偏离主观测年时标出，避免整列重复 2025）---
    body_rows = []
    for code in order:
        country = countries.get(code) or {}
        name = country.get("name") or COUNTRY_NAMES_ZH.get(code.lower(), code)
        # 主观测年 = 该经济体各指标最新观测年的众数
        tally = {}
        for key in keys:
            row = (country.get("indicators") or {}).get(key) or {}
            valid = valid_observations(row)
            if valid:
                y = max(v[0] for v in valid)
                tally[y] = tally.get(y, 0) + 1
        modal_year = max(tally, key=lambda y: tally[y]) if tally else None
        cells = ['<th scope="row">%s</th>' % html.escape(name)]
        for key in keys:
            row = (country.get("indicators") or {}).get(key) or {}
            valid = valid_observations(row)
            if not valid:
                cells.append('<td><span>—</span></td>')
                continue
            year, value = max(valid, key=lambda pair: pair[0])
            digits = row.get("digits", 1)
            try:
                value_text = ("%%.%df" % max(0, min(4, int(digits)))) % value
            except (TypeError, ValueError):
                value_text = "%.1f" % value
            stale = row.get("status") == "stale"
            # 只有偏离主观测年或沿用旧值时才显示年份，其余格保持干净
            mark = ""
            if stale or (modal_year is not None and year != modal_year):
                mark = '<small>%d%s</small>' % (year, "†" if stale else "")
            cells.append('<td><span>%s</span>%s</td>' % (html.escape(value_text), mark))
        cells.append('<td><span>%s</span></td>'
                     % (html.escape(str(modal_year)) if modal_year else "—"))
        body_rows.append("<tr>%s</tr>" % "".join(cells))

    refresh = snapshot.get("refresh") or {}
    source = snapshot.get("source") or {}
    status_map = {"ok": "完整", "partial": "部分更新", "failed": "更新失败"}
    status = status_map.get(refresh.get("status"), "状态未知")
    checked = display_time(refresh.get("attempted_at") or source.get("retrieved_at"))

    return (
        caliber_table
        + '<div class="macro-table-wrap macro-num" role="region" aria-label="10+3 年度宏观指标表" tabindex="0">'
        '<table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>'
        % ("".join(headers), "".join(body_rows))
        + '<p class="note">每格只显示数值，观测年统一标在行尾「主观测年」；只有偏离该年的'
        '指标才在格内标出年份（如旧数据），† 表示本轮抓取失败、沿用上次成功值。年度序列不是实时数据，'
        '各经济体最新年份不同，不能当作同年横截面比较。— 表示当前无可用观测，不代表零；中央政府债务指标覆盖有限。'
        '数据源 World Bank Indicators API，最近一轮抓取 %s（%s），'
        '指标代码与原始接口见 <a href="%s">方法论</a>。</p>'
        % (html.escape(checked), html.escape(status), href("/methodology.html"))
    )

def _macro_country_coverage_panel(material):
    coverage = (material or {}).get("country_coverage") or {}
    order = ("BN", "KH", "ID", "LA", "MY", "MM", "PH", "SG", "TH", "VN", "CN", "HK", "JP", "KR")
    rows = []
    for code in order:
        key = code.lower()
        entry = coverage.get(key) or {}
        count = int(entry.get("count") or 0)
        latest = entry.get("latest") or "—"
        rows.append('<li>%s<strong>%d</strong><small>近 45 日宏观信号 · 最近 %s</small></li>'
                    % (html.escape(COUNTRY_NAMES_ZH.get(key, code)), count, html.escape(latest)))
    return ('<ul class="macro-coverage">%s</ul>' % "".join(rows) +
            '<p class="note">按公开情报标题/摘要的宏观词规则统计，不代表该国风险评级或监测完整度；'
            '未命中表示当前筛选窗口内没有可识别条目。</p>')


def _md_ol_items(block):
    """把 markdown 有序列表拆成条目文本（支持跨行；空行止）。"""
    items, cur = [], None
    for line in (block or "").splitlines():
        m = re.match(r"^\s*\d+\.\s+(.*)$", line)
        if m:
            if cur is not None:
                items.append(cur.strip())
            cur = m.group(1)
        elif cur is not None:
            if not line.strip():
                items.append(cur.strip())
                cur = None
            else:
                cur += " " + line.strip()
    if cur is not None:
        items.append(cur.strip())
    return items


def _cite_html(text):
    """转义 + 把 [E4] / [D21] 这类证据编号做成弱化样式。"""
    return re.sub(r"\[([EDM]\d+)\]", r'<span class="mh-cite">[\1]</span>',
                  html.escape(text or ""))


def _split_chain(text):
    """拆周报的传导机制条目。

    原文形如：
      **冲击：… → 变量：… → 经济体/区域影响：… → 可观察后果：…**。理论框架：…；关键假设：…
    返回 (steps, tail) 或 None；steps = [(label, text), ...]。
    """
    m = re.match(r"^\*\*(.+?)\*\*\s*[。.]?\s*(.*)$", text or "", re.S)
    if not m:
        return None
    steps = []
    for seg in m.group(1).split("→"):
        seg = seg.strip()
        if not seg:
            continue
        mm = re.match(r"^([^：:]{1,24})[：:]\s*(.+)$", seg, re.S)
        steps.append((mm.group(1).strip(), mm.group(2).strip()) if mm else ("", seg))
    if len(steps) < 2:
        return None
    return steps, m.group(2).strip()



def _md_list_items(block):
    """markdown 列表条目（有序 `1. ` 与无序 `- ` 都认；支持跨行；空行止）。"""
    items, cur = [], None
    for line in (block or "").splitlines():
        m = re.match(r"^\s*(?:\d+[.)]|[-*+])\s+(.*)$", line)
        if m:
            if cur is not None:
                items.append(cur.strip())
            cur = m.group(1)
        elif cur is not None:
            if not line.strip():
                items.append(cur.strip())
                cur = None
            else:
                cur += " " + line.strip()
    if cur is not None:
        items.append(cur.strip())
    return items


def _judge_parts(item):
    """一条判断 → [(label, text), ...]。支持一条里同时含「事实」+「推断」两段。"""
    m = re.match(r"^\*\*(.{1,10}?)\*\*\s*[:：]\s*(.+)$", item or "", re.S)
    if not m:
        return [("", item or "")]
    label, rest = m.group(1).strip(), m.group(2).strip()
    if label != "推断":
        mm = re.search(r"\*\*(推断|分析推断)\*\*\s*[:：]\s*", rest)
        if mm:
            return [(label, rest[:mm.start()].strip()), ("推断", rest[mm.end():].strip())]
    return [(label, rest)]


def _thesis_parts(block):
    """「本期论点」块 → (总纲文本, 记分卡 HTML)。缺块返回 ("", "")。"""
    if not (block or "").strip():
        return "", ""
    lines = block.splitlines()[1:]  # 去掉标题行
    para, tbl = [], []
    for ln in lines:
        t = ln.strip()
        if t.startswith("|"):
            tbl.append(t)
        elif t and not tbl and not t.startswith("#"):
            para.append(t)
    thesis = " ".join(para)
    score_html = ""
    if len(tbl) >= 2:
        score_html = '<div class="mh-score-wrap">%s</div>' % md2html("\n".join(tbl))
    return thesis, score_html


def _scenario_table(block):
    """「风险情景与证伪条件」块里的第一张表 → HTML（含概率条）。没有返回 ""。"""
    tbl = [ln.strip() for ln in (block or "").splitlines() if ln.strip().startswith("|")]
    if len(tbl) < 3:
        return ""
    return '<div class="mh-scenario-wrap">%s</div>' % md2html("\n".join(tbl))

def _mj_fmt(series, value):
    """按市场序列的 fmt 格式化读数（SERIES 与 REGIONAL_FX 都认）。"""
    try:
        import market_collect
        info = (market_collect.SERIES.get(series)
                or market_collect.REGIONAL_FX.get(series) or {})
        if info.get("fmt"):
            return info["fmt"].format(value)
    except Exception as exc:  # noqa: BLE001
        log.debug("render.mj_fmt_failed", series=series, error=str(exc)[:120])
    return ("%g" % value) if isinstance(value, (int, float)) else "—"


def _mj_cond_text(e):
    """结算命题的口语化：`USDJPY ≤ 158`、`USDCNY 6.60–6.80` 或事件名。"""
    if e.get("op") == "event":
        label = e.get("event") or ""
        try:
            import macro_events
            label = (macro_events.EVENTS.get(label) or {}).get("label") or label
        except Exception as exc:  # noqa: BLE001
            log.debug("render.mj_event_label_failed", error=str(exc)[:120])
        if isinstance(e.get("lo"), (int, float)):
            return "事件 · %s（≥ %g）" % (label, e["lo"])
        return "事件 · %s" % label
    sym = {">=": "≥", "<=": "≤", ">": ">", "<": "<"}.get(e.get("op") or "", e.get("op") or "")
    s = e.get("series") or ""
    if e.get("op") == "range":
        return "%s %s–%s" % (s, _mj_fmt(s, e.get("lo")), _mj_fmt(s, e.get("hi")))
    return "%s %s %s" % (s, sym, _mj_fmt(s, e.get("lo")))


def _quarterly_files():
    """out/quarterly/*.md 按日期倒序 → [(day, path)]。"""
    d = os.path.join(OUT, "quarterly")
    try:
        names = [n for n in os.listdir(d) if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.md", n)]
    except OSError as exc:
        log.debug("render.quarterly_dir_missing", error=str(exc)[:120])
        return []
    names.sort(reverse=True)
    return [(n[:-3], os.path.join(d, n)) for n in names]


def _quarter_label(day):
    """2026-12-31 → 2026Q4。"""
    try:
        d = date.fromisoformat(day)
    except ValueError:
        log.debug("render.quarter_label_bad_date", day=str(day)[:20])
        return day
    return "%dQ%d" % (d.year, (d.month - 1) // 3 + 1)


def _strip_report_head(text):
    """去掉报告正文的 H1 与头部引用块：独立页已由 page() 渲染标题与 kicker，
    不剥掉会重复出现一次「10+3 区域季度研究报告」和两行元信息。"""
    lines = (text or "").splitlines()
    i = 0
    # 跳过 H1
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines) and lines[i].startswith("# "):
        i += 1
    # 跳过紧跟的引用块（元信息）
    while i < len(lines) and (not lines[i].strip() or lines[i].lstrip().startswith(">")):
        i += 1
    rest = "\n".join(lines[i:])
    # 没有可剥的头部时原样返回（含尾部换行），避免调用方比较时出现无意义差异
    return rest if i else (text or "")


def _quarter_toc(text):
    """从报告正文抽二级/三级标题 → 目录条目 [(level, title, anchor)]。"""
    out = []
    for line in (text or "").splitlines():
        m = re.match(r"^(#{2,3})\s+(.*)$", line)
        if not m:
            continue
        title = re.sub(r"\*\*|__|`", "", m.group(2)).strip()
        if not title or title == "证据索引":
            continue
        anchor = re.sub(r"[^\w\u4e00-\u9fff-]+", "-", title).strip("-")[:60].lower()
        out.append((len(m.group(1)), title, anchor))
    return out


def _quarter_meta(text):
    """从报告头部引用块抽「报告季度 / 生成时间」。"""
    meta = {}
    for line in (text or "").splitlines()[:12]:
        if not line.startswith(">"):
            continue
        for key in ("报告季度", "生成时间", "范围"):
            m = re.search(key + r"[：:]\s*([^·>]+)", line)
            if m:
                meta.setdefault(key, m.group(1).strip())
    return meta


_QUARTER_GENERIC = ("10+3 区域季度研究报告", "10+3 Regional Quarterly Report")


def _quarter_title(text):
    """文章标题（观点式、高度概括全文）：取正文 H1；H1 是通用名或缺失时返回空串。

    不再退到第一章标题——那是某一章的标题，不是全文标题。没有标题的旧报告用
    quarterly_report.py --title-only 补，或重新生成（提示词要求 TITLE 行）。
    """
    for line in (text or "").splitlines():
        m = re.match(r"^#\s+(.+)$", line)
        if m:
            h1 = re.sub(r"\*\*|__|`", "", m.group(1)).strip()
            if h1 and not any(h1.startswith(g) for g in _QUARTER_GENERIC):
                return h1
            return ""
    return ""


def _quarter_cover(day, label, meta, toc, n_src, title=None):
    """报告封面：刊头 + 文章标题 + 期次 + 元信息 + 目录。专业报告的第一页。"""
    heading = title or ""
    toc_html = "".join(
        '<li class="ql-toc-l%d"><a href="#%s">%s</a></li>'
        % (min(lv, 3), html.escape(anchor, quote=True), html.escape(title))
        for lv, title, anchor in toc)
    meta_rows = "".join(
        '<div class="ql-meta-row"><dt>%s</dt><dd>%s</dd></div>'
        % (html.escape(k), html.escape(v))
        for k, v in (("报告季度", meta.get("报告季度") or label),
                     ("发布", day),
                     ("范围", meta.get("范围") or "10+3 十三个成员 · 中国香港单列"),
                     ("证据条目", "%d 条（E# 情报 / D# 年度面板 / M# 市场定价）" % n_src)))
    return (
        '<section class="ql-cover">'
        '<p class="ql-kicker">10+3 REGIONAL QUARTERLY · 季度深度研究</p>'
        + (('<h2 class="ql-title">%s</h2>' % html.escape(heading)) if heading else "")
        + '<p class="ql-sub">%s · 10+3 区域宏观研究季报 · 周期定位、经济体分化、专题分析与季度判断</p>'
        '<dl class="ql-meta">%s</dl>'
        '<nav class="ql-toc"><p class="ql-toc-h">目录</p><ol>%s</ol></nav>'
        '</section>' % (html.escape(label), meta_rows, toc_html))


def _quarterly_panel():
    """季报：报告式封面 + 目录 + 正文，融入区域宏观研究页。"""
    files = _quarterly_files()
    if not files:
        return ""
    latest_day, latest_path = files[0]
    try:
        with open(latest_path, encoding="utf-8") as f:
            raw = f.read()
    except OSError as exc:
        log.warn("render.quarterly_unreadable", path=latest_path, error=str(exc)[:160])
        return ""
    label = _quarter_label(latest_day)
    meta = _quarter_meta(raw)
    toc = _quarter_toc(raw)
    n_src = len(re.findall(r"(?m)^- \[[EDM]\d+\]", raw))

    # 每期独立页（供打印/分享/归档），仍在 /quarterly/ 下，但导航不再单列
    rows = []
    for day, path in files:
        dlabel = _quarter_label(day)
        url = "/quarterly/%s.html" % day
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
        except OSError as exc:
            log.warn("render.quarterly_page_unreadable", path=path, error=str(exc)[:160])
            continue
        dtoc = _quarter_toc(text)
        dmeta = _quarter_meta(text)
        dsrc = len(re.findall(r"(?m)^- \[[EDM]\d+\]", text))
        dtitle = _quarter_title(text)
        body = ('<p class="note"><a href="%s#quarterly">返回区域宏观研究</a> · '
                '<a href="%s">往期季报</a></p>%s%s'
                % (href("/macro.html"), href("/quarterly/index.html"),
                   _quarter_cover(day, dlabel, dmeta, dtoc, dsrc, title=dtitle),
                   _md_with_figures(_strip_report_head(text))))
        doc_title = ("%s · 10+3 区域宏观研究季报 · geointel" % dtitle) if dtitle else None
        write("quarterly/%s.html" % day,
              page("10+3 区域宏观研究季报", "%s · 季度深度研究" % dlabel, body,
                   "macro", big=False, urlpath=url, doc_title=doc_title))
        row = ('<li><a href="%s">%s · %s</a> <span class="note">%s</span></li>'
               % (href(url), html.escape(dlabel), html.escape(dtitle), html.escape(day))
               if dtitle else
               '<li><a href="%s">%s</a> <span class="note">%s</span></li>'
               % (href(url), html.escape(dlabel), html.escape(day)))
        rows.append(row)
    write("quarterly/index.html",
          page("10+3 区域宏观研究季报 · 往期", "季报 · 报告索引",
               '<p class="lede">按季度归档的 10+3 区域深度研究：周期定位、逐经济体分化、'
               '专题分析、风险矩阵、季度判断与政策建议。每期判断带概率与可机读结算命题，'
               '到期由系统自动结算并计 Brier。</p><ul class="index-list">%s</ul>'
               % ("".join(rows) or "<li>暂无季报。</li>"),
               "macro", big=False, urlpath="/quarterly/index.html"))

    # 已废弃的独立入口页：季报并入宏观页后不再生成，但旧文件会留在 docs/ 里，
    # 带着过期导航，CI 的「导航只能有一种」门禁会因此失败。主动清掉。
    stale = os.path.join(SITE, "quarterly.html")
    if os.path.exists(stale):
        try:
            os.remove(stale)
            log.info("render.quarterly_entry_removed", path=stale)
        except OSError as exc:
            log.warn("render.quarterly_entry_remove_failed", error=str(exc)[:160])

    cover = _quarter_cover(latest_day, label, meta, toc, n_src, title=_quarter_title(raw))
    body_html = _md_with_figures(_strip_report_head(raw))
    more = ""
    if len(files) > 1:
        more = ('<p class="note">往期：%s · <a href="%s">全部季报</a></p>'
                % ("、".join('<a href="%s">%s</a>'
                             % (href("/quarterly/%s.html" % d),
                                html.escape(_quarter_label(d)))
                             for d, _p in files[1:5]),
                   href("/quarterly/index.html")))
    return (
        '<section class="ql-report" id="quarterly">'
        '<div class="ql-band"><span>季度深度研究</span>'
        '<span class="ql-band-r">%s</span></div>'
        '%s%s'
        '<p class="note ql-foot">本页为最新一期季报全文。'
        '<a href="%s">单独打开 %s（便于打印与分享）</a> · '
        '<a href="%s">全部季报</a></p>%s</section>'
        % (html.escape(label), cover, body_html,
           href("/quarterly/%s.html" % latest_day), html.escape(label),
           href("/quarterly/index.html"), more))


def _macro_journal_panel():
    """判断记分卡台账：周报 J 编号判断的概率 · 可机读结算命题 · 到期结果 · Brier 校准。"""
    try:
        import macro_journal
        entries = macro_journal.load_journal()
    except Exception as exc:  # noqa: BLE001
        log.warn("render.macro_journal_failed", error=str(exc)[:200])
        return ""
    if not entries:
        return ""
    try:
        import store
        latest = store.latest_market()
    except Exception as exc:  # noqa: BLE001
        log.warn("render.mj_latest_market_failed", error=str(exc)[:200])
        latest = {}
    today = datetime.now(timezone.utc).date()
    try:
        st = macro_journal.summary(entries)
    except Exception as exc:  # noqa: BLE001
        log.warn("render.mj_summary_failed", error=str(exc)[:200])
        st = {"resolved": 0, "hits": 0, "open": 0, "unspecified": 0,
              "hit_rate": None, "mean_brier": None}

    rows = []
    for e in sorted(entries, key=lambda x: (x.get("report") or "", x.get("id") or ""),
                    reverse=True):
        eid = "%s · %s" % ((e.get("report") or "")[5:], e.get("id") or "")
        prob = e.get("prob")
        prob_txt = ("%g%%" % prob) if isinstance(prob, (int, float)) else "—"
        spec = _mj_cond_text(e) if (e.get("series") or e.get("op") == "event") else "—"
        due = e.get("due") or "—"
        cur = "—"
        lv = (latest or {}).get(e.get("series") or "")
        if lv and isinstance(lv.get("value"), (int, float)):
            cur = "%s <small>%s</small>" % (html.escape(_mj_fmt(e["series"], lv["value"])),
                                             html.escape(str(lv.get("date") or "")[5:]))
        if e.get("op") == "event" and e.get("evidence"):
            cur = "%s" % html.escape(str(e["evidence"])[:60])
        status = e.get("status")
        if status == "resolved":
            hit = e.get("occurred")
            res = ('<span class="mj-tag %s">%s</span> <small>Brier %s</small>'
                   % ("mj-hit" if hit else "mj-miss", "命中" if hit else "未命中",
                      ("%.3f" % e["brier"]) if e.get("brier") is not None else "—"))
        elif status == "unresolvable":
            res = '<span class="mj-tag mj-wait">无法结算</span>'
        elif status == "open":
            try:
                days = (date.fromisoformat(due) - today).days
            except ValueError:
                log.debug("render.mj_bad_due", due=due)
                days = None
            res = '<span class="mj-tag mj-wait">%s</span>' % (
                "今日到期" if days is not None and days <= 0 else
                ("%d 天后" % days if days is not None else "在役"))
        else:
            res = '<span class="mj-tag mj-wait">未绑定命题</span>'
        rows.append(
            '<tr><td class="mj-id">%s</td><td class="mj-claim">%s</td><td class="num">%s</td>'
            '<td class="mj-spec">%s</td><td class="num">%s</td><td class="num">%s</td>'
            '<td>%s</td></tr>'
            % (html.escape(eid), html.escape(e.get("claim") or ""), html.escape(prob_txt),
               html.escape(spec), html.escape(due), cur, res))

    # 标志性图形：取第一条有当前读数的在役判断，画「阈值线 + 当前点 + 概率条」。
    # 这是本页独有的视觉行为——把「判断 → 可证伪 → 会被对账」一眼说清。
    life_svg = ""
    try:
        import charts
        for e in sorted(entries, key=lambda x: (x.get("report") or "", x.get("id") or "")):
            if e.get("status") != "open" or not e.get("series"):
                continue
            lv = (latest or {}).get(e.get("series") or "")
            if not lv or not isinstance(lv.get("value"), (int, float)):
                continue
            life_svg = charts.figure(
                "4", "一条判断的完整生命：给定概率、当前读数与证伪阈值",
                "（%s · %s）" % (e.get("series"), _mj_cond_text(e)),
                charts.judgment_life({
                    "claim": e.get("claim") or "", "prob": e.get("prob") or 0,
                    "series": e.get("series"), "op": e.get("op"),
                    "lo": e.get("lo"), "hi": e.get("hi"),
                    "cur": lv.get("value"), "due": e.get("due") or "",
                    "thr_text": _mj_fmt(e.get("series"), e.get("lo")),
                    "cur_text": _mj_fmt(e.get("series"), lv.get("value")),
                }),
                "行情接口 · 判断台账",
                "虚线为证伪阈值；实心点为当前读数；底部横条为给定概率。"
                "到期按行情自动结算并计 Brier。",
                legend_items=[(charts.ACCENT, "证伪阈值"), (charts.C3, "当前读数")])
            break
    except Exception as exc:  # noqa: BLE001
        log.warn("render.journal_life_chart_failed", error=str(exc)[:160])

    parts = [
        '<section class="mh-journal" id="journal">'
        '<div class="mh-hero-top"><h2>判断记分卡台账</h2>'
        '<span class="mh-range">到期按行情自动结算 · 计 Brier</span></div>'
        '<p class="mh-jlede">周报每期给出 3–4 条带编号的 J 判断，写明概率、期限、证伪阈值，'
        '并绑定一条可机读的结算命题（如 <code>USDJPY ≤ 158 @2027-01-20</code>）。'
        '到期由系统按市场序列自动结算——不经人手、不看新闻——命中与否和 Brier 分公开可查。</p>'
        + life_svg,
        '<p class="mh-jsum">已结算 <b>%s</b> 条 · 命中 <b>%s</b>'
        % (st.get("resolved", 0), st.get("hits", 0)),
    ]
    if st.get("hit_rate") is not None:
        parts.append('（%s%%）' % ("%g" % st["hit_rate"]))
    if st.get("mean_brier") is not None:
        parts.append(' · 平均 Brier <b>%.3f</b>' % st["mean_brier"])
    parts.append(' · 在役 <b>%s</b> 条</p>' % st.get("open", 0))
    try:
        vd = macro_journal.verdict(entries, latest)
    except Exception as exc:  # noqa: BLE001
        log.debug("render.mj_verdict_failed", error=str(exc)[:120])
        vd = {}
    try:
        pol = macro_journal.polarity_issues(entries)
    except Exception as exc:  # noqa: BLE001
        log.debug("render.mj_polarity_failed", error=str(exc)[:120])
        pol = []
    if pol:
        parts.append('<p class="mh-jwarn">结算命题方向与判断文字相反，会反向计分：%s</p>'
                     % html.escape("；".join(pol)))
    if vd.get("all_satisfied") and vd.get("total", 0) >= 2:
        parts.append('<p class="mh-jwarn">注意：在役 %d 条结算命题在当前读数下已全部成立——'
                     '本期判断卡押的是「现状延续」，对新增信息的贡献有限。'
                     '按规则，下一期至少一条应押「变化」。</p>' % vd["total"])
    elif vd.get("monotone") and vd.get("total", 0) >= 2:
        parts.append('<p class="mh-jwarn">注意：在役 %d 条判断的比较方向全部相同（%s），'
                     '缺少对冲判断。</p>' % (vd["total"], html.escape(vd["dirs"][0])))
    parts.append(
        '<div class="macro-table-wrap"><table class="mh-jou"><thead><tr>'
        '<th scope="col">期次 · 编号</th><th scope="col">判断</th><th scope="col">概率</th>'
        '<th scope="col">结算命题</th><th scope="col">到期</th><th scope="col">当前</th>'
        '<th scope="col">结果</th></tr></thead><tbody>%s</tbody></table></div>'
        '<p class="note">结算口径：取到期日当天或之前最近一条观测（最多回看 7 天）与阈值比较；'
        '区间命题看是否落在区间内。没有可用观测记「无法结算」，不猜、不补值。'
        'Brier 越低越好（0.25 ≈ 抛硬币）。</p></section>'
        % "".join(rows))
    return "".join(parts)


_BOLD_LINE_RE = re.compile(r"(?m)^(\*\*[^*\n]{2,40}\*\*)[ \t]*\n(?=[^\s|#>])")


def _space_after_headline(md_text):
    """在「加粗短标题」后补一个空行。

    md2html 把连续两行非空文本并成 <ul class="items"><li>…，于是本期论点的
    短标题与展开段会被渲染成两个项目符号。补空行后标题是独立 <p><strong>。</p>
    """
    return _BOLD_LINE_RE.sub(lambda m: m.group(1) + "\n\n", md_text or "")


def _macro_weekly_panel():
    """Render latest weekly report excerpt, archive index and dated static report pages."""
    source_dir = os.path.join(OUT, "macro-weekly")
    try:
        files = [os.path.join(source_dir, name) for name in os.listdir(source_dir)
                 if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.md", name)]
    except OSError:
        files = []
    files.sort(reverse=True)
    archive_rows = []
    latest_raw = ""
    latest_path = None
    for path in files:
        day = os.path.basename(path)[:-3]
        try:
            with open(path, encoding="utf-8") as f:
                raw = f.read()
        except OSError:
            continue
        if latest_path is None:
            latest_raw = raw
            latest_path = path
        report_html = md2html(_normalize_scope(_space_after_headline(raw)))
        report_path = "/macro-weekly/%s.html" % day
        report_body = ('<p class="note"><a href="%s">返回宏观研究</a> · '
                       '<a href="%s">报告归档</a></p>%s'
                       % (href("/macro.html"), href("/macro-weekly/index.html"), report_html))
        write("macro-weekly/%s.html" % day,
              page("10+3宏观研究周报", "周报 · %s" % day, report_body,
                   "macro", big=False, urlpath=report_path))
        archive_rows.append('<li><a href="%s">%s</a></li>' % (href(report_path), html.escape(day)))

    archive_body = ('<p class="lede">覆盖 10+3 的 13 个成员（东盟十国加中国、日本、韩国），并单列中国香港经济体的监测数据。按周归档的 10+3宏观研究周报，每期均含证据编号、'
                    '传导机制、风险情景与下周监测清单；自动化研究材料不代表 AMRO 官方观点。</p>'
                    '<ul class="plain-list">%s</ul>' % ("".join(archive_rows) or "<li>暂无周报。</li>"))
    write("macro-weekly/index.html",
          page("10+3宏观研究周报 · 归档", "周报 · 报告索引", archive_body,
               "macro", big=False, urlpath="/macro-weekly/index.html"))
    if not latest_raw:
        return ('<p class="note">周报尚未生成。云端周度任务启用后，报告将在此更新；'
                '归档入口：<a href="%s">周报列表</a>。</p>' % href("/macro-weekly/index.html"))

    # 研究台读两节：核心判断（结论）+ 传导机制（链条），全文进单期页面。
    # 事实段不摘——它与「年度指标」表是同一批数据，避免读两遍。
    #
    # 2026-12-19：摘录从「整段 markdown 直出」改成结构化——核心判断做成
    # 带「事实/推断」徽标的卡片；传导机制拆成 冲击 → 变量 → 影响 → 可观察后果
    # 四段链。原文不动（全文页照旧），只是不再把四段长句堆成一段。
    latest_day = os.path.basename(latest_path)[:-3]
    blocks = re.split(r"(?m)^## ", latest_raw)
    head = blocks[0] if blocks else ""
    thesis_blk = judge_blk = chain_blk = scenario_blk = ""
    for blk in blocks[1:]:
        title = blk.splitlines()[0].strip() if blk.splitlines() else ""
        if title.startswith("本期论点"):
            thesis_blk = blk
        elif title.startswith("本周核心判断"):
            judge_blk = blk
        elif title.startswith("传导机制与宏观含义"):
            chain_blk = blk
        elif title.startswith("风险情景与证伪条件"):
            scenario_blk = blk

    links = ('<p class="macro-report-links">'
             '<a href="%s">阅读 %s 全文（含风险情景与证据索引）→</a>'
             '<a href="%s">全部报告</a></p>'
             % (href("/macro-weekly/%s.html" % latest_day), html.escape(latest_day),
                href("/macro-weekly/index.html")))

    thesis_txt, score_html = _thesis_parts(thesis_blk)
    judgments = [_judge_parts(it) for it in _md_list_items(judge_blk)]
    judgments = [j for j in judgments if j]
    chains = [c for c in (_split_chain(it) for it in _md_list_items(chain_blk)) if c]
    scen_html = _scenario_table(scenario_blk)

    if not judgments or not chains:
        # 解析不出来就退回旧渲染，页面不至于空白
        excerpt = head + "".join("## " + b for b in (judge_blk, chain_blk) if b)
        report_html = md2html(_normalize_scope(_space_after_headline(excerpt or latest_raw)))
        return '<div class="macro-report-brief">%s</div>%s' % (report_html, links)

    mrange = re.search(r"监测区间[：:]\s*([^·\n]+)", head)
    range_text = mrange.group(1).strip() if mrange else latest_day
    range_text = range_text.replace(" 至 ", " → ")

    judge_html = "".join(
        '<li>%s</li>' % "".join(
            '<span class="mh-b%s">%s</span><p>%s</p>'
            % (" mh-infer" if lab == "推断" else "", html.escape(lab) if lab else "·",
               _cite_html(txt))
            for lab, txt in parts)
        for parts in judgments)
    chain_html = "".join(
        '<div class="mh-chain"><div class="mh-chain-grid">%s</div>%s</div>'
        % ("".join('<div class="mh-step"><span class="mh-k">%s</span>'
                   '<span class="mh-v">%s</span></div>' % (html.escape(k), _cite_html(v))
                   for k, v in steps),
           ('<p class="mh-chain-note">%s</p>' % _cite_html(tail)) if tail else "")
        for steps, tail in chains)

    if thesis_txt or score_html:
        hero = (
            '<section class="mh-hero">'
            '<div class="mh-hero-top"><h2>本期论点</h2>'
            '<span class="mh-range">%s</span></div>'
            '%s%s</section>'
            % (html.escape(range_text),
               ('<p class="mh-thesis-line">%s</p>' % _cite_html(thesis_txt)) if thesis_txt else "",
               score_html))
        body_mid = ('<h2>本周核心判断</h2><ol class="mh-judge">%s</ol>' % judge_html)
    else:
        hero = (
            '<section class="mh-hero">'
            '<div class="mh-hero-top"><h2>本周核心判断</h2>'
            '<span class="mh-range">%s</span></div>'
            '<ol class="mh-judge">%s</ol></section>'
            % (html.escape(range_text), judge_html))
        body_mid = ""
    tail = ('<h2>风险情景与证伪条件</h2>%s' % scen_html) if scen_html else ""
    return (hero + links + body_mid
            + '<h2>传导机制与宏观含义</h2>'
            + '<div class="mh-chains">%s</div>' % chain_html + tail)


def _evidence_rows(rows, tr, limit=10):
    """支撑情报：标题（中文）+ 来源 + 日期 + 中文摘要；英文摘要不显示，保持页面语言一致。"""
    out = []
    for it in (rows or [])[:limit]:
        title = it.get("title") or ""
        shown = tr.get(title) or title
        hover = (' title="%s"' % html.escape(title)) if shown != title else ""
        summary = re.sub(r"\s+", " ", (it.get("summary") or "")).strip()
        letters = [c for c in summary if c.isalpha()]
        if letters and sum(1 for c in letters if "\u4e00" <= c <= "\u9fff") / len(letters) < 0.5:
            summary = ""  # 英文摘要不进中文页面，标题已有译文
        summary = summary[:120] + ("…" if len(summary) > 120 else "")
        out.append(
            '<li><div class="when">%s</div><div><p class="what"><a href="%s"%s>%s</a></p>'
            '%s<p class="note">%s</p></div></li>'
            % (html.escape((it.get("published") or "")[:10] or "—"),
               html.escape(it.get("link") or "#"), hover, html.escape(shown),
               ('<p class="ev-sum">%s</p>' % html.escape(summary)) if summary else "",
               html.escape(_source_name(it.get("source")))))
    return "".join(out) or '<li>暂无材料。</li>'


def _amro_lede_block():
    """首屏定调：一句话论点 + 三个关键数字。取代原来的导语段落。"""
    rows = _macro_weekly_rows()
    if not rows:
        return ""
    latest = rows[0]
    thesis = latest.get("thesis") or ""
    tiles = []
    for label, value, sub in latest.get("kpis") or []:
        tiles.append('<div class="am-kpi"><b>%s</b><span>%s</span><small>%s</small></div>'
                     % (_e(value), _e(label), _e(sub)))
    return (
        '<section class="am-lede">'
        '<p class="am-kicker">10+3 区域宏观研究 · %s</p>'
        '<h2 class="am-thesis">%s</h2>'
        '<p class="am-deck">%s</p>'
        '<div class="am-kpis">%s</div>'
        '<p class="am-meta">%s · <a href="%s">本期周报全文</a> · '
        '<a href="%s">季度深度研究</a></p>'
        '</section>'
        % (_e(latest.get("label") or ""), _e(thesis),
           _e(latest.get("deck") or ""), "".join(tiles),
           _e(latest.get("range") or ""),
           href("/macro-weekly/%s.html" % latest.get("day")),
           href("/quarterly/%s.html" % (latest.get("qday") or "")) if latest.get("qday")
           else href("/macro.html#quarterly")))


def _macro_weekly_rows():
    """读最新周报，抽出论点、区间、三个关键数（供首屏与图表）。"""
    d = os.path.join(OUT, "macro-weekly")
    try:
        names = [n for n in os.listdir(d) if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.md", n)]
    except OSError as exc:
        log.debug("render.weekly_dir_missing", error=str(exc)[:120])
        return []
    names.sort(reverse=True)
    out = []
    qfiles = _quarterly_files()
    for name in names[:1]:
        day = name[:-3]
        try:
            with open(os.path.join(d, name), encoding="utf-8") as f:
                raw = f.read()
        except OSError as exc:
            log.warn("render.weekly_unreadable", day=day, error=str(exc)[:160])
            continue
        blocks = re.split(r"(?m)^## ", raw)
        thesis, thesis_deck, rng, kpis = "", "", "", []
        for b in blocks[1:]:
            t0 = b.splitlines()[0].strip() if b.splitlines() else ""
            if t0.startswith("本期论点"):
                body = [ln.strip() for ln in b.splitlines()[1:] if ln.strip()
                        and not ln.strip().startswith("|")]
                # 首屏是 34px 的大标题，[M9][M11][E9] 这种编号在里面很碍眼；
                # 编号在正文与证据索引里保留，标题只留判断本身。
                joined = re.sub(r"\s*\[[EDM]\d+\]", "", " ".join(body)).strip()
                # 短标题（加粗单行）+ 一句展开：2026-12-22 起周报首行写 **短标题**
                mh = re.match(r"^\*\*(.+?)\*\*\s*(.*)$", " ".join(body), re.S)
                if mh:
                    headline = re.sub(r"\s*\[[EDM]\d+\]", "", mh.group(1)).strip("。 ")[:28]
                    deck = re.sub(r"\s*\[[EDM]\d+\]", "", mh.group(2)).strip()[:180]
                else:
                    # 老报告没有加粗标题：按标点拆第一分句当标题（不硬切字符，
                    # 硬切会把「金融条件被动收紧」切成「被 / 动收紧」）
                    headline, deck = joined, ""
                    for sep in ("；", ";", "，", ","):
                        parts = re.split(sep, joined, maxsplit=1)
                        if len(parts) == 2 and 4 <= len(parts[0]) <= 30:
                            headline, deck = parts[0].strip("，。 "), parts[1].strip()
                            break
                    else:
                        headline, deck = joined[:28], joined[28:]
                thesis = headline
                thesis_deck = deck
        m = re.search(r"监测区间[：:]\s*([^·\n]+)", raw)
        if m:
            rng = m.group(1).strip().replace(" 至 ", " → ")
        # 三个关键数：取记分卡的概率分布 + 在役条数 + 市场最大变动
        try:
            import macro_journal
            ent = macro_journal.load_journal()
            mine = [e for e in ent if e.get("report") == day]
            if mine:
                probs = [float(e["prob"]) for e in mine if isinstance(e.get("prob"), (int, float))]
                if probs:
                    kpis.append(("本期判断", "%d 条" % len(mine),
                                 "概率 %g–%g%%" % (min(probs), max(probs))))
        except Exception as exc:  # noqa: BLE001
            log.debug("render.weekly_kpi_journal_failed", error=str(exc)[:120])
        try:
            import macro_market
            mk = macro_market.build_market_evidence()
            chg = [(r.get("label") or "", r.get("chg_1w") or "") for r in mk
                   if r.get("chg_1w")]
            if chg:
                kpis.append(("市场", "%d 条序列" % len(mk), "含利率/汇率/风险/商品"))
        except Exception as exc:  # noqa: BLE001
            log.debug("render.weekly_kpi_market_failed", error=str(exc)[:120])
        if qfiles:
            kpis.append(("季度研究", _quarter_label(qfiles[0][0]), "季度 · 逐经济体"))
        out.append({"day": day, "label": day,
                    "thesis": thesis, "deck": thesis_deck, "range": rng, "kpis": kpis,
                    "qday": qfiles[0][0] if qfiles else ""})
    return out


def _e(v):
    return html.escape(str(v if v is not None else ""))


def _figure_library():
    """图表库：key → SVG figure HTML。宏观页与季报的 [[FIG:key]] 共用同一份数据与文案。

    返回 {} 表示没有数据（调用方不渲染图）。
    """
    try:
        import charts
    except Exception as exc:  # noqa: BLE001
        log.warn("render.charts_unavailable", error=str(exc)[:160])
        return {}
    snap = {}
    try:
        with open(os.path.join(OUT, "macro", "indicators.json"), encoding="utf-8") as f:
            snap = json.load(f)
    except (OSError, ValueError) as exc:
        log.warn("render.macro_snapshot_unreadable", error=str(exc)[:160])
    countries = (snap or {}).get("countries") or {}
    if not countries:
        return {}

    def obs(code, key):
        row = ((countries.get(code) or {}).get("indicators") or {}).get(key) or {}
        vals = [o for o in (row.get("observations") or [])
                if o.get("value") is not None and o.get("year")]
        if not vals:
            return None, None
        vals.sort(key=lambda o: int(o["year"]))
        return vals[-1]["value"], int(vals[-1]["year"])

    names = {"BN": "文莱", "KH": "柬埔寨", "ID": "印尼", "LA": "老挝", "MY": "马来西亚",
             "MM": "缅甸", "PH": "菲律宾", "SG": "新加坡", "TH": "泰国", "VN": "越南",
             "CN": "中国内地", "HK": "中国香港", "JP": "日本", "KR": "韩国"}
    lib = {}
    ecol = charts.colors_by_label(names)  # 经济体 → 颜色（跨图一致，定义在所有分支之外）

    # growth：增长分化
    rows, years = [], set()
    for code, label in names.items():
        v, y = obs(code, "gdp_growth")
        if v is None:
            continue
        rows.append((label, float(v), str(y)))
        years.add(y)
    if len(rows) >= 5:
        rows.sort(key=lambda r: r[1], reverse=True)
        yr = ("%d" % max(years)) if len(years) == 1 else "各年不同"
        lib["growth"] = charts.figure(
            "1", "10+3 区域实际 GDP 增速：分层而非同步",
            "（百分比，%s 年观测）" % yr,
            charts.hbar(rows, unit="%", highlight="越南", colors=ecol),
            "World Bank 年度指标",
            "按增速降序排列。各经济体观测年见行末标注；缅甸为唯一负增长。"
            "中国香港为单列经济体（非 10+3 成员），仅作分项，不计入成员合计。",
            legend_items=charts.economy_legend(names))

    # inflation：通胀双峰
    inf = []
    for code, label in names.items():
        v, _y = obs(code, "inflation")
        if v is not None:
            inf.append((label, float(v)))
    if len(inf) >= 5:
        inf.sort(key=lambda r: r[1], reverse=True)
        hi_v = round(inf[0][1], 1)
        lo_v = round(inf[-1][1], 1)
        lib["inflation"] = charts.figure(
            "2", "通胀已分裂为双峰：一端 %s%%，一端 %s%%" % (hi_v, lo_v),
            "（CPI 同比，百分比，最新观测年）",
            charts.lollipop(inf, unit="%", colors=ecol),
            "World Bank 年度指标",
            "零轴以左为通缩区间。两端差距超过 8 个百分点，"
            "意味着区域不存在统一的货币政策立场。中国香港为单列经济体，非 10+3 成员。",
            legend_items=charts.economy_legend(names))

    # buffer：外部缓冲散点
    pts = []
    for code, label in names.items():
        rv, _ = obs(code, "reserves_months")
        cv, _ = obs(code, "current_account")
        if rv is None or cv is None:
            continue
        pts.append((label, float(rv), float(cv), ""))
    if len(pts) >= 5:
        lib["buffer"] = charts.figure(
            "3", "外部缓冲：储备薄且经常账户为负的经济体集中在左下",
            "（横轴：外汇储备覆盖进口月数；纵轴：经常账户余额 % GDP）",
            charts.scatter(pts, "储备覆盖进口", "经常账户余额", x_unit="月", y_unit="% GDP",
                           colors=ecol),
            "World Bank 年度指标",
            "左下象限（淡色底）为双弱：储备低于中位数且经常账户逆差。"
            "颜色＝经济体（跨图一致）；左下象限（淡色底）为双弱：储备低于中位数且逆差。"
            "中国香港为单列经济体，非 10+3 成员。",
            legend_items=charts.economy_legend(names))

    # judgment：判断生命线（取第一条有当前读数的在役判断）
    try:
        import macro_journal
        import store
        ent = macro_journal.load_journal()
        latest = store.latest_market()
        for e in sorted(ent, key=lambda x: (x.get("report") or "", x.get("id") or "")):
            if e.get("status") != "open" or not e.get("series"):
                continue
            lv = (latest or {}).get(e.get("series") or "")
            if not lv or not isinstance(lv.get("value"), (int, float)):
                continue
            lib["judgment"] = charts.figure(
                "4", "一条判断的完整生命：给定概率、当前读数与证伪阈值",
                "（%s · %s）" % (e.get("series"), _mj_cond_text(e)),
                charts.judgment_life({
                    "claim": e.get("claim") or "", "prob": e.get("prob") or 0,
                    "series": e.get("series"), "op": e.get("op"),
                    "lo": e.get("lo"), "hi": e.get("hi"),
                    "cur": lv.get("value"), "due": e.get("due") or "",
                    "thr_text": _mj_fmt(e.get("series"), e.get("lo")),
                    "cur_text": _mj_fmt(e.get("series"), lv.get("value")),
                }),
                "行情接口 · 判断台账",
                "虚线为证伪阈值；实心点为当前读数；底部横条为给定概率。"
                "到期按行情自动结算并计 Brier。")
            break
    except Exception as exc:  # noqa: BLE001
        log.warn("render.figure_judgment_failed", error=str(exc)[:160])
    return lib


# 只吃行内空白，不吃换行：\s* 会把标记前后的空行一起删掉，占位符于是与相邻段落
# 合并，被 md2html 的「连续多行 → <ul class="items">」规则吞成 <li>，
# 渲染出来就是一个带列表符号的图（实测 Figure 3 前多了一个「–」）。
FIG_MARK_RE = re.compile(r"(?m)^[ \t]*\[\[FIG:([a-z_]+)\]+\][ \t]*$")


def _expand_figures(md_text, lib=None, keep=None):
    """把正文里的 [[FIG:key]] 标记换成图表占位符。

    为什么用占位符而不是直接插 SVG：md2html 会 html.escape 整段文本（这是它的安全
    设计），直接插进去的 <svg> 会被转义成文本。所以先换成 ``\x01FIG0\x01`` 这类
    占位符，等 md2html 跑完再还原成真正的 HTML。
    传入 keep 列表时把 HTML 追加进去；不传则就地还原返回完整字符串。
    """
    lib = _figure_library() if lib is None else lib
    if not lib:
        return FIG_MARK_RE.sub("", md_text or "")
    blocks = keep if keep is not None else []  # 必须就地写入，副本传不回去

    def rep(m):
        html_svg = lib.get(m.group(1), "")
        if not html_svg:
            return ""
        blocks.append(html_svg)
        return "\x01FIG%d\x01" % (len(blocks) - 1)

    out = FIG_MARK_RE.sub(rep, md_text or "")
    if keep is not None:
        return out
    for i, block in enumerate(blocks):
        out = out.replace("\x01FIG%d\x01" % i, block)
    return out


def _md_with_figures(md_text):
    """先展开图占位符 → md2html → 还原成真图。季报正文走这条路径。"""
    blocks = []
    staged = _expand_figures(md_text, keep=blocks)
    html_out = md2html(_normalize_scope(staged))
    for i, block in enumerate(blocks):
        # 独占一行的占位符会被 md2html 包进 <p>：连 <p> 一起去掉，直接出 <figure>
        html_out = html_out.replace("<p>\x01FIG%d\x01</p>" % i, block)
        html_out = html_out.replace("\x01FIG%d\x01" % i, block)
    return html_out


def _amro_figures():
    """宏观页图证：增长 / 通胀 / 外部缓冲三张。"""
    lib = _figure_library()
    return "".join(lib.get(k, "") for k in ("growth", "inflation", "buffer"))


def _amro_read_block():
    """深读入口：长文不铺在本页，给摘要卡与链接。"""
    cards = []
    rows = _macro_weekly_rows()
    if rows:
        latest = rows[0]
        cards.append(
            '<a class="am-card" href="%s">'
            '<span class="am-card-k">周报 · %s</span>'
            '<span class="am-card-t">10+3宏观研究周报</span>'
            '<span class="am-card-d">本期论点、事实与推断、传导机制、风险情景、'
            '下周监测清单与证据索引。</span>'
            '<span class="am-card-go">阅读全文 →</span></a>'
            % (href("/macro-weekly/%s.html" % latest.get("day")),
               _e(latest.get("range") or latest.get("day"))))
    qfiles = _quarterly_files()
    if qfiles:
        qday, qpath = qfiles[0]
        try:
            with open(qpath, encoding="utf-8") as _f:
                qtitle = _quarter_title(_f.read())
        except OSError as exc:  # noqa: BLE001 — 读不到就退回通用名，卡片照出
            log.warn("render.quarterly_card_unreadable", path=qpath, error=str(exc)[:120])
            qtitle = ""
        cards.append(
            '<a class="am-card" href="%s">'
            '<span class="am-card-k">季报 · %s</span>'
            '<span class="am-card-t">%s</span>'
            '<span class="am-card-d">10+3 区域宏观研究季报 · 周期定位、逐经济体分化、专题分析、'
            '季度判断与政策建议，附指标附录。</span>'
            '<span class="am-card-go">阅读全文 →</span></a>'
            % (href("/quarterly/%s.html" % qday), _e(_quarter_label(qday)),
               _e(qtitle or "10+3 区域宏观研究季报")))
    if not cards:
        return ""
    return ('<section class="am-read"><div class="am-sec-h"><span>深读</span>'
            '<span class="am-sec-r">全文与证据索引</span></div>'
            '<div class="am-cards">%s</div></section>' % "".join(cards))


def build_amro(decision_entries):
    """10+3 区域宏观研究页。

    2026-12-19 信息架构（去重重构）：
      首页 = 每日简报（今日要点 / 区域动态 / …）+ 核心利率/汇率；
      本页 = 本周核心判断 → 关键读数 → 传导机制 → 区域汇率与风险信号 → 年度指标 → 口径。
    区域汇率只在本页出现一次；核心利率/汇率只在简报出现（本页只给链接）。
    """
    mat = amro_material(_load_items(), decision_entries)
    n_src = _source_count()
    fx_panel = _macro_fx_panel()
    # 2026-12-22 信息架构重排：长文移出本页，只留「定调 → 判断 → 图证 → 深读」。
    # 原来周报全文 + 季报全文铺在同一页，18 个二级标题、12 万字符，读者找不到要点。
    # 周报 / 季报的详情页、归档页由这两个面板写盘。它们的返回 HTML 不再内嵌本页
    # （2026-12-22 重排后正文移出），但**必须调用**——否则 render 不再重写这两套页面，
    # 详情页永远停在旧版本（实测改名后周报页还是旧名字）。
    _macro_weekly_panel()
    _quarterly_panel()
    figures = _amro_figures()
    body = (
        _amro_lede_block()
        + _macro_journal_panel()
        + (('<section class="am-figs"><div class="am-sec-h">'
            '<span>图证</span><span class="am-sec-r">数据支撑本期判断</span></div>'
            + figures + '</section>') if figures else '')
        + _amro_read_block()
        + (('<section class="am-fx"><div class="am-sec-h"><span>区域汇率与风险信号</span>'
            '<span class="am-sec-r">6 个货币 · 1周 / 1月 / 3月变动</span></div>'
            + fx_panel + '</section>') if fx_panel else '')
        + '<section class="am-notes"><div class="am-sec-h"><span>口径</span></div>'
        + '<ul class="caliber">'
        + '<li><b>证据</b>报告逐段标注编号（E# 情报 / D# 年度面板 / M# 市场定价）；'
          '无出处不写数，材料不足写「材料不足」，引用校验不通过则拒绝发布。</li>'
        + '<li><b>数据</b>年度指标来自 World Bank，标注观测年份，各经济体最新年份不同、'
          '不可当同年横截面；市场数据来自公开行情接口，过期标注日期。</li>'
        + '<li><b>考核</b>每期周报的 J 编号判断都带概率与可机读的结算命题，'
          '到期由系统按行情自动结算并计 Brier；判断可验证、可复盘。</li>'
        + '<li><b>范围</b>10+3 指东盟十国加中国、日本、韩国，共十三个成员；'
          '本期证据包取自这些经济体的官方源、AMRO、东盟秘书处等 %d 个公开信源。</li>'
          '<li><b>为什么单列中国香港</b>中国香港不是 10+3 的成员——它是中国的一个特别行政区，'
          '不占成员名额。但港元实行联系汇率制度、拥有独立的货币与统计体系，且是区域金融中心，'
          '把这些数据并入中国内地会混淆两种不同的货币制度安排。所以本报告把中国香港'
          '<b>单独列示</b>：它出现在分项与图表的最后一行并标「单列」，'
          '不进入成员合计，其数据不与内地互相替代。</li>'
          % n_src
        + '</ul></section>'
    )
    write("macro.html", page("10+3 宏观研究", "研究报告 · 判断 · 数据 · 情报", body, "macro",
                             urlpath="/macro.html"))
    stale = os.path.join(SITE, "amro.html")
    if os.path.exists(stale):
        os.remove(stale)
    return mat

def exit_code(summary):
    """渲染结果的退出码：有站内死链 → 3，否则 0。

    单独成函数是为了可测：进程退出码没法在单元测试里断言，
    但「什么情况算失败」这条规则必须被测住。
    """
    return 3 if (summary or {}).get("dead_links") else 0


def check_links(site_dir=None):
    """站内一致性门禁：所有本地 href/src 都必须有对应文件。返回 [(页面, 链接)]。

    这是 render 与 bench 共用的**唯一实现**。之前 bench 里有一份、
    render.py 没有——于是「死链」只有自检能看见，而真正生成站点的那一步
    退出码永远是 0：run-*.sh 取的是后续 publish.sh 的退出码，
    systemd 与 health 都不知道这轮渲染其实是坏的。

    判定口径：
    - 绝对 URL（http:、mailto:、data: 等）不查；
    - 含 `+` 或 `{` 的跳过（浏览器端拼接的模板串，静态不可校验）；
    - `/geointel/x` 与 `/x` 都解析到站点根；相对路径按页面所在目录解析；
    - <script> 内容先剔掉，避免把 JS 里的字符串当成链接。
    """
    site_dir = site_dir or SITE
    if not os.path.isdir(site_dir):
        return []
    broken = []
    for dp, _dirs, files in os.walk(site_dir):
        for fn in files:
            if not fn.endswith(".html"):
                continue
            path = os.path.join(dp, fn)
            try:
                with open(path, encoding="utf-8") as f:
                    text = f.read()
            except OSError:
                continue
            text = re.sub(r"<script\b.*?</script>", "", text, flags=re.S)
            for url in re.findall(r'(?:href|src)="([^"#?]+)', text):
                if re.match(r"^[a-z]+:", url) or "+" in url or "{" in url:
                    continue
                if url.startswith("/geointel/"):
                    target = os.path.join(site_dir, url[len("/geointel/"):])
                elif url.startswith("/"):
                    target = os.path.join(site_dir, url[1:])
                else:
                    target = os.path.normpath(os.path.join(dp, url))
                if not os.path.exists(target):
                    broken.append((os.path.relpath(path, site_dir), url))
    return broken


_BUILD_LOCK = None


def _build_lock_path():
    # 放在仓库内（docs/ 的父目录），dev/云机同盘、无需额外配置。
    # .gitignore 追加 render.lock 以免被提交。
    return os.path.join(HERE, "render.lock")


@contextmanager
def _build_lock():
    """跨进程串行化建站。

    背景（2026-12-25）：Persistent=true 的 geointel 多任务在冻结恢复后同时补跑
    （decide / macro-daily / market / watch），各自都会 render.build() 重建同一份
    docs/。它们会互相踩 search.json.tmp / 删除正在写的页面，产生
    FileNotFoundError 或半截站点。用 flock 让同一时刻只有一个 build。
    可重入：同进程内嵌套调用（测试等）直接放行。
    """
    global _BUILD_LOCK
    if _BUILD_LOCK is not None:
        yield
        return
    fd = os.open(_build_lock_path(), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        # 最多等 5 分钟（正常 build 只需几秒；超时说明有异常，不要无限阻塞 timer）
        deadline = time.monotonic() + 300
        while True:
            try:
                if _fcntl is not None:
                    _fcntl.flock(fd, _fcntl.LOCK_EX | _fcntl.LOCK_NB)
                else:  # Windows
                    import msvcrt
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                break
            except (BlockingIOError, OSError):
                if time.monotonic() >= deadline:
                    raise TimeoutError("render.build: 等建站锁超过 300s")
                time.sleep(0.2)
        _BUILD_LOCK = fd
        try:
            yield
        finally:
            _BUILD_LOCK = None
            try:
                if _fcntl is not None:
                    _fcntl.flock(fd, _fcntl.LOCK_UN)
                else:  # Windows
                    import msvcrt
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError as exc:
                log.debug("render.build_unlock_failed", error=str(exc)[:200])
    finally:
        os.close(fd)


def build():
    with _build_lock():
        return _build_locked()


def _build_locked():
    os.makedirs(SITE, exist_ok=True)
    import kb as _kb
    import kb_refs as _kbr
    _kb_table = _kb.link_table(_kb.all_entries(), href)
    # 参考术语补位：自动词条优先，外部术语补上
    for _w, _u in _kbr.link_table(_kbr.all_refs(), href).items():
        _kb_table.setdefault(_w, _u)

    def _kbl(h):  # 正文里提到的词条自动链接到知识库
        return _kb.linkify(h, _kb_table)
    digests = read_dir("digest")
    decisions = read_dir("decisions")
    alerts = read_dir("alerts")

    digest_entries = []
    for path in digests:
        day = os.path.splitext(os.path.basename(path))[0]
        _meta, body = frontmatter(path)
        _digest_html = _localize_citations(
            _kbl(md2html(strip_ops(strip_lede(strip_regional_panel(body))))))
        write(os.path.join("digest", day + ".html"),
              page(cn_date(day), "每日简报",
                   _digest_html + _macro_fx_pointer(), "digest"))
        digest_entries.append((day, _meta))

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
    scores = load_scores()
    try:
        _lv_rows = _lv.load_all() if _lv else []
    except Exception:  # noqa: BLE001
        _lv_rows = []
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
        if _lv:
            try:
                _lv_top = _lv.thesis_html(extra.get("thesis"))
                _mine = [r for r in _lv_rows if r["memo"] == name]
                if _mine:
                    _lv_top += "<h2>子预测（自动结算）</h2>" + _lv.forecast_table(_mine, href("/decisions/"))
            except Exception:  # noqa: BLE001
                _lv_top = ""
        _body_html = (_lv_top + _kbl(md2html(strip_data_blocks(strip_ops(strip_lede(body))))) +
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

    # 告警：同一触发条件只保留最近一次，条目改为可点标题，并跨链到对应备忘录
    qmap = all_questions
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

    # 战绩页：累计 Brier + 已复盘/待复盘 + 每条备忘录预测 vs 结果
    score_rows = load_score_rows()
    unscored_n = _unscored_memos(os.path.join(OUT, "decisions"), score_rows)
    track_body = build_track_record(score_rows, all_questions, unscored=unscored_n)
    if _lv:
        try:
            _s = _lv.summary(_lv_rows)
            track_body = (
                _lv.home_strip(_lv_rows, "#forecasts")
                + '<h2 id="forecasts">子预测台账</h2>'
                '<p class="lede">每份备忘录附 3–5 条绑定市场序列的二元命题（7 / 30 / 90 天）。'
                '到期由系统按行情自动结算并计 Brier，不经人手；这是最快、最硬的对账。</p>'
                + _lv.forecast_table(_lv_rows, href("/decisions/"),
                                     empty="首批子预测随下一份备忘录生成，7 天后开始结算。")
                + "<h2>子预测校准</h2>" + _lv.calibration_table(_lv_rows)
                + '<h2>情景对账</h2>' + track_body)
        except Exception as exc:  # noqa: BLE001
            log.warn("render.track_body_failed", error=str(exc)[:200])
    write("track-record.html",
          page("预测战绩", "复盘 · Brier · 预测 vs 结果", track_body,
               "track-record", big=False, urlpath="/track-record.html"))

    # 概率校准页：正文由 review.py 现算，保证永远和 scores.jsonl 同步，
    # 并共用本页当前的 8 项导航；review 不可用或出错时不阻断建站。
    try:
        import review
        cal_body = review.build_page_content()
    except Exception:
        cal_body = None
    if cal_body:
        write("calibration.html",
              page("概率校准", "复盘 · Brier 分 · 命中率", cal_body,
                   "calibration", big=False))

    # 方法论页：静态正文，每次建站重写（内容见 build_methodology）
    write("methodology.html",
          page("方法论", "判断留痕 · 到期对账 · 可核查", build_methodology(), "methodology", big=False,
               urlpath="/methodology.html"))

    # 10+3 宏观研究板块：机构产出 + 区域宏观信号 + 相关判断
    amro = build_amro(decision_entries)

    # G5 全球主线视图：判断 · 结算 · 材料按 pillar 聚合；失败不阻断建站
    pillar_card = ""
    try:
        import pillars_view
        try:
            _p_items = _load_items()
        except Exception:
            _p_items = []
        _pg = pillars_view.group(decision_entries, score_rows, _p_items,
                                 pillars_view.question_pillars())
        write("pillars.html", page("全球宏观主线", "判断 · 结算 · 材料",
                                   pillars_view.body(_pg), "pillars", big=False,
                                   urlpath="/pillars.html"))
        pillar_card = (
            '<div class="track-card"><a href="%s">'
            '<p class="kicker" style="margin:0 0 6px">全球宏观主线</p>'
            "<p>%s</p></a></div>" % (href("/pillars.html"), pillars_view.summary_line(_pg)))
    except Exception:
        pillar_card = ""

    # 全站检索索引（纯静态：search.json + 浏览器端过滤）
    search_entries = []
    for path in digests:
        day = os.path.splitext(os.path.basename(path))[0]
        _m, body = frontmatter(path)
        search_entries.append({"title": cn_date(day) + " 简报", "kicker": "简报",
                               "url": href("/digest/" + day + ".html"), "date": day, "text": body})
    for path in decisions:
        name = os.path.splitext(os.path.basename(path))[0]
        meta, body = frontmatter(path)
        search_entries.append({"title": meta.get("question") or name, "kicker": "决策备忘录",
                               "url": href("/decisions/" + name + ".html"),
                               "date": name[:10] if re.match(r"^\d{4}-\d\d-\d\d", name) else "",
                               "text": body})
    for path in alerts:
        day = os.path.splitext(os.path.basename(path))[0]
        with open(path, encoding="utf-8") as _f:
            search_entries.append({"title": cn_date(day) + " 告警", "kicker": "触发告警",
                                   "url": href("/alerts.html"), "date": day, "text": _f.read()})
    # AMRO 板块的条目也进全站检索，否则站内搜「东盟」搜不到机构材料
    for it in amro["published"] + amro["regional"]:
        search_entries.append({"title": it.get("title") or "", "kicker": "10+3 宏观研究",
                               "url": it.get("link") or href("/macro.html"),
                               "date": (it.get("published") or "")[:10],
                               "text": it.get("summary") or ""})
    import kb
    kb_search, kb_names, kb_links = kb.build_site(write, page, href)
    search_entries += kb_search
    import search_index
    _nav = "".join('<a href="%s">%s</a>' % (href(path), label)
                   for label, path, _key in NAV_ITEMS)
    _nav += '<a class="lang-switch" href="%s">EN</a>' % href("/en/")
    search_index.write_search(SITE, search_entries, site_style.CSS, href("/index.html"), WORDMARK, _nav)

    # 首页：最新简报 + 档案
    if digests:
        day = digest_entries[0][0]
        _meta, body = frontmatter(digests[0])
        body_html = _localize_citations(
            _kbl(md2html(strip_ops(strip_lede(strip_regional_panel(body))))))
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
        if _lv:
            try:
                track_card = _lv.home_strip(_lv_rows, href("/track-record.html")) + track_card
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

    keep = {
        "digest": {os.path.splitext(os.path.basename(p))[0] + ".html" for p in digests},
        "decisions": {os.path.splitext(os.path.basename(p))[0] + ".html" for p in decisions},
        "kb": kb_names,
    }
    for sub, names in keep.items():
        # 空的 kb 集合几乎总是「这个数据库没有知识库」，而不是「所有页面都该删」：
        # 对全新/部分数据库跑 render 时，kb_names 为空曾把 245 个已提交的词条页清空。
        # 其余子目录的 keep 集合来自磁盘上的源文件，空集即确实没有可保留项。
        if sub == "kb" and not names:
            continue
        d = os.path.join(SITE, sub)
        if not os.path.isdir(d):
            continue
        for f in os.listdir(d):
            if f.endswith(".html") and f not in names:
                os.remove(os.path.join(d, f))

    # 英文站：四页（Home / 10+3 Macro / Track record / Methodology），同一份数据。
    # 失败不阻断中文站；en_site 只读 out/ 与账本，不调 LLM。
    try:
        import en_site as _en
        _en.build(OUT, SITE)
    except Exception as exc:  # noqa: BLE001 — 英文页失败不阻断建站
        log.warn("render.en_site_failed", error=str(exc)[:200])

    # 订阅与发现：Atom feed / sitemap / robots（原来三者在线上都是 404）
    try:
        import feeds as _feeds
        from site_shell import SITE_ORIGIN as _origin
        entries = []
        for _d, _meta in digest_entries:
            entries.append({
                "title": "每日简报 · " + cn_date(_d),
                "link": _origin + href("/digest/" + _d + ".html"),
                "updated": _meta.get("generated_at") or (_d + "T00:00:00Z"),
            })
        for _p in decisions:
            _name = os.path.basename(_p)[:-3]
            _meta = frontmatter(_p)[0]
            entries.append({
                "title": _meta.get("question") or _name,
                "link": _origin + href("/decisions/" + _name + ".html"),
                "updated": _meta.get("generated_at") or (_name[:10] + "T00:00:00Z"),
            })
        entries.sort(key=lambda e: e.get("updated") or "", reverse=True)
        write("feed.xml", _feeds.atom(
            entries[:60],
            feed_url=_origin + href("/feed.xml"),
            site_url=_origin + href("/index.html"),
            title="geointel · 每日简报与决策备忘录",
            subtitle="判断留痕，到期对账。",
            updated=entries[0]["updated"] if entries else None))
        _pages = []
        for _dp, _dirs, _fs in os.walk(SITE):
            for _f in _fs:
                if not _f.endswith(".html"):
                    continue
                _full = os.path.join(_dp, _f)
                _rel = os.path.relpath(_full, SITE).replace(os.sep, "/")
                _mod = datetime.fromtimestamp(os.path.getmtime(_full), timezone.utc).strftime("%Y-%m-%d")
                _pages.append((_origin + href("/" + _rel), _mod))
        _pages.sort()
        write("sitemap.xml", _feeds.sitemap(_pages))
        write("robots.txt", _feeds.robots(_origin + href("/sitemap.xml")))
    except Exception as exc:  # noqa: BLE001 — 订阅入口失败不阻断建站
        log.warn("render.feeds_failed", error=str(exc)[:200])

    broken = check_links()
    return {"digests": len(digests), "decisions": len(decisions), "alerts": len(alerts),
            "track_records": len(score_rows), "dead_links": len(broken),
            "dead_samples": broken[:5]}


if __name__ == "__main__":
    # 退出码是契约：死链意味着有页面把读者送到 404，这不该是一个「成功」的渲染。
    # 用 3 而不是 1，便于和「渲染本身崩了」区分。
    summary = build()
    print(summary)
    if summary.get("dead_links"):
        print("render: %d 处站内死链，例如 %s"
              % (summary["dead_links"], summary["dead_samples"]), file=sys.stderr)
    sys.exit(exit_code(summary))
