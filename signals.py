#!/usr/bin/env python3
"""signals.py — 每日简报「值得跟踪的信号」结构化校验与跨期台账。

P0（作者 2027-01-01 拍板：独立第二次 LLM 调用，不动简报正文）：
- `extract_day(day, items, md_text, ledger)`：md 已落盘后单独调一次
  `llm.chat_json`（短超时、单次不重试），读当日入选 items（编号）+ 简报
  「值得跟踪的信号」段 + 近 14 天 open 台账，抽 signals[]；失败由调用方
  降级为 signals=[]，不影响 digest 返回码。
- `backfill_digest(digest_dir, ledger_path)` / `signals.py --backfill`：
  对历史 out/digest/*.json+md 逐日补抽 signals 并合并进台账（手动跑，默认不跑）。
- `normalize_signals(raw, items, ledger=None)`：把 LLM 的 signals[] 归一化——
  evidence 材料编号映射回 {link,title,source,published,item_id}、生成稳定
  signal_id、处理 action（new / continue / close）与 ledger_id、交给
  `validate()` 过滤。
- `validate(signals)`：pillar ∈ taxonomy.PILLARS 且非 offtopic；每条 ≥1 条带
  link 的证据；watch 非空；watch_rule.series 不在 market_collect.FORECASTABLE
  时只丢该 rule（watch_rule 选填，丢了不影响信号本身）。
- `merge_day(ledger, day, signals)`：合并进台账（out/signals/ledger.json），
  幂等。new / 缺 action 走同 id 合并；continue 合并到 ledger_id 并刷新
  last_seen/days_seen；close 只能引用台账已有 id 并必须带理由，置
  status=closed + closed_reason。
- `close_stale(ledger, day, days=21)` / `signals.py --close-stale`：
  last_seen 超过 21 天仍 open → dormant（只标不删）。
- `recent_open(ledger, day, days=14, limit=12)`：给抽取 prompt 注入的台账段。
- `score_signals(ledger, day)` / `signals.py --score`（P2 记分卡）：对带
  watch_rule 且到期的信号按 market_series 自动判 hit / miss / unresolved，
  结果写回行内 `score` 字段。口径见 score_signals 的 docstring。
- `scorecard(ledger)`：汇总记分卡数字与最近判定，供校准页渲染。

依赖方向：digest → signals。decide 已经 import digest，所以这里**不** import
decide，watch_rule 白名单直接用 market_collect.FORECASTABLE（decide 的
FORECAST_SERIES 同源）。
"""
import argparse
import copy
import hashlib
import os
import re
import sys
import unicodedata
from datetime import date, datetime, timedelta, timezone

import forecast
import jsonio
import log
import market_collect
import taxonomy

HERE = os.path.dirname(os.path.abspath(__file__))
LEDGER_VERSION = 1
ACTIONS = ("new", "continue", "close")
# prompt 只让模型写 >= 或 <=；forecast.OPS 还支持 > / <，这里按 prompt 收紧，
# 不接收 == 等 forecast 无法判定的算子。
_RULE_OPS = (">=", "<=")
STALE_DAYS = 21
LEDGER_PROMPT_DAYS = 14
LEDGER_PROMPT_LIMIT = 12
# 独立第二次 LLM 调用抽 signals：短超时、单次不重试，失败只丢信号不丢简报
EXTRACT_TIMEOUT = 180
EXTRACT_MAX_TOKENS = 2500
EXTRACT_MAX_SIGNALS = 5
EXTRACT_SYSTEM = (
    "你是 geointel 的信号编辑。只根据给定材料与简报文本抽取结构化信号，"
    "绝不补充材料之外的事实；不确定就少写或不写。"
)
# 记分卡：到期后给数据发布留的宽限天数（与 forecast.STALE_DAYS 同源）
SCORE_GRACE_DAYS = forecast.STALE_DAYS
# 记分卡：watch_rule 缺可解析 date 的残行，以 last_seen + 30 天作为到期兜底
SCORE_FALLBACK_DAYS = 30
SCORE_HISTORY_LIMIT = 400
SCORE_RECENT = 8
DEFAULT_LEDGER = os.path.join(HERE, "out", "signals", "ledger.json")
_WORD_RE = re.compile(r"[^\w]+")


