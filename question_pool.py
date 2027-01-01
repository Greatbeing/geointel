#!/usr/bin/env python3
"""question_pool -- 题池补题：池空时把信号台账里够格的信号按主线配额晋升成题，
没有合格信号时退回旧的「近两周材料标题」路径。

单独成模块是为了断开 decide ↔ questions 的环：decide.run_rotate 在池空时要补题，
而 questions.main 又要调 decide.run_questions。两边都只向下依赖本模块。

晋升规则（P1-C，作者 2027-01-01 拍板：自动进池 + 三重闸门 + 每次 ≤2–3 题）：
- 输入：out/signals/ledger.json 里 status=open、满足闸门①
  （days_seen≥2 或带 link 的证据≥2 条）、且未被任何已有题占用的信号；不再读 raw 标题。
- 配额（闸门②）：先补活跃题最少的主线；单主线活跃题达到 PILLAR_CAP(3) 后不再
  从该主线晋升；已有种子题保证每条主线 ≥1 题。
- 闸门③：一信号只晋升一题；每题必须带 FORECASTABLE 白名单里的 watch_rule
  （序列+阈值+时间窗），由 _validate_batch 校验。
- 每次 replenish 最多晋升 PROMOTE_MAX_PER_ROUND=3 题。
- 晋升后回写台账：status=promoted + question_slug。
- 新题带 source / signal_id / created_at / lineage（first_seen、evidence 等）。
"""
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import jsonio  # noqa: E402
import log  # noqa: E402
import market_collect  # noqa: E402
import signals  # noqa: E402
import taxonomy  # noqa: E402


REPLENISH_SYSTEM = (
    "你是 geointel 的选题编辑，负责为「决策备忘录」出新的 90 天决策题。"
    "题目要能落到可证伪的市场判据上（利率、汇率、利差、油价、政策动作等），"
    "只问一个明确的决策问题，且必须与已有题目不重复。"
)

# 台账晋升门槛（闸门①）：同一信号至少跨 2 天被提起，或已积累 2 条带 link 的证据
PROMOTE_MIN_DAYS = 2
PROMOTE_MIN_EVIDENCE = 2
# 单条主线活跃题上限（闸门②）：达到后不再从该主线晋升（种子题本身超限也不删）
PILLAR_CAP = 3
# 每次 replenish 最多晋升几题（作者拍板：每次 ≤2–3 题）
PROMOTE_MAX_PER_ROUND = 3
# 与 P1-B 收紧后的 signals._RULE_OPS 一致：watch_rule.op 只允许 >= / <=（> < == 一律拒绝）
_PROMOTE_OPS = (">=", "<=")

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,40}$")


def _question_key(text):
    """归一化比较用：去空白与标点。"""
    return re.sub(r"[\s，。、；：？！,.;:?!\-—–()（）]", "", text or "").lower()


def _pillar_choices():
    return "、".join(p for p in taxonomy.PILLARS if p != "offtopic")


def ledger_path_for(out_dir=None):
    """台账路径与 digest 落盘规则一致：out/signals/ledger.json。

    out_dir 传的是 out/digest 或 out/decisions，取它的上一级再拼 signals/；
    若调用方直接传了 out/，则用 out_dir/signals/ledger.json。
    """
    if out_dir:
        base = os.path.abspath(out_dir)
        sibling = os.path.join(os.path.dirname(base), "signals", "ledger.json")
        nested = os.path.join(base, "signals", "ledger.json")
        if not os.path.exists(sibling) and os.path.exists(nested):
            return nested
        return sibling
    return os.path.join(HERE, "out", "signals", "ledger.json")


def _signal_rank(row):
    try:
        days = int(row.get("days_seen") or 0)
    except (TypeError, ValueError):
        days = 0
    return (-days, str(row.get("last_seen") or ""), str(row.get("id") or ""))


def eligible_signals(ledger, used_signal_ids=()):
    """台账里够格晋升的信号：status=open、days_seen≥2 或证据≥2 条、未被已有题占用。"""
    rows = ledger.get("signals") if isinstance(ledger, dict) else None
    if not isinstance(rows, list):
        return []
    used = set(used_signal_ids or ())
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if row.get("status") != "open":
            continue
        sid = str(row.get("id") or "").strip()
        title = str(row.get("title") or "").strip()
        pillar = row.get("pillar")
        if not sid or not title or sid in used:
            continue
        if pillar not in taxonomy.PILLARS or pillar == "offtopic":
            continue
        try:
            days = int(row.get("days_seen") or 0)
        except (TypeError, ValueError):
            days = 0
        ev = row.get("evidence")
        links = [e for e in ev if isinstance(e, dict) and str(e.get("link") or "").strip()] \
            if isinstance(ev, list) else []
        if not links:
            continue
        if days < PROMOTE_MIN_DAYS and len(links) < PROMOTE_MIN_EVIDENCE:
            continue
        out.append(row)
    return out


