#!/usr/bin/env python3
"""settle.py — 叙事命题一键复核 CLI（把复核登记从 10-15 分钟压到 1-2 分钟）。

score.py --outcome 已经是登记入口，但它有三个摩擦：
  1) 要人从 60+ 份待复盘里自己找出到期的那几份；
  2) 要人自己记住情景名（打错一个字就 ValueError）；
  3) 登记完没有即时反馈「还剩几份、累计 Brier 变成多少」。

本模块做的事：
  list_due()      —— 从 scores.jsonl 找「review_date ≤ 今天 且 outcome 为空」的行；
  interactive()   —— 逐份展示情景与材料摘要，选编号即登记（复用 record_outcome，
                     传的是从情景列表里抄的原文，杜绝拼写错误）；
  confirm(stem, choice) —— 非交互单条登记，供脚本 / cron 用。

用法：
  python3 settle.py                    # 列出到期待复核，不登记
  python3 settle.py --interactive      # 逐份确认（默认走这一步，见下）
  python3 settle.py --confirm <stem> --choice 2      # 选第 2 个情景
  python3 settle.py --confirm <stem> --choice none   # 实际走向不在情景里
  python3 settle.py --confirm <stem> --choice 0      # 「今天不判，下次再来看」

不调 LLM、不写 store，只写 scores.jsonl（与 score.py 完全同一格式）。
"""
import argparse
import json
import os
import sys
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import log  # noqa: E402
import memo as memo_mod  # noqa: E402
import score  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
DECISIONS_DIR = os.path.join(ROOT, "out", "decisions")
SCORES_PATH = os.path.join(ROOT, "scores.jsonl")


def _today():
    return date.fromisoformat(datetime.now().date().isoformat())


def _parse_iso(s):
    if not s:
        return None
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        log.debug("settle.bad_date", value=str(s)[:20])
        return None


def list_due(scores_path=None, today=None):
    if scores_path is None:
        scores_path = SCORES_PATH
    """review_date ≤ today 且 outcome 为空的行，按到期日升序。"""
    today = today or _today()
    rows = score._read_scores(scores_path)
    due = []
    for row in rows:
        if row.get("outcome"):
            continue
        rd = _parse_iso(row.get("review_date"))
        if rd is None:
            continue  # 没有 review_date 的行（老数据）不进队列，避免假到期
        if rd <= today:
            due.append(row)
    due.sort(key=lambda r: str(r.get("review_date") or ""))
    return due


def _memo_path_for(row, decisions_dir=DECISIONS_DIR):
    stem = row.get("memo") or ""
    for ext in (".json", ".md"):
        p = os.path.join(decisions_dir, stem + ext)
        if os.path.exists(p):
            return p
    return None


def _load_memo_for(row, decisions_dir=DECISIONS_DIR):
    p = _memo_path_for(row, decisions_dir)
    if p is None or not p.endswith(".md"):
        return None
    return memo_mod.load_memo(p)


def _display_header(row):
    rd = row.get("review_date")
    stem = row.get("memo")
    q = row.get("question") or ""
    print("=" * 72)
    print(f"memo   : {stem}")
    print(f"复核日 : {rd}（今天 {_today().isoformat()}）")
    if q:
        print(f"问题   : {q[:120]}")


def _display_scenarios(row):
    scen = row.get("scenarios") or []
    if not scen:
        print("（台账行没有情景快照——需要先跑 score.py --backfill-missing）")
        return []
    print(f"情景（{len(scen)} 个，选实际发生的那个）：")
    for i, sc in enumerate(scen, start=1):
        name = sc.get("name") or "?"
        prob = sc.get("prob")
        ptxt = f"{prob}%" if prob is not None else "?%"
        print(f"  [{i}] {ptxt:>5}  {name}")
    print("  [n] 实际走向不在以上情景里（记 coverage failure）")
    print("  [s] 跳过这份，先看下一份")
    return scen


def _materials_hint(m):
    """从 memo 正文里抽「最晚决策点之后」材料提示：只取前 3 条 trigger 的描述。"""
    if not m:
        return []
    trig = (m.get("data") or {}).get("triggers") or []
    hints = []
    for t in trig[:3]:
        desc = (t.get("description") or "").strip()
        if desc:
            hints.append(f"  · {desc[:100]}")
    return hints