def _norm_title(title):
    """标题归一化：NFKC + 小写 + 非词字符折成空格 + 压空白（signal_id 与后续相似匹配用）。"""
    text = unicodedata.normalize("NFKC", str(title or "")).casefold()
    text = _WORD_RE.sub(" ", text)
    return " ".join(text.split())


def signal_id(pillar, title):
    """稳定可复算的信号 id：sha1(pillar + 归一化 title)[:8]。"""
    key = f"{pillar}{_norm_title(title)}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:8]


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _parse_day(value):
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def _rule(rule):
    """校验 watch_rule；series 不在白名单或形状不对 → None（只丢该 rule）。

    date 用与 score_signals 相同的 `_parse_day`（date.fromisoformat）校验并
    规范化成 YYYY-MM-DD，避免 strptime 接受 '2027-1-31' 这类非补零日期、
    下游 _parse_day 却解析失败导致永不判。
    """
    if not isinstance(rule, dict):
        return None
    series = _text(rule.get("series"))
    op = _text(rule.get("op"))
    value = rule.get("value")
    date_s = _text(rule.get("date"))
    if series not in market_collect.FORECASTABLE:
        return None
    if op not in _RULE_OPS:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    parsed = _parse_day(date_s)
    if parsed is None:
        return None
    return {"series": series, "op": op, "value": value,
            "date": parsed.isoformat()}


def _evidence(raw_ev, items):
    """材料编号（1-based，material() 的 [i]）→ 证据对象；无 link 或越界的丢掉，按 link 去重。"""
    out, seen = [], set()
    if not isinstance(raw_ev, list):
        return out
    n = len(items)
    for ref in raw_ev:
        if isinstance(ref, bool) or not isinstance(ref, int):
            continue
        if ref < 1 or ref > n:
            continue
        it = items[ref - 1]
        if not isinstance(it, dict):
            continue
        link = _text(it.get("link"))
        if not link or link in seen:
            continue
        seen.add(link)
        out.append({
            "link": link,
            "title": _text(it.get("title")),
            "source": it.get("source") or "",
            "published": it.get("published") or "",
            "item_id": _text(it.get("id")),
        })
    return out


def _row_evidence(row):
    ev = row.get("evidence")
    if not isinstance(ev, list):
        return []
    return [dict(e) for e in ev if isinstance(e, dict) and _text(e.get("link"))]


def validate(signals):
    """过滤不合格信号，返回合格子集；watch_rule 不合白名单只丢该 rule，不丢信号。"""
    out = []
    for sig in signals or []:
        if not isinstance(sig, dict):
            continue
        pillar = sig.get("pillar")
        if pillar not in taxonomy.PILLARS or pillar == "offtopic":
            continue
        if not _text(sig.get("title")):
            continue
        if not _text(sig.get("watch")):
            continue
        ev = sig.get("evidence") or []
        if not isinstance(ev, list):
            continue
        if not any(isinstance(e, dict) and _text(e.get("link")) for e in ev):
            continue
        cleaned = dict(sig)
        cleaned["watch_rule"] = _rule(sig.get("watch_rule"))
        out.append(cleaned)
    return out


def _is_open(row):
    """只有 status 明确为 open 的台账行才算活跃（closed/dormant/promoted 都不算）。"""
    return row.get("status") == "open"


def _open_index(ledger):
    """台账中 status=open 的条目索引 {id: row}；兼容直接传 id 集合。"""
    if isinstance(ledger, dict):
        rows = ledger.get("signals")
        if not isinstance(rows, list):
            return {}
        return {
            str(r["id"]): r for r in rows
            if isinstance(r, dict) and r.get("id") and _is_open(r)
        }
    if isinstance(ledger, (set, frozenset, list, tuple)):
        return {str(x): {} for x in ledger if isinstance(x, str) and x}
    return {}