def _active_counts(qs):
    counts = {p: 0 for p in taxonomy.PILLARS if p != "offtopic"}
    for q in qs or []:
        if not isinstance(q, dict):
            continue
        pillar = q.get("pillar")
        if pillar in counts:
            counts[pillar] += 1
    return counts


def select_promotions(ledger, qs, n):
    """按主线配额从台账挑出最多 n 条待晋升信号，返回 (chosen, counts)。

    chosen 是信号台账行（按主线程序），counts 是挑完后的各主线活跃题数。
    每步从「还有候选信号且活跃题 < PILLAR_CAP」的主线里取活跃题最少的
    （并列按 taxonomy 顺序），保证先补最稀疏的主线，且单主线不超过上限。
    """
    used = {q.get("signal_id") for q in qs or []
            if isinstance(q, dict) and q.get("signal_id")}
    queues = {}
    for row in sorted(eligible_signals(ledger, used), key=_signal_rank):
        queues.setdefault(row["pillar"], []).append(row)
    counts = _active_counts(qs)
    order = [p for p in taxonomy.PILLARS if p != "offtopic"]
    chosen = []
    while len(chosen) < n:
        pillars = [p for p in order
                   if queues.get(p) and counts.get(p, 0) < PILLAR_CAP]
        if not pillars:
            break
        pillar = min(pillars, key=lambda p: (counts.get(p, 0), order.index(p)))
        chosen.append(queues[pillar].pop(0))
        counts[pillar] = counts.get(pillar, 0) + 1
    return chosen, counts


def _existing_lines(qs):
    return "\n".join("- %s: %s" % (q.get("slug"), (q.get("question") or "")[:100])
                     for q in qs if isinstance(q, dict))


def _format_signal(row):
    parts = [
        "signal_id=%s" % row.get("id"),
        "pillar=%s" % row.get("pillar"),
        "days_seen=%s" % row.get("days_seen", 0),
        "title=%s" % (row.get("title") or "")[:160],
    ]
    for label, key in (("现象", "phenomenon"), ("为什么", "why"), ("观察", "watch")):
        value = str(row.get(key) or "").strip()
        if value:
            parts.append("%s：%s" % (label, value[:200]))
    links = [str(e.get("link") or "") for e in row.get("evidence") or []
             if isinstance(e, dict) and e.get("link")]
    if links:
        parts.append("证据：" + " ".join(links[:3]))
    return "- " + " | ".join(parts)


def _promotion_prompt(chosen, qs):
    sig_lines = "\n".join(_format_signal(r) for r in chosen)
    counts = _active_counts(qs)
    active = "、".join("%s=%d" % (p, counts.get(p, 0))
                      for p in taxonomy.PILLARS if p != "offtopic")
    forecastable = "、".join(market_collect.FORECASTABLE)
    ops = "|".join('"%s"' % op for op in _PROMOTE_OPS)
    return (
        "以下是从「每日简报信号台账」里按主线配额选出的 %d 条信号"
        "（先补活跃题最少的主线，单主线活跃题上限 %d；当前活跃题数：%s）。\n"
        "请把每条信号各晋升为 1 道新的 90 天决策题：一条信号只能对应 1 道题，"
        "signal_id 必须原样填回，不能合并、遗漏或替换成别的信号：\n%s\n\n"
        "已有题目（不能重复）：\n%s\n\n"
        "请提出 %d 个新的 90 天决策问题。要求：\n"
        "1) 每题只问一个明确的决策判断，带具体阈值/对象/时间窗，可证伪；\n"
        "2) 每题必须给出可查的市场判据 watch_rule："
        "{\"series\":\"...\",\"op\":%s,"
        "\"value\":数字,\"date\":\"YYYY-MM-DD\"}，"
        "series 只能从白名单里选：%s；date 必须在今天之后、horizon 天之内；\n"
        "3) pillar 沿用对应信号的 pillar；\n"
        "4) 与已有题目主题不重复，slug 用英文小写+连字符，≤40 字符，"
        "不能与已有 slug 重复，两题也不能同 slug；\n"
        "5) 输出 JSON：{\"questions\":[{\"question\":\"...\",\"slug\":\"...\","
        "\"days\":30,\"horizon\":90,\"items\":120,\"pillar\":\"rates\","
        "\"signal_id\":\"xxxx\",\"watch_rule\":{\"series\":\"DGS10\","
        "\"op\":\">=\",\"value\":5.0,\"date\":\"YYYY-MM-DD\"}}]}"
        % (len(chosen), PILLAR_CAP, active, sig_lines, _existing_lines(qs) or "-（无）",
           len(chosen), ops, forecastable)
    )


