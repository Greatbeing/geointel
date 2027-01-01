#!/usr/bin/env python3
"""signals.py — 每日简报「值得跟踪的信号」结构化校验与跨期台账。

P0（方案 A + B 第一刀）：
- `normalize_signals(raw, items)`：把 LLM 同一次调用里追加的 signals[] 归一化——
  evidence 材料编号映射回 {link,title,source,published}、生成稳定 signal_id、
  交给 `validate()` 过滤。
- `validate(signals)`：pillar ∈ taxonomy.PILLARS 且非 offtopic；每条 ≥1 条带
  link 的证据；watch 非空；watch_rule.series 不在 market_collect.FORECASTABLE
  时只丢该 rule（watch_rule 选填，丢了不影响信号本身）。
- `merge_day(ledger, day, signals)`：同 id 合并进台账（out/signals/ledger.json），
  幂等。P0 只做同 id 合并；相似合并、续报/关闭、晋升留到 P1/P2。

依赖方向：digest → signals。decide 已经 import digest，所以这里**不** import
decide，watch_rule 白名单直接用 market_collect.FORECASTABLE（decide 的
FORECAST_SERIES 同源）。
"""
import copy
import hashlib
import re
import unicodedata
from datetime import datetime

import jsonio
import log
import market_collect
import taxonomy

LEDGER_VERSION = 1
_RULE_OPS = {">=", "<=", ">", "<", "=="}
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


def _rule(rule):
    """校验 watch_rule；series 不在白名单或形状不对 → None（只丢该 rule）。"""
    if not isinstance(rule, dict):
        return None
    series = _text(rule.get("series"))
    op = _text(rule.get("op"))
    value = rule.get("value")
    date = _text(rule.get("date"))
    if series not in market_collect.FORECASTABLE:
        return None
    if op not in _RULE_OPS:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        return None
    return {"series": series, "op": op, "value": value, "date": date}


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
        })
    return out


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


def normalize_signals(raw, items):
    """把 LLM 的 signals（{"signals":[...]} 或直接列表）归一化成台账/落盘用的结构。

    解析/校验失败不抛异常：不合格条目被丢弃并 log.warn，调用方拿到的始终是列表。
    """
    if isinstance(raw, dict):
        entries = raw.get("signals")
    else:
        entries = raw
    if not isinstance(entries, list):
        return []
    items = items or []
    candidates, seen_ids = [], set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        title = _text(entry.get("title"))
        pillar = _text(entry.get("pillar"))
        if not title or not pillar:
            continue
        sid = signal_id(pillar, title)
        if sid in seen_ids:  # 同一期里同 id 重复出现只留第一条
            continue
        seen_ids.add(sid)
        candidates.append({
            "id": sid,
            "title": title,
            "pillar": pillar,
            "phenomenon": _text(entry.get("phenomenon")),
            "why": _text(entry.get("why")),
            "watch": _text(entry.get("watch")),
            "watch_rule": _rule(entry.get("watch_rule")),
            "evidence": _evidence(entry.get("evidence"), items),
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


def merge_day(ledger, day, signals):
    """把某一天的 signals 合并进台账，返回新台账（不改入参，幂等）。

    同 id 合并：last_seen 前进则 days_seen+1，同日重跑不变；evidence 去重追加；
    phenomenon / why / watch 取新（新值为空则保留旧值）；watch_rule 新值非空才覆盖；
    first_seen / status / question_slug / closed_reason 保持不动。新 id 追加为
    status=open，first_seen=last_seen=day，days_seen=1。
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
        sid = sig.get("id")
        if not sid:
            continue
        row = by_id.get(sid)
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
    return out


def load_ledger(path):
    """读台账；读不到或损坏当空账（台账是纯代码产物，不能阻断简报）。"""
    data = jsonio.load_json(path, None)
    if not isinstance(data, dict) or not isinstance(data.get("signals"), list):
        return {"version": LEDGER_VERSION, "signals": []}
    return data


def save_ledger(path, ledger):
    jsonio.dump_json(path, ledger, indent=1)