def normalize_signals(raw, items, ledger=None, ledger_ids=None):
    """把 LLM 的 signals（{"signals":[...]} 或直接列表）归一化成台账/落盘用的结构。

    action 不合法（或缺失）按 new 处理；continue 引用了台账里不存在/非 open 的
    id 时兜底为 new；close 只能引用台账里 open 的 id 且必须带理由（否则整条
    忽略并 log.warn）。解析/校验失败不抛异常：不合格条目被丢弃并 log.warn，
    调用方拿到的始终是列表。
    """
    if isinstance(raw, dict):
        entries = raw.get("signals")
    else:
        entries = raw
    if not isinstance(entries, list):
        log.warn("signals.not_list", kind=type(entries).__name__)
        return []
    open_index = _open_index(ledger if ledger is not None else ledger_ids)
    items = items or []
    candidates, seen_ids = [], set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        action = _text(entry.get("action")).lower()
        if action not in ACTIONS:
            if action:
                log.warn("signals.invalid_action", action=action[:32])
            action = "new"
        ledger_id = _text(entry.get("ledger_id")) or None
        row = open_index.get(ledger_id) if ledger_id else None
        if action == "close":
            if row is None:
                log.warn("signals.close_rejected", ledger_id=ledger_id or "",
                         reason="unknown_ledger_id")
                continue
            if not (_text(entry.get("closed_reason")) or _text(entry.get("why"))):
                log.warn("signals.close_rejected", ledger_id=ledger_id,
                         reason="missing_reason")
                continue
        elif action == "continue":
            if row is None:
                log.warn("signals.continue_fallback_new", ledger_id=ledger_id or "")
                action, ledger_id = "new", None
        if action == "new":
            ledger_id, row = None, None
        title = _text(entry.get("title"))
        pillar = _text(entry.get("pillar"))
        if row is not None:
            # 续报/关闭指向台账既有条目：标题、主线沿用台账，缺了才用本次的
            title = _text(row.get("title")) or title
            pillar = _text(row.get("pillar")) or pillar
        if not title or not pillar:
            continue
        if row is not None and ledger_id:
            sid = ledger_id
        else:
            sid = signal_id(pillar, title)
        if sid in seen_ids:  # 同一期里同一 id 重复出现只留第一条
            continue
        seen_ids.add(sid)
        phenomenon = _text(entry.get("phenomenon"))
        why = _text(entry.get("why"))
        watch = _text(entry.get("watch"))
        ev = _evidence(entry.get("evidence"), items)
        closed_reason = None
        if action == "close":
            closed_reason = _text(entry.get("closed_reason")) or why
            # close 允许只给 id + 理由：其余展示字段沿用台账，理由只认本次给的
            if row is not None:
                phenomenon = phenomenon or _text(row.get("phenomenon"))
                why = why or _text(row.get("why"))
                watch = watch or _text(row.get("watch"))
        elif action == "continue":
            if row is not None:
                phenomenon = phenomenon or _text(row.get("phenomenon"))
                why = why or _text(row.get("why"))
                watch = watch or _text(row.get("watch"))
        if row is not None and not ev:
            ev = _row_evidence(row)
        candidates.append({
            "id": sid,
            "action": action,
            "ledger_id": ledger_id,
            "title": title,
            "pillar": pillar,
            "phenomenon": phenomenon,
            "why": why,
            "watch": watch,
            "watch_rule": _rule(entry.get("watch_rule")),
            "evidence": ev,
            "closed_reason": closed_reason,
        })
    kept = validate(candidates)
    if len(kept) != len(entries):
        log.warn("signals.invalid", raw=len(entries), kept=len(kept))
    return kept


def _merge_evidence(old, new):
    """evidence 去重追加（以 link 为键）。"""
    out = [dict(e) for e in old if isinstance(e, dict)]
    seen = {_text(e.get("link")) for e in out}
    for e in new or []:
        if not isinstance(e, dict):
            continue
        link = _text(e.get("link"))
        if not link or link in seen:
            continue
        seen.add(link)
        out.append(dict(e))
    return out


def _merge_into(row, day, sig):
    """同 id / continue 共用：刷新 last_seen/days_seen、evidence 去重追加、字段取新。"""
    last = row.get("last_seen") or ""
    if not last or day > last:
        row["last_seen"] = day
        row["days_seen"] = int(row.get("days_seen") or 0) + 1
    # day == last（同日重跑）或 day < last（乱序旧日期）都不改天数，保证幂等
    row["evidence"] = _merge_evidence(row.get("evidence"), sig.get("evidence"))
    for key in ("phenomenon", "why", "watch"):
        value = sig.get(key)
        if value:
            row[key] = value
    if sig.get("watch_rule") is not None:
        row["watch_rule"] = sig["watch_rule"]