def _titles_prompt(qs, n, titles):
    return (
        "已有题目（不能重复）：\n" + _existing_lines(qs) +
        "\n\n最近两周的材料标题（可作为选题线索）：\n" + (titles or "（无）") +
        "\n\n请提出 %d 个新的 90 天决策问题。要求：\n"
        "1) 每题只问一个明确的决策判断，带具体阈值/对象/时间窗，可证伪；\n"
        "2) 与已有题目主题不重复，尽量从上面材料里找新出现的风险点；\n"
        "3) slug 用英文小写+连字符，≤40 字符，不能与已有 slug 重复；\n"
        "4) pillar 只能从这些里选：%s；\n"
        "5) 输出 JSON：{\"questions\":[{\"question\":\"...\",\"slug\":\"...\","
        "\"days\":30,\"horizon\":90,\"items\":120,\"pillar\":\"commodities\"}]}"
        % (n, _pillar_choices())
    )


def _validate_batch(items, have_slugs, have_qs, chosen_by_id=None, today=None):
    """补题校验（旧路径与晋升路径共用）。

    chosen_by_id 非 None 时是晋升路径：每题必须带候选里的 signal_id、一信号一题、
    pillar 沿用信号主线、watch_rule 必须合规且日期在时间窗内。
    """
    if not isinstance(items, list) or not items:
        return False, "需要 questions 非空数组"
    if chosen_by_id is not None and len(items) > len(chosen_by_id):
        return False, "一信号只能晋升一题（最多 %d 题）" % len(chosen_by_id)
    if today is None:
        today = datetime.now(timezone.utc).date()
    seen_slugs, seen_keys, seen_sids = set(), set(), set()
    for it in items:
        if not isinstance(it, dict):
            return False, "questions 元素必须是对象"
        qtext = str(it.get("question") or "").strip()
        slug = str(it.get("slug") or "").strip()
        if len(qtext) < 15:
            return False, "question 太短"
        if not _SLUG_RE.match(slug):
            return False, "slug 格式不对：%r" % slug
        if slug in have_slugs or slug in seen_slugs:
            return False, "slug 重复：%s" % slug
        seen_slugs.add(slug)
        qkey = _question_key(qtext)
        if qkey in have_qs:
            return False, "问题与已有题目重复"
        if qkey in seen_keys:
            return False, "问题重复"
        seen_keys.add(qkey)
        pillar = it.get("pillar")
        if pillar not in taxonomy.PILLARS or pillar == "offtopic":
            return False, "pillar 必须是 taxonomy 里的宏观类之一：%s" % pillar
        if chosen_by_id is None:
            continue
        sid = str(it.get("signal_id") or "").strip()
        if not sid:
            return False, "缺少 signal_id（一信号只能晋升一题）"
        if sid not in chosen_by_id:
            return False, "signal_id 不在本轮候选信号里：%s" % sid
        if sid in seen_sids:
            return False, "一信号只能晋升一题：%s" % sid
        seen_sids.add(sid)
        if pillar != chosen_by_id[sid].get("pillar"):
            return False, "pillar 必须沿用信号主线：%s" % chosen_by_id[sid].get("pillar")
        rule = signals._rule(it.get("watch_rule"))
        if rule is None:
            return False, "watch_rule 不合规：series 必须属于 FORECASTABLE 白名单且 op/value/date 合法"
        if rule["op"] not in _PROMOTE_OPS:
            return False, "watch_rule.op 只能取 %s：%s" % ("/".join(_PROMOTE_OPS), rule["op"])
        try:
            rd = datetime.strptime(rule["date"], "%Y-%m-%d").date()
            horizon = int(it.get("horizon") or 90)
        except (TypeError, ValueError):
            return False, "horizon 非整数"
        if horizon <= 0 or not (today < rd <= today + timedelta(days=horizon)):
            return False, "watch_rule.date 必须在今天之后且不超过 %d 天：%s" % (horizon, rule["date"])
    return True, ""


def _lineage(sig, created_at):
    return {
        "signal_id": sig.get("id"),
        "title": sig.get("title") or "",
        "pillar": sig.get("pillar") or "",
        "first_seen": sig.get("first_seen") or "",
        "last_seen": sig.get("last_seen") or "",
        "days_seen": int(sig.get("days_seen") or 0),
        "evidence": signals._merge_evidence([], sig.get("evidence")),
        "promoted_at": created_at,
    }


def _promote_added(new_items, chosen_by_id, created_at):
    added = []
    for it in new_items or []:
        if not isinstance(it, dict):
            continue
        sid = str(it.get("signal_id") or "").strip()
        sig = chosen_by_id.get(sid)
        if sig is None:
            continue
        added.append({
            "question": str(it.get("question")).strip(),
            "slug": str(it.get("slug")).strip(),
            "days": int(it.get("days") or 30),
            "horizon": int(it.get("horizon") or 90),
            "items": int(it.get("items") or 120),
            "pillar": sig.get("pillar"),
            "source": "digest-signal",
            "signal_id": sid,
            "created_at": created_at,
            "lineage": _lineage(sig, created_at),
            "watch_rule": signals._rule(it.get("watch_rule")),
        })
    return added


