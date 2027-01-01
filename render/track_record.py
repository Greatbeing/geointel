"""render.track_record -- 预测战绩页：Brier 累计、到期待复盘、预测 vs 结果。

含 track-record.html 与 calibration.html 两个页面的构建函数。
"""
import html
import json
import os
import re
from datetime import datetime, timezone

import review
import review_draft
import review_schedule
import score
import log
from site_paths import href
from site_shell import page

from .common import _fmt_brier, cn_date, load_json, load_score_rows, pkg, write


def _memo_scenarios(stem, row=None):
    """情景（名字 + 概率）。

    台账行里本来就带 scenarios（scores.jsonl 在入账时写了一份），
    所以先看行、读不到再回落到备忘录 JSON——少一次文件读，也不怕 JSON 被搬走。
    """
    scen = (row or {}).get("scenarios")
    if scen:
        return [(str(s.get("name")), s.get("prob")) for s in scen
                if isinstance(s, dict) and s.get("name")]
    path = os.path.join(pkg().OUT, "decisions", stem + ".json")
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
        today = datetime.now(timezone.utc).date()
        due = review_schedule.due_reviews(rows, today)
        drafts = review_draft.load_drafts()
        nxt = review_schedule.next_review(rows, today)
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
    累计 Brier 只对正式已复盘（non-early outcome）的 memo 计算；提前登记
    （early）的演练结果保留在「预测 vs 结果」里并标「已复盘（演练）」，不计入统计。
    预测 vs 结果逐条列出：主情景（最高概率）→ 实际走向 → 命中与否。
    """
    reviewed = score.formal_outcomes(rows)
    early = score.early_outcomes(rows)
    pending = [r for r in rows if not r.get("outcome")]
    briers = [r["outcome"]["brier"] for r in reviewed
              if isinstance(r["outcome"].get("brier"), (int, float))]
    n_hit = sum(1 for r in reviewed if r["outcome"].get("top_hit"))
    n_cover_fail = sum(1 for r in reviewed if r["outcome"].get("coverage_failure"))

    stats = []
    stats.append("已复盘 <strong>%d</strong> 份" % len(reviewed))
    stats.append("待复盘 <strong>%d</strong> 份" % len(pending))
    if early:
        stats.append("演练 <strong>%d</strong> 份（未到复核日提前登记，不计入上数）" % len(early))
    if briers:
        avg_brier = sum(briers) / len(briers)
        stats.append("累计 Brier <strong>%s</strong>（越低越好）" % _fmt_brier(avg_brier))
        # P4：Brier Skill Score（相对无信息基准）
        score_mod = pkg()._score
        if score_mod is not None:
            # 情景数：用所有 reviewed 中各行情景数的众数（或平均值），不精确时退化
            sc_counts = [len(r.get("scenarios") or []) for r in reviewed if r.get("scenarios")]
            avg_n = round(sum(sc_counts) / len(sc_counts)) if sc_counts else None
            bss = score_mod.brier_skill_score(avg_brier, avg_n) if avg_n else None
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
    score_mod = pkg()._score
    if score_mod is not None:
        verdict = score_mod.calibration_verdict(len(reviewed))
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
                memo_extra = load_json(os.path.join(pkg().OUT, "decisions", name + ".json"))
                scen = memo_extra.get("scenarios") or []
                if not isinstance(scen, list):
                    scen = []
            top = max(scen, key=lambda s: s.get("prob") or 0) if scen else None
            link = href("/decisions/" + name + ".html")
            if o is None:
                state = "待复盘（%s）" % (r.get("review_date") or "复核日待定")
                detail = top and ("预测主情景：%s %s%%" % (top.get("name"), top.get("prob"))) or ""
            else:
                state = "已复盘（演练）" if score.is_early_outcome(o) else "已复盘"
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
        "未到复核日提前登记的结果标为「演练」，保留展示但不计入累计统计。"
        "登记由人完成——系统不猜「发生了什么」。</p>")
    return "".join(parts)


def _unscored_memos(out_dir, score_rows):
    """有备忘录页面但还没入 scores.jsonl 台账的份数（战绩页计数要对得上文件数）。"""
    try:
        names = {os.path.splitext(n)[0] for n in os.listdir(out_dir) if n.endswith(".md")}
    except OSError:
        return 0
    scored = {r.get("memo") for r in score_rows or []}
    return len(names - scored)


def build_track_record_page(all_questions, lv_rows=None):
    """写 track-record.html（战绩页）；返回 score_rows 供首页/主线复用。"""
    score_rows = load_score_rows()
    unscored_n = _unscored_memos(os.path.join(pkg().OUT, "decisions"), score_rows)
    track_body = build_track_record(score_rows, all_questions, unscored=unscored_n)
    lv = pkg()._lv
    if lv:
        rows = lv_rows or []
        try:
            _s = lv.summary(rows)
            track_body = (
                lv.home_strip(rows, "#forecasts")
                + '<h2 id="forecasts">子预测台账</h2>'
                '<p class="lede">每份备忘录附 3–5 条绑定市场序列的二元命题（7 / 30 / 90 天）。'
                '到期由系统按行情自动结算并计 Brier，不经人手；这是最快、最硬的对账。</p>'
                + lv.forecast_table(rows, href("/decisions/"),
                                    empty="首批子预测随下一份备忘录生成，7 天后开始结算。")
                + "<h2>子预测校准</h2>" + lv.calibration_table(rows)
                + '<h2>情景对账</h2>' + track_body)
        except Exception as exc:  # noqa: BLE001
            log.warn("render.track_body_failed", error=str(exc)[:200])
    write("track-record.html",
          page("预测战绩", "复盘 · Brier · 预测 vs 结果", track_body,
               "track-record", big=False, urlpath="/track-record.html"))
    return score_rows


_SIGNAL_VERDICT_CN = {"hit": "兑现", "miss": "未兑现", "unresolved": "无法判定"}
_SIGNAL_REASON_CN = {"no_data": "无数据", "no_series": "无序列",
                     "unknown_series": "未知序列", "invalid_rule": "规则不合法"}


def _signal_rule_text(rule):
    """watch_rule 的页面文字：series op value（date）。"""
    if not isinstance(rule, dict) or not rule:
        return "—"
    value = rule.get("value")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        val = "%g" % value
    else:
        val = str(value if value is not None else "?")
    return "%s %s %s（%s）" % (rule.get("series") or "?", rule.get("op") or "?",
                              val, rule.get("date") or "?")


def build_signal_scorecard(ledger):
    """信号记分卡板块 HTML（校准页底部）：watch_rule 到期自动判定的命中数字。"""
    import signals as _signals
    card = _signals.scorecard(ledger)
    parts = ['<h2 id="signal-scorecard">信号记分卡</h2>',
             '<p class="lede">简报「值得跟踪的信号」里带可机判观察条件（watch_rule）的条目，'
             '到期后按市场序列自动判定兑现与否，不经过人手，也不猜。</p>',
             '<p><a href="%s">查看信号台账（跨期续报与关闭）→</a></p>' % href("/signals.html")]
    rate = "—" if card["hit_rate"] is None else "%s%%" % card["hit_rate"]
    line = ("已判定 <strong>%d</strong> 条 · hit <strong>%d</strong> · miss <strong>%d</strong>"
            " · 无法判定 <strong>%d</strong> · 命中率 <strong>%s</strong>"
            % (card["judged"], card["hit"], card["miss"], card["unresolved"], rate))
    extra = []
    if card["pending"]:
        extra.append("%d 条待到期" % card["pending"])
    if card["no_rule"]:
        extra.append("%d 条无规则不计分" % card["no_rule"])
    if extra:
        line += "（另有 " + "、".join(extra) + "）"
    parts.append("<p>" + line + "</p>")
    if not card["recent"]:
        parts.append("<p>还没有到期的可判定信号；带 watch_rule 的信号到期后会自动出现在这里。</p>")
        return "".join(parts)
    rows = []
    for r in card["recent"]:
        verdict = _SIGNAL_VERDICT_CN.get(str(r.get("verdict")), str(r.get("verdict")))
        detail = verdict
        if r.get("observed") is not None:
            detail += "（观测 %s @ %s）" % (r["observed"], r.get("observed_date") or "—")
        elif r.get("reason"):
            detail += "（%s）" % _SIGNAL_REASON_CN.get(str(r["reason"]), str(r["reason"]))
        rows.append(
            "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
            % (html.escape(str(r.get("date") or "—")),
               html.escape(str(r.get("title") or r.get("id") or "—")),
               html.escape(_signal_rule_text(r.get("rule"))),
               html.escape(detail)))
    parts.append(
        "<table><thead><tr><th>日期</th><th>信号</th><th>规则</th><th>判定</th></tr></thead>"
        "<tbody>" + "".join(rows) + "</tbody></table>")
    return "".join(parts)


def build_calibration_page():
    """概率校准页：正文由 review.py 现算，保证永远和 scores.jsonl 同步，
    并共用本页当前的 8 项导航；review 出错时不阻断建站。
    页尾追加「信号记分卡」小板块（台账 watch_rule 到期自动判定），
    记分卡读不到/渲染失败只记 warn，不影响既有校准正文。"""
    try:
        cal_body = review.build_page_content()
    except Exception:
        cal_body = None
    if cal_body:
        try:
            import signals as _signals
            ledger_path = os.path.join(pkg().OUT, "signals", "ledger.json")
            card_html = build_signal_scorecard(_signals.load_ledger(ledger_path))
        except Exception as exc:  # noqa: BLE001 — 记分卡失败不阻断建站
            log.warn("render.signal_scorecard_failed", error=str(exc)[:200])
            card_html = ""
        write("calibration.html",
              page("概率校准", "复盘 · Brier 分 · 命中率", cal_body + card_html,
                   "calibration", big=False))


_SIGNAL_STATUS_CN = {"open": "跟踪中", "promoted": "已晋升成题",
                     "closed": "已关闭", "dormant": "休眠"}


def _signal_card(row):
    """台账单条信号卡片：标题 + 主线/日期/天数 + 现象/为什么/观察 + 证据链接。"""
    import taxonomy as _tax
    pillar = str(row.get("pillar") or "")
    pillar_zh = _tax.PILLARS.get(pillar, pillar)
    meta = "主线 %s · 首次 %s → 最近 %s · 出现 %s 天" % (
        pillar_zh, row.get("first_seen") or "—", row.get("last_seen") or "—",
        row.get("days_seen") or 0)
    if row.get("closed_reason"):
        meta += " · 关闭原因：%s" % row.get("closed_reason")
    if row.get("question_slug"):
        meta += " · 已晋升为题目 %s" % row.get("question_slug")
    labels = ("现象", "为什么值得跟踪", "下一步看")
    body = "".join(
        "<p><strong>%s：</strong>%s</p>" % (lab, html.escape(str(v)))
        for lab, v in zip(labels, (row.get("phenomenon"), row.get("why"), row.get("watch")))
        if v)
    ev = []
    for e in row.get("evidence") or []:
        if not isinstance(e, dict):
            continue
        link = str(e.get("link") or "").strip()
        if not link:
            continue
        ev.append('<li><a href="%s">%s</a> <span class="src">%s · %s</span></li>' % (
            html.escape(link), html.escape(str(e.get("title") or link)),
            html.escape(str(e.get("source") or "")),
            html.escape(str(e.get("published") or "")[:10])))
    ev_html = ('<ul class="items">' + "".join(ev[:8]) + "</ul>") if ev else ""
    return ('<h3>%s</h3><p class="note">%s</p>%s%s'
            % (html.escape(str(row.get("title") or row.get("id") or "—")),
               html.escape(meta), body, ev_html))


def build_signals_page():
    """信号台账页 signals.html：续报 / 关闭 / 晋升只进台账与页面，不改简报正文。"""
    try:
        import signals as _signals
        ledger_path = os.path.join(pkg().OUT, "signals", "ledger.json")
        ledger = _signals.load_ledger(ledger_path)
    except Exception as exc:  # noqa: BLE001 — 台账页失败不阻断建站
        log.warn("render.signals_page_failed", error=str(exc)[:200])
        ledger = {"signals": []}
    rows = [r for r in (ledger.get("signals") or []) if isinstance(r, dict)]
    counts = {k: 0 for k in _SIGNAL_STATUS_CN}
    for r in rows:
        st = str(r.get("status") or "")
        if st in counts:
            counts[st] += 1

    def _order(r):
        try:
            days = int(r.get("days_seen") or 0)
        except (TypeError, ValueError):
            days = 0
        return (str(r.get("last_seen") or ""), days, str(r.get("id") or ""))

    open_rows = sorted([r for r in rows if r.get("status") == "open"],
                       key=_order, reverse=True)
    done_rows = sorted([r for r in rows if r.get("status") != "open"],
                       key=_order, reverse=True)
    parts = ['<p class="lede">每日简报「值得跟踪的信号」结构化入库后的跨期台账：'
             '同一主题被再次提起会续报并累计天数，结束会关闭并写明原因，'
             '够格的会晋升成决策题。简报正文不因续报改动。</p>',
             '<p>共 <strong>%d</strong> 条 · 跟踪中 <strong>%d</strong> · '
             '已晋升成题 <strong>%d</strong> · 已关闭 <strong>%d</strong> · '
             '休眠 <strong>%d</strong></p>'
             % (len(rows), counts["open"], counts["promoted"], counts["closed"],
                counts["dormant"])]
    parts.append('<h2 id="signals-open">跟踪中</h2>')
    if open_rows:
        parts.extend(_signal_card(r) for r in open_rows)
    else:
        parts.append('<p>暂无跟踪中的信号；下一次简报抽取后出现在这里。</p>')
    if done_rows:
        parts.append('<h2 id="signals-history">已关闭 / 已晋升 / 休眠</h2>')
        parts.extend(_signal_card(r) for r in done_rows[:60])
    write("signals.html", page("信号台账", "每日简报信号的跨期跟踪",
                               "".join(parts), "track-record", big=False))