def merge_day(ledger, day, signals):
    """把某一天的 signals 合并进台账，返回新台账（不改入参，幂等）。

    - new（或 action 缺失/不合法）：现有同 id 合并逻辑；新 id 追加为
      status=open，first_seen=last_seen=day，days_seen=1。同 id 命中
      closed/dormant 行时自动重开（status=open、closed_reason=None，刷新
      last_seen/days_seen 等）；promoted 行保持 promoted（不重开）。
    - continue：ledger_id 必须对应 status=open 的行，按同 id 合并逻辑刷新
      last_seen / days_seen / evidence / phenomenon / why / watch / watch_rule；
      id 与 title/pillar 保持不变。id 不存在或非 open 时兜底走 new。
    - close：ledger_id 必须对应 status=open 的行且带理由（closed_reason 或
      why），否则拒绝并 log.warn（不新建、不改动）；成功则 status=closed、
      closed_reason=理由。
    """
    out = copy.deepcopy(ledger) if isinstance(ledger, dict) else {}
    rows = out.get("signals")
    if not isinstance(rows, list):
        rows = []
    out["version"] = LEDGER_VERSION
    out["signals"] = rows
    by_id = {r.get("id"): r for r in rows if isinstance(r, dict) and r.get("id")}

    for sig in signals or []:
        if not isinstance(sig, dict):
            continue
        action = _text(sig.get("action")).lower()
        if action not in ACTIONS:
            action = "new"
        ledger_id = _text(sig.get("ledger_id"))
        if action == "continue":
            row = by_id.get(ledger_id) if ledger_id else None
            if row is not None and _is_open(row):
                _merge_into(row, day, sig)
                continue
            action = "new"  # ledger_id 不存在或非 open：兜底当 new
        elif action == "close":
            row = by_id.get(ledger_id) if ledger_id else None
            reason = _text(sig.get("closed_reason")) or _text(sig.get("why"))
            if row is None:
                log.warn("signals.close_rejected", ledger_id=ledger_id or "",
                         day=day, reason="unknown_ledger_id")
                continue
            if not _is_open(row):
                log.warn("signals.close_rejected", ledger_id=ledger_id, day=day,
                         reason="not_open", status=row.get("status"))
                continue
            if not reason:
                log.warn("signals.close_rejected", ledger_id=ledger_id, day=day,
                         reason="missing_reason")
                continue
            row["status"] = "closed"
            row["closed_reason"] = reason
            continue

        sid = _text(sig.get("id"))
        if not sid:
            title = _text(sig.get("title"))
            pillar = _text(sig.get("pillar"))
            if title and pillar:
                sid = signal_id(pillar, title)
        if not sid:
            continue
        row = by_id.get(sid)
        if row is not None and row.get("status") in ("closed", "dormant"):
            # 已关/休眠的信号再次以 new（含 continue 兜底）出现：重开为 open，
            # 清掉 closed_reason，否则新证据会被黑洞在 closed 行里（不进
            # recent_open、不能晋升）。promoted 不重开。
            row["status"] = "open"
            row["closed_reason"] = None
        if row is None:
            row = {
                "id": sid,
                "title": sig.get("title") or "",
                "pillar": sig.get("pillar") or "",
                "phenomenon": sig.get("phenomenon") or "",
                "why": sig.get("why") or "",
                "watch": sig.get("watch") or "",
                "watch_rule": sig.get("watch_rule"),
                "evidence": _merge_evidence([], sig.get("evidence")),
                "first_seen": day,
                "last_seen": day,
                "days_seen": 1,
                "status": "open",
                "question_slug": None,
                "closed_reason": None,
            }
            rows.append(row)
            by_id[sid] = row
            continue
        _merge_into(row, day, sig)
    return out


def recent_open(ledger, day, days=LEDGER_PROMPT_DAYS, limit=LEDGER_PROMPT_LIMIT):
    """近 days 天内 last_seen 的 open 信号（按 last_seen/days_seen 倒序，最多 limit 条）。"""
    rows = ledger.get("signals") if isinstance(ledger, dict) else None
    today = _parse_day(day)
    if today is None or not isinstance(rows, list) or limit <= 0:
        return []
    out = []
    for row in rows:
        if not isinstance(row, dict) or not _is_open(row):
            continue
        if not _text(row.get("id")):
            continue
        last = _parse_day(row.get("last_seen"))
        if last is None or (today - last).days > days:
            continue
        out.append(row)
    out.sort(key=lambda r: (str(r.get("last_seen") or ""),
                            int(r.get("days_seen") or 0),
                            str(r.get("id") or "")), reverse=True)
    return out[:limit]


