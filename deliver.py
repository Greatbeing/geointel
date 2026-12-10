#!/usr/bin/env python3
"""deliver.py — 把最新的 geointel 决策 memo 变成一条可直接发聊天的消息。

只读：不改流水线、不调 LLM、不写数据库。只推决策 memo，不推 digest。
输出完整备忘录正文（```json 结构块与 ## 1–9 各节都在）——旧版只摘了
决策核心/情景/触发条件/建议的摘要，丢了 §5 选项评估、§7 反面证据与
证伪条件、§9 历史周期代价对照。
用法：
    python3 deliver.py                                              # 最新 memo；今天新出的才输出
    python3 deliver.py --memo out/decisions/2026-11-21-chips-export-control.md
    python3 deliver.py --date 2026-11-21                            # 假装今天是某天（测新鲜度用）
"""
import argparse
import os
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import memo as memo_mod  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
DECISIONS_DIR = os.path.join(ROOT, "out", "decisions")
CST = timezone(timedelta(hours=8))  # 北京时间


def today_cst():
    return datetime.now(CST).date()


def format_memo(m):
    """输出完整备忘录：标题行 + 正文全文（含 ```json 结构块与 ## 1–9 各节）。"""
    return f"📰 geointel 决策 memo · {m['memo_date']}\n\n{m['body'].strip()}"


def main(argv=None):
    ap = argparse.ArgumentParser(description="输出最新决策 memo 的全文")
    ap.add_argument("--memo", help="指定 memo 文件（默认取最新）")
    ap.add_argument("--date", help="假装今天是 YYYY-MM-DD（测新鲜度用）")
    args = ap.parse_args(argv)
    path = args.memo or memo_mod.latest_memo(DECISIONS_DIR)
    if not path:
        print("geointel 今日暂无新决策 memo（out/decisions 下没有 memo）。")
        return 0
    m = memo_mod.load_memo(path)
    today = date.fromisoformat(args.date) if args.date else today_cst()
    if m["memo_date"] != today.isoformat():
        age = (today - date.fromisoformat(m["memo_date"])).days if m["memo_date"] else "?"
        q = m["data"].get("question") or m["frontmatter"].get("question", "")
        print(f"geointel 今日暂无新决策 memo。最新：{m['memo_date']}《{q}》（{age} 天前）。")
        return 0
    print(format_memo(m))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