def _writeback_ledger(ledger, ledger_path, added):
    """晋升回写台账：status=promoted + question_slug，落盘。返回是否有改动。"""
    by_id = {r.get("id"): r for r in ledger.get("signals") or []
             if isinstance(r, dict) and r.get("id")}
    changed = False
    for q in added:
        sid = q.get("signal_id")
        row = by_id.get(sid)
        if row is None or row.get("status") != "open":
            continue
        row["status"] = "promoted"
        row["question_slug"] = q.get("slug")
        changed = True
    if changed:
        ledger["version"] = ledger.get("version") or signals.LEDGER_VERSION
        signals.save_ledger(ledger_path, ledger)
    return changed


def replenish(path, n=5, out_dir=None, chat=None, max_tokens=4000, ledger_path=None):
    """补齐 n 个新题并追加进 questions.json，返回新增的题目。

    优先读 out/signals/ledger.json，把 status=open、days_seen≥2 或证据≥2 条、按
    主线配额选出的信号晋升成题（每次最多 PROMOTE_MAX_PER_ROUND=3 题；
    source=digest-signal，带 lineage，回写台账 promoted + question_slug）；
    没有合格信号时退回旧的 store.window(14) raw 标题路径（source=llm-replenish）。
    """
    if n <= 0:
        return []
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    qs = data.get("questions", []) if isinstance(data, dict) else data
    if not isinstance(qs, list):
        qs = []
    have_slugs = {q.get("slug") for q in qs if isinstance(q, dict) and q.get("slug")}
    have_qs = {_question_key(q.get("question")) for q in qs if isinstance(q, dict)}

    lpath = ledger_path or ledger_path_for(out_dir)
    ledger = signals.load_ledger(lpath)
    used_sids = {q.get("signal_id") for q in qs
                 if isinstance(q, dict) and q.get("signal_id")}
    chosen, _counts = select_promotions(ledger, qs, min(n, PROMOTE_MAX_PER_ROUND))
    if not chosen and eligible_signals(ledger, used_sids):
        # 有合格信号但所有相关主线都已到 PILLAR_CAP：不再晋升，也不绕过配额走旧路径
        log.warn("question_pool.quota_full", ledger=lpath,
                 eligible=len(eligible_signals(ledger, used_sids)))
        return []

    if chat is None:
        import llm
        chat = llm.chat_json
    today = datetime.now(timezone.utc).date()
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if chosen:
        chosen_by_id = {str(r["id"]): r for r in chosen}
        prompt = _promotion_prompt(chosen, qs)

        def _check(candidate):
            items = candidate.get("questions") if isinstance(candidate, dict) else candidate
            return _validate_batch(items, have_slugs, have_qs,
                                   chosen_by_id=chosen_by_id, today=today)

        data2 = chat(prompt, system=REPLENISH_SYSTEM, check=_check, max_tokens=max_tokens)
        new_items = data2.get("questions") if isinstance(data2, dict) else data2
        added = _promote_added(new_items, chosen_by_id, created_at)
    else:
        import store
        rows = store.window(14, limit=200) or []
        titles = "\n".join("- " + (r.get("title") or "")[:120] for r in rows[:120]
                           if isinstance(r, dict) and r.get("title"))
        prompt = _titles_prompt(qs, n, titles)

        def _check(candidate):
            items = candidate.get("questions") if isinstance(candidate, dict) else candidate
            return _validate_batch(items, have_slugs, have_qs,
                                   chosen_by_id=None, today=today)

        data2 = chat(prompt, system=REPLENISH_SYSTEM, check=_check, max_tokens=max_tokens)
        new_items = data2.get("questions") if isinstance(data2, dict) else data2
        added = []
        for it in new_items or []:
            if not isinstance(it, dict):
                continue
            added.append({
                "question": str(it.get("question")).strip(),
                "slug": str(it.get("slug")).strip(),
                "days": int(it.get("days") or 30),
                "horizon": int(it.get("horizon") or 90),
                "items": int(it.get("items") or 120),
                "pillar": it.get("pillar") or "macro",
                "source": "llm-replenish",
                "signal_id": None,
                "created_at": created_at,
                "lineage": None,
            })

    if added:
        qs = list(qs) + added
        jsonio.dump_json(path, {"questions": qs}, indent=1)
        if chosen:
            try:
                _writeback_ledger(ledger, lpath, added)
            except Exception as exc:  # noqa: BLE001 — 题已落盘，台账回写失败要留痕
                log.warn("question_pool.ledger_writeback_failed",
                         ledger=lpath, error=str(exc)[:160])
    return added