def signals_section(md_text):
    """取简报 md 的「## 值得跟踪的信号」一节正文；找不到返回空串。"""
    text = md_text or ""
    m = re.search(r"^##\s*值得跟踪的信号\s*$", text, re.M)
    if not m:
        return ""
    rest = text[m.end():]
    end = re.search(r"^(?:##\s|\s*---\s*$|源状态：)", rest, re.M)
    return (rest[:end.start()] if end else rest).strip()


def extract_prompt(items, md_signals="", ledger_rows=None):
    """独立抽取调用的 prompt：编号材料 + 简报信号段 + 近 14 天 open 台账。"""
    lines = []
    for i, it in enumerate(items or [], 1):
        if not isinstance(it, dict):
            continue
        date_s = str(it.get("published") or "")[:10]
        lines.append(f"[{i}] ({it.get('source') or ''} · {date_s}) "
                     f"{it.get('title') or ''} | {it.get('link') or ''}")
    pillars = "、".join(k for k in taxonomy.PILLARS if k != "offtopic")
    forecastable = "、".join(market_collect.FORECASTABLE)
    if ledger_rows:
        ledger_lines = ["近 14 天台账信号（status=open；格式：ledger_id | title | watch）："]
        for row in ledger_rows:
            ledger_lines.append(f"- {row.get('id') or ''} | {row.get('title') or ''} | "
                                f"{row.get('watch') or ''}")
        ledger_block = "\n".join(ledger_lines)
    else:
        ledger_block = "近 14 天台账信号（status=open）：无。本次所有信号都写 action=new。"
    hint = ("今日简报「值得跟踪的信号」原文（仅供参考，事实以材料为准）：\n" + md_signals
            if md_signals else "今日简报「值得跟踪的信号」段缺失，请直接从材料中抽取 1–5 条信号。")
    return (
        "下面是一份每日简报的入选材料（编号、来源、时间、标题、链接）与它的「值得跟踪的信号」段。\n"
        "请把简报里的信号抽成结构化 JSON，输出格式：\n"
        '{"signals":[{"action":"new|continue|close","ledger_id":"…","title":"…",'
        '"pillar":"…","phenomenon":"…","why":"…","watch":"…","evidence":[1,7],'
        '"watch_rule":{"series":"DGS10","op":">=","value":5.0,"date":"YYYY-MM-DD"},'
        '"closed_reason":"…"}]}\n'
        "规则：\n"
        "- 抽 1–5 条信号，尽量与简报「值得跟踪的信号」3 条一一对应；\n"
        "- 先看下方台账段：台账里已有的主题写 action=continue，ledger_id 填对应 id，"
        "title/pillar 沿用台账，phenomenon/why/watch/evidence 用今天的材料更新；\n"
        "- 认为该信号已结束或不再成立的写 action=close，ledger_id 填对应 id，"
        "closed_reason（或 why）写关闭理由；\n"
        "- 新出现的主题写 action=new，ledger_id 写 null；continue/close 只能引用台账里的 id；\n"
        f"- pillar 只能取：{pillars}；\n"
        "- evidence 是材料编号数组（至少 1 个），只放真正支撑这条信号的材料；\n"
        "- watch_rule 选填：只有能对应到下列日频行情序列之一才填，否则省略或写 null；"
        f"series 只能取：{forecastable}；op 只能取 >= 或 <=；date 为 YYYY-MM-DD；\n"
        "- 只使用材料里出现的事实、数字、机构名，不要补充材料之外的内容。\n\n"
        f"{hint}\n\n{ledger_block}\n\n材料：\n" + "\n".join(lines)
    )


def _extract_check(data):
    """chat_json 校验：signals 非空、≤5 条，至少一条有 title 与整数 evidence 编号。"""
    entries = data.get("signals") if isinstance(data, dict) else data
    if not isinstance(entries, list) or not entries:
        return False, "需要 signals 非空数组"
    if len(entries) > EXTRACT_MAX_SIGNALS:
        return False, "signals 最多 %d 条" % EXTRACT_MAX_SIGNALS
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        ev = entry.get("evidence")
        if _text(entry.get("title")) and isinstance(ev, list) and any(
                isinstance(x, int) and not isinstance(x, bool) for x in ev):
            return True, ""
    return False, "至少一条信号需要 title 与 evidence 材料编号"


