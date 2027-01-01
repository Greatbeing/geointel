#!/usr/bin/env python3
"""claims.py — 结构化证据层：把条目里的数字断言抽成可复用的 claim。

为什么要它：digest / 决策备忘录 / 周报 / 季报各自把原文重读一遍，
51,931 条里被任何产出用过的只有 3,329 条（6.4%）。抽一次 claim
（数字 + 单位 + 上下文 + 出处），后来者直接查 claim，不用再让模型反复读原文。
这是「一次提炼、四处复用」的第一切片：**只做可代码校验的部分**——
数字与单位从原文照抄，可逐条回查；语义推断不在这一层。

用法：
  python3 claims.py --extract [--days 1]   # 从近 N 天的条目里抽 claim（digest 每日自动调用）
  python3 claims.py --stats                # 看 claim 总量与覆盖
"""
import argparse
import re
import sys
from datetime import datetime, timezone

import store

# 单位：长单位在前，避免被短单位抢先吃掉
_UNITS = (r"(?:%|％|个百分点|个基点|bps|bp|pp|倍|万亿美元|亿美元|万美元|美元|万亿|百万|万|亿|"
          r"千|万桶|万吨|万辆|万人|枚|"
          r"million|billion|trillion|bn|mn|percent|pct)")
_NUM_RE = re.compile(r"(?<![0-9.])(\d+(?:\.\d+)?)\s*(" + _UNITS + r")")


def extract_claims(text):
    """从一段文字里抽 (value, unit, context)。

    去重按 (value, unit, context)；context 是数字前后各 24 字的片段（空白归一）。
    """
    out, seen = [], set()
    for m in _NUM_RE.finditer(text or ""):
        v = float(m.group(1))   # 正则已保证是数字串，无需 try
        unit = m.group(2)
        s = max(0, m.start() - 24)
        e = min(len(text), m.end() + 24)
        ctx = " ".join((text[s:e] or "").split())
        key = (v, unit, ctx)
        if key in seen:
            continue
        seen.add(key)
        out.append((v, unit, ctx))
    return out


def extract_items(items):
    """把 items（dict 列表）里的数字断言写进 claims 表，返回 (新增数, 候选数)。"""
    con = store.connect()
    n = 0
    cand = 0
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        with con:
            for it in items or []:
                text = "%s。%s" % (it.get("title") or "", it.get("summary") or "")
                for v, unit, ctx in extract_claims(text):
                    cand += 1
                    cur = con.execute(
                        "INSERT OR IGNORE INTO claims"
                        "(item_id,value,unit,context,source,published,created)"
                        " VALUES(?,?,?,?,?,?,?)",
                        (it.get("id") or "", v, unit, ctx, it.get("source") or "",
                         (it.get("published") or "")[:10], now))
                    n += max(cur.rowcount or 0, 0)
    finally:
        con.close()
    return n, cand


def for_items(item_ids):
    """按 item_id 批量查 claims：{item_id: [{item_id,value,unit,context}, ...]}。

    只读接口，供 decide 给选中的材料挂证据；未知/空 id 直接跳过，查不到返回 {}。
    同一 item 的 claims 按写入顺序返回；id 去重，分批查询避开 SQLite 变量上限。
    """
    ids, seen = [], set()
    for raw in item_ids or []:
        key = str(raw or "").strip()
        if key and key not in seen:
            seen.add(key)
            ids.append(key)
    if not ids:
        return {}
    con = store.connect()
    try:
        out = {}
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            marks = ",".join("?" for _ in chunk)
            rows = con.execute(
                "SELECT item_id,value,unit,context FROM claims"
                " WHERE item_id IN (%s) ORDER BY id" % marks,
                tuple(chunk)).fetchall()
            for item_id, value, unit, context in rows:
                out.setdefault(item_id, []).append({
                    "item_id": item_id,
                    "value": value,
                    "unit": unit or "",
                    "context": context or "",
                })
        return out
    finally:
        con.close()


def stats():
    """claims 的总量与覆盖（有多少条 item 至少产出一个 claim）。"""
    con = store.connect()
    try:
        row = con.execute("SELECT COUNT(*), COUNT(DISTINCT item_id) FROM claims").fetchone()
        total = con.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        return {"claims": row[0] or 0, "items_with_claims": row[1] or 0, "items": total}
    finally:
        con.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description="geointel 结构化证据层 claims")
    ap.add_argument("--extract", action="store_true", help="从近 days 天的条目抽 claim")
    ap.add_argument("--days", type=int, default=1)
    ap.add_argument("--stats", action="store_true")
    a = ap.parse_args(argv)
    if a.extract:
        raw = store.recent(hours=24 * a.days, limit=None)
        n, cand = extract_items(raw)
        s = stats()
        print("claims: %d 条 item → %d 候选 → 新增 %d；累计 %d（%d 条 item 有 claim / 库内 %d）"
              % (len(raw), cand, n, s["claims"], s["items_with_claims"], s["items"]), flush=True)
        return 0
    if a.stats:
        print(stats())
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