def confirm(stem, choice, scores_path=None, decisions_dir=None, force=False):
    if scores_path is None:
        scores_path = SCORES_PATH
    if decisions_dir is None:
        decisions_dir = DECISIONS_DIR
    """非交互登记单条。choice: 'none' 或情景序号（1 起）。

    返回 (ok, outcome_or_error)。
    """
    rows = score._read_scores(scores_path)
    row = None
    for r in rows:
        if r.get("memo") == stem:
            row = r
            break
    if row is None:
        return False, f"scores.jsonl 里找不到 memo：{stem}"
    scen = row.get("scenarios") or []
    if choice == "none":
        occurred = "none"
    else:
        try:
            idx = int(choice)
        except ValueError:
            log.debug("settle.bad_choice", value=choice)
            return False, f"choice 必须是数字（1 起）或 'none'，收到 {choice!r}"
        if idx < 1 or idx > len(scen):
            return False, f"情景序号超界：{idx}（该 memo 有 {len(scen)} 个情景）"
        occurred = scen[idx - 1].get("name")
    m = _load_memo_for(row, decisions_dir)
    if m is None:
        return False, f"找不到 memo 正文（out/decisions/{stem}.md），无法登记"
    try:
        outcome = score.record_outcome(m, occurred, path=scores_path, force=force)
    except ValueError as e:
        log.warn("settle.record_failed", stem=stem, error=str(e)[:200])
        return False, str(e)
    return True, outcome


def _summary_line(scores_path=None):
    if scores_path is None:
        scores_path = SCORES_PATH
    rows = score._read_scores(scores_path)
    done = score.formal_outcomes(rows)          # 演练（early）不计入正式统计
    n_early = len(score.early_outcomes(rows))
    n_done = len(done)
    n_due = len(list_due(scores_path))
    briers = [r["outcome"]["brier"] for r in done
              if r["outcome"].get("brier") is not None]
    avg = sum(briers) / len(briers) if briers else None
    avg_txt = f"{avg:.3f}" if avg is not None else "n/a"
    extra = f"（另有演练 {n_early} 份，不计入）" if n_early else ""
    print(f"\n台账：已复盘 {n_done} 份 · 当前到期待复核 {n_due} 份 · "
          f"累计平均 Brier {avg_txt}{extra}")


def interactive(scores_path=None, decisions_dir=None):
    if scores_path is None:
        scores_path = SCORES_PATH
    if decisions_dir is None:
        decisions_dir = DECISIONS_DIR
    """逐份确认。输入情景序号 / n / s / q。"""
    queue = list_due(scores_path)
    if not queue:
        print("当前没有到期待复核的备忘录。")
        _summary_line(scores_path)
        return
    print(f"共 {len(queue)} 份到期，逐份确认。输入序号选情景，n=不在情景里，"
          f"s=跳过，q=退出。\n")
    for row in queue:
        _display_header(row)
        _display_scenarios(row)
        for h in _materials_hint(_load_memo_for(row, decisions_dir)):
            print(h)
        try:
            raw = input("选择> ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\n退出。")
            return
        if raw in ("q", "quit", "exit"):
            print("退出。")
            break
        if raw in ("s", "skip", ""):
            print("跳过。")
            continue
        choice = "none" if raw in ("n", "none") else raw
        ok, res = confirm(row.get("memo"), choice,
                          scores_path=scores_path, decisions_dir=decisions_dir)
        if ok:
            tag = "（演练，未到复核日，不计入正式统计）" if res.get("early") else ""
            print(f"已登记{tag}：{res.get('occurred')} · Brier {res.get('brier')} · "
                  f"校准分 {res.get('calibration')}")
        else:
            print(f"登记失败：{res}")
    _summary_line(scores_path)


def main(argv=None):
    ap = argparse.ArgumentParser(description="叙事命题一键复核登记")
    ap.add_argument("--confirm", metavar="STEM",
                    help="非交互登记：memo stem（scores.jsonl 的 memo 字段）")
    ap.add_argument("--choice",
                    help="情景序号（1 起）或 none（实际走向不在情景里）")
    ap.add_argument("--interactive", "-i", action="store_true",
                    help="逐份交互确认（默认行为，无参时也只列出到期）")
    ap.add_argument("--list", action="store_true", help="只列出到期待复核")
    ap.add_argument("--force", action="store_true",
                    help="已登记 outcome 时强制改判（旧值追加到 outcome_history）")
    args = ap.parse_args(argv)

    if args.confirm:
        if not args.choice:
            ap.error("--confirm 需要同时给 --choice")
        ok, res = confirm(args.confirm, args.choice, force=args.force)
        if not ok:
            print(f"失败：{res}", file=sys.stderr)
            return 1
        print(f"已登记 {args.confirm}：{json.dumps(res, ensure_ascii=False)}")
        return 0
    if args.interactive:
        interactive()
        return 0
    # 默认：列出到期 + 摘要
    queue = list_due()
    if not queue:
        print("当前没有到期待复核的备忘录。")
    for row in queue:
        print(f"  {row.get('review_date')}  {row.get('memo')}  "
              f"主情景：{(row.get('scenarios') or [{}])[0].get('name', '?')[:60]}")
    _summary_line()
    return 0


if __name__ == "__main__":
    sys.exit(main())