def extract_day(day, items, md_text="", ledger=None, chat=None,
                timeout=EXTRACT_TIMEOUT, max_tokens=EXTRACT_MAX_TOKENS):
    """独立第二次 LLM 调用：抽当日结构化信号，返回 normalize_signals 后的列表。

    与简报正文生成完全解耦：调用方在 md 落盘之后再调用，本函数抛出的任何
    异常都由调用方 try/except 降级为 signals=[]，不影响简报返回码。
    """
    ledger = ledger if isinstance(ledger, dict) else {"signals": []}
    rows = recent_open(ledger, day)
    prompt = extract_prompt(items, signals_section(md_text), rows)
    if chat is None:
        import llm
        chat = llm.chat_json
    data = chat(prompt, system=EXTRACT_SYSTEM, check=_extract_check,
                timeout=timeout, max_tokens=max_tokens,
                repair_attempts=0, kind="digest.signals")
    return normalize_signals(data, items, ledger=ledger)


def backfill_digest(digest_dir, ledger_path, limit=None, force=False, chat=None,
                    timeout=EXTRACT_TIMEOUT):
    """对历史 out/digest/YYYY-MM-DD.{json,md} 逐日补抽 signals 并合并台账。

    默认跳过 json 里已有非空 signals 的日期（force=True 重抽）。单日失败只
    log.warn 并继续下一日；返回 {"done", "skipped", "failed"}。
    """
    ledger = load_ledger(ledger_path)
    try:
        names = sorted(n for n in os.listdir(digest_dir)
                       if re.match(r"^\d{4}-\d{2}-\d{2}\.json$", n))
    except OSError as exc:
        log.warn("signals.backfill_dir_failed", dir=digest_dir, error=str(exc)[:160])
        return {"done": 0, "skipped": 0, "failed": 0}
    if limit:
        names = names[-limit:]
    done = skipped = failed = 0
    for name in names:
        day = name[:-5]
        jpath = os.path.join(digest_dir, name)
        meta = jsonio.load_json(jpath, None)
        if not isinstance(meta, dict):
            failed += 1
            continue
        if meta.get("signals") and not force:
            skipped += 1
            continue
        md_text = ""
        try:
            with open(os.path.join(digest_dir, day + ".md"), encoding="utf-8") as f:
                md_text = f.read()
        except OSError:
            pass
        try:
            sigs = extract_day(day, meta.get("items") or [], md_text,
                               ledger=ledger, chat=chat, timeout=timeout)
        except Exception as exc:  # noqa: BLE001 — 单日失败继续下一日
            log.warn("signals.backfill_failed", day=day, error=str(exc)[:160])
            failed += 1
            continue
        meta["signals"] = sigs
        jsonio.dump_json(jpath, meta, indent=1)
        ledger = merge_day(ledger, day, sigs)
        save_ledger(ledger_path, ledger)
        done += 1
    return {"done": done, "skipped": skipped, "failed": failed}


def close_stale(ledger, day, days=STALE_DAYS):
    """last_seen 超过 days 天仍 open 的信号 → status=dormant（只标不删，幂等）。"""
    out = copy.deepcopy(ledger) if isinstance(ledger, dict) else {}
    rows = out.get("signals")
    if not isinstance(rows, list):
        rows = []
    out["version"] = out.get("version") or LEDGER_VERSION
    out["signals"] = rows
    today = _parse_day(day)
    if today is None:
        return out
    for row in rows:
        if not isinstance(row, dict) or not _is_open(row):
            continue
        last = _parse_day(row.get("last_seen"))
        if last is None:
            continue
        if (today - last).days > days:
            row["status"] = "dormant"
    return out


def _rule_reason(raw):
    """无效 watch_rule 的 unresolved 原因：无序列 / 未知序列 / 规则不合法。"""
    if not isinstance(raw, dict):
        return "invalid_rule"
    series = _text(raw.get("series"))
    if not series:
        return "no_series"
    if series not in market_collect.FORECASTABLE:
        return "unknown_series"
    return "invalid_rule"


def score_signals(ledger, day, history_fn=None):
    """对台账里带 watch_rule 且到期的信号自动判定，返回新台账（不改入参）。

    判定口径（明确写死）：
    - 无 watch_rule（None/缺省）→ **不打分**，不加 score 字段（记分卡另计
      no_rule）；若该行残留旧 score（手改台账去掉 rule）则一并清掉。
    - watch_rule 形状合法（series ∈ market_collect.FORECASTABLE、op ∈ {>=,<=}、
      value 为数值、date 为 YYYY-MM-DD）→ **到期日 = watch_rule.date**（不是
      last_seen+30d；rule.date 未过则不打分，等它到期）。到期后取
      `forecast.observation`（date 当天或之前最近一条观测，最多回看
      forecast.STALE_DAYS=7 天）与阈值比较：成立 hit，否则 miss，写
      {verdict, checked_at, observed, observed_date, rule}。
      到期后 7 天内仍无观测视为数据尚未发布（不写 score，下轮再判）；超过 7 天
      仍无观测 → unresolved(reason=no_data)。history_fn 抛异常只 log.warn 并
      跳过该条（下轮重试），不写死 unresolved。
    - watch_rule 形状不合法（无序列/未知序列/坏 op/坏 value/坏 date）→ 到期日取
      rule.date（若可解析），否则 last_seen + 30 天兜底；到期记 unresolved，
      reason ∈ {no_series, unknown_series, invalid_rule}。
    - 幂等与重判：已判 hit/miss 且 rule 未变 → 保留原 score（跨日稳定）；unresolved
      每次重查（数据到了可转 hit/miss）；rule 变了 → 旧 score 作废重判；同日重跑
      checked_at 相同，结果完全一致。
    """
    out = copy.deepcopy(ledger) if isinstance(ledger, dict) else {}
    rows = out.get("signals")
    if not isinstance(rows, list):
        rows = []
    out["version"] = out.get("version") or LEDGER_VERSION
    out["signals"] = rows
    today = _parse_day(day)
    if today is None:
        return out
    day_s = today.isoformat()
    if history_fn is None:
        import store
        history_fn = lambda s: store.market_history(s, limit=SCORE_HISTORY_LIMIT)  # noqa: E731
    cache = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_rule = row.get("watch_rule")
        if raw_rule is None:
            row.pop("score", None)  # 无 rule：不打分；手改台账去掉 rule 时清掉旧 score
            continue
        rule = _rule(raw_rule)
        current_rule = rule if rule is not None else raw_rule
        existing = row.get("score") if isinstance(row.get("score"), dict) else None
        if existing is not None and existing.get("rule") != current_rule:
            row.pop("score", None)  # rule 已变，旧判定作废
            existing = None
        rule_date = _parse_day(raw_rule.get("date")) if isinstance(raw_rule, dict) else None
        if rule is not None:
            due_day = _parse_day(rule["date"])  # _rule 已规范化，必可解析
        else:
            last = _parse_day(row.get("last_seen"))
            due_day = rule_date or (
                last + timedelta(days=SCORE_FALLBACK_DAYS) if last is not None else None)
            if due_day is None:
                # 既无可用 rule.date 也无 last_seen：立即记 unresolved，避免永久 pending
                due_day = today
        if due_day is None or today < due_day:
            continue
        if rule is None:
            row["score"] = {
                "verdict": "unresolved",
                "checked_at": day_s,
                "observed": None,
                "observed_date": None,
                "rule": raw_rule,
                "reason": _rule_reason(raw_rule),
            }
            continue
        if existing is not None and existing.get("verdict") in ("hit", "miss"):
            continue  # 已定案且 rule 未变：保留，不重算
        series = rule["series"]
        if series not in cache:
            try:
                cache[series] = history_fn(series)
            except Exception as exc:  # noqa: BLE001 — 数据源坏了跳过，下轮再试
                log.warn("signals.score_history_failed", series=series,
                         error=str(exc)[:160])
                cache[series] = None
        history = cache[series]
        if history is None:
            continue
        obs = forecast.observation(history, rule_date)
        if obs is None:
            if (today - rule_date).days <= SCORE_GRACE_DAYS:
                continue  # 到期但数据未发布：留待下轮
            row["score"] = {
                "verdict": "unresolved",
                "checked_at": day_s,
                "observed": None,
                "observed_date": None,
                "rule": rule,
                "reason": "no_data",
            }
            continue
        occurred = forecast.OPS[rule["op"]](obs[1], rule["value"])
        row["score"] = {
            "verdict": "hit" if occurred else "miss",
            "checked_at": day_s,
            "observed": obs[1],
            "observed_date": obs[0].isoformat(),
            "rule": rule,
        }
    return out


def scorecard(ledger, recent=SCORE_RECENT):
    """汇总记分卡数字（只读，不写台账）：已判定/命中/未中/无法判定/命中率/最近几条。"""
    rows = ledger.get("signals") if isinstance(ledger, dict) else None
    if not isinstance(rows, list):
        rows = []
    hit = miss = unresolved = pending = no_rule = 0
    scored = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        score = row.get("score")
        if not isinstance(score, dict) or not _text(score.get("verdict")):
            if row.get("watch_rule") is None:
                no_rule += 1
            else:
                pending += 1
            continue
        verdict = score.get("verdict")
        if verdict == "hit":
            hit += 1
        elif verdict == "miss":
            miss += 1
        else:
            unresolved += 1
        scored.append((row, score))
    decided = hit + miss
    hit_rate = round(100.0 * hit / decided, 1) if decided else None
    scored.sort(key=lambda rs: (str(rs[1].get("checked_at") or ""),
                                str(rs[1].get("observed_date") or ""),
                                str(rs[0].get("id") or "")), reverse=True)
    recent_rows = []
    for row, score in scored[:max(0, recent)]:
        rule = score.get("rule")
        recent_rows.append({
            "id": _text(row.get("id")),
            "title": _text(row.get("title")),
            "pillar": _text(row.get("pillar")),
            "rule": rule if isinstance(rule, dict) else {},
            "verdict": score.get("verdict"),
            "reason": score.get("reason"),
            "observed": score.get("observed"),
            "observed_date": score.get("observed_date"),
            "checked_at": score.get("checked_at"),
            "date": score.get("observed_date") or score.get("checked_at") or "",
        })
    return {
        "judged": hit + miss + unresolved,
        "hit": hit,
        "miss": miss,
        "unresolved": unresolved,
        "decided": decided,
        "hit_rate": hit_rate,
        "pending": pending,
        "no_rule": no_rule,
        "recent": recent_rows,
    }


def load_ledger(path):
    """读台账；读不到或损坏当空账（台账是纯代码产物，不能阻断简报）。"""
    data = jsonio.load_json(path, None)
    if not isinstance(data, dict) or not isinstance(data.get("signals"), list):
        return {"version": LEDGER_VERSION, "signals": []}
    return data


def save_ledger(path, ledger):
    jsonio.dump_json(path, ledger, indent=1)


def main(argv=None):
    ap = argparse.ArgumentParser(description="信号台账维护")
    ap.add_argument("--close-stale", action="store_true",
                    help="last_seen 超过 21 天仍 open → status=dormant（只标不删）")
    ap.add_argument("--score", action="store_true",
                    help="对到期 watch_rule 自动判 hit/miss/unresolved 并回写台账")
    ap.add_argument("--backfill", action="store_true",
                    help="对历史 out/digest 逐日补抽 signals 并合并台账（手动跑）")
    ap.add_argument("--digest-dir", default=os.path.join(HERE, "out", "digest"))
    ap.add_argument("--limit", type=int, default=None, help="backfill 只跑最近 N 期")
    ap.add_argument("--force", action="store_true", help="backfill 重抽已有 signals 的日期")
    ap.add_argument("--ledger", default=DEFAULT_LEDGER, help="台账路径")
    ap.add_argument("--days", type=int, default=STALE_DAYS, help="休眠阈值天数")
    ap.add_argument("--day", default=None, help="基准日期 YYYY-MM-DD（默认今天 UTC）")
    args = ap.parse_args(argv)
    if not args.close_stale and not args.score and not args.backfill:
        ap.print_help()
        return 2
    day = args.day or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if args.backfill:
        res = backfill_digest(args.digest_dir, args.ledger, limit=args.limit,
                              force=args.force)
        print("backfill: done=%d skipped=%d failed=%d"
              % (res["done"], res["skipped"], res["failed"]))
    ledger = load_ledger(args.ledger)
    if args.score:
        ledger = score_signals(ledger, day)
        save_ledger(args.ledger, ledger)
        card = scorecard(ledger)
        print(f"score: judged={card['judged']} hit={card['hit']} miss={card['miss']} "
              f"unresolved={card['unresolved']} hit_rate={card['hit_rate']} "
              f"(day={day}, pending={card['pending']}, no_rule={card['no_rule']})")
    if args.close_stale:
        updated = close_stale(ledger, day, days=args.days)
        marked = sum(1 for old, new in zip(ledger["signals"], updated["signals"])
                     if isinstance(old, dict) and old.get("status") != new.get("status"))
        save_ledger(args.ledger, updated)
        print(f"close-stale: {marked} -> dormant (day={day}, days>{args.days})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
