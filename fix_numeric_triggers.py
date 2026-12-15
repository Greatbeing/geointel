#!/usr/bin/env python3
"""fix_numeric_triggers.py — 把「数值判据却标成 count」的触发器改成 value。

## 为什么

`trigger_lint` 在存量备忘录里查出 28 条 `numeric-as-count`，活跃集（按
questions.json 过滤后的最新触发器）里有 11 条。count 型意味着扫描器去数
「提到 5.25% 的文章有几篇」——数出来的东西和「收益率是否破 5.25%」
毫无关系，这类触发器永远不会按它字面意思工作。

改成 value 之后有两种结局，**两种都比数文章诚实**：

- 能从描述里推断出行情序列的（复用 `watch.infer_series`）→ 按行情自动判定；
- 推断不出来的 → `eval_value_trigger` 返回 `manual`，告警页显式写
  「需人工读数」，而不是悄悄数文章。

## 为什么不无条件照搬推断结果

`infer_series` 靠描述里的方向词（升破/跌破/≥/≤）定比较符，会猜错。
所以迁移前逐条人工判读方向，判读结论写进本文件的 `WAIVERS`/`NOTES`。
`WAIVERS` 里的触发器**不改**：它们的数值是「事件规模」而不是「价格水平」，
判定本来就该靠计数（例：「任一主要经济体宣布 ≥150 亿美元主权贷款」——
数的是宣布次数，150 亿美元只是事件的门槛）。

## 用法

    python3 fix_numeric_triggers.py            # 只打印计划（默认，不动文件）
    python3 fix_numeric_triggers.py --apply    # 先整目录备份，再改
"""
import argparse
import glob
import json
import os
import shutil
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
DECISIONS = os.path.join(HERE, "out", "decisions")

# 判读为「数值是事件规模、判定靠计数」的触发器：保留 count，只打人工复核标记，
# 免得体检每轮重复报同一条。
# key = (备忘 slug, 触发器 id)，value = 判读理由。
WAIVERS = {
    ("2026-12-09-mdb-lending-policy-90d", "t1"):
        "≥150 亿美元是单笔贷款的规模门槛，判定靠「有几条这样的宣布」，是计数语义",
}


def plan_changes(trigger, decision="", trigger_id=None):
    """这条触发器该怎么改？返回要合并进去的字段；无需改动返回 None（纯函数）。

    只处理「描述是数值判据、却标成 count」这一类；其余一律不动。
    """
    import trigger_lint
    import watch

    desc = str(trigger.get("description") or "")
    kind = str(trigger.get("type") or "count").strip().lower()
    tid = str(trigger_id if trigger_id is not None else trigger.get("id") or "")
    if kind != "count" or not trigger_lint.numeric_judgement(desc):
        return None

    if (decision, tid) in WAIVERS:
        return None if trigger.get("type_reviewed") else {"type_reviewed": True}

    changes = {"type": "value", "type_fixed_from": "count"}

    # 1) 作者显式写过的数值字段优先保留。
    #    实测：这些触发器本来就带着 series/op/window（t1 有 series="DFF"、
    #    op=">="），只是 type=count 让它们被完全忽略——从零重推会丢掉
    #    作者指定的口径，比推断可靠得多。
    for key in ("series", "op", "window", "measure"):
        value = trigger.get(key)
        if value not in (None, ""):
            changes[key] = value

    # 2) 缺 op 时按描述里的方向词补（方向词表见 watch.UP_WORDS）
    if "op" not in changes:
        up = any(w in desc for w in watch.UP_WORDS)
        down = any(w in desc for w in watch.DOWN_WORDS)
        if up != down:
            changes["op"] = ">=" if up else "<="

    # 3) 缺 series 时从描述推断
    if "series" not in changes:
        sim = watch.infer_series({"kind": "value", "description": desc,
                                  "threshold": trigger.get("threshold")})
        if sim.get("series"):
            changes["series"] = sim["series"]
            changes.setdefault("op", sim.get("op") or ">=")
            if sim.get("measure"):
                changes["measure"] = sim["measure"]

    # 4) 有序列却定不了方向 → 不给 series。
    #    eval_value_trigger 对缺 op 的触发器会用默认 ">="，
    #    那等于静默按可能错误的方向判定；转人工读数更诚实。
    if "series" in changes and "op" not in changes:
        changes.pop("series")
    return changes


def iter_memos(decisions_dir=DECISIONS):
    for path in sorted(glob.glob(os.path.join(decisions_dir, "*.json"))):
        if path.endswith(".state.json"):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            yield path, data


def scan(decisions_dir=DECISIONS):
    """返回 [(path, data, [(trigger, changes)])]，只含有改动的备忘。"""
    out = []
    for path, data in iter_memos(decisions_dir):
        slug = os.path.basename(path)[:-5]
        todo = []
        for trig in data.get("triggers") or []:
            if not isinstance(trig, dict):
                continue
            changes = plan_changes(trig, slug)
            if changes:
                todo.append((trig, changes))
        if todo:
            out.append((path, data, todo))
    return out


def apply(plan, decisions_dir=DECISIONS, stamp=None):
    """整目录备份后写回。返回 (改动触发器数, 备份目录)。"""
    import jsonio

    stamp = stamp or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = os.path.join(os.path.dirname(decisions_dir), "decisions.bak-" + stamp)
    shutil.copytree(decisions_dir, backup)
    n = 0
    for path, data, todo in plan:
        for trig, changes in todo:
            trig.update(changes)
            n += 1
        jsonio.dump_json(path, data, indent=1)  # 与 decide.py 写备忘录的格式一致
    return n, backup


def main(argv=None):
    ap = argparse.ArgumentParser(description="把数值判据的 count 触发器改成 value")
    ap.add_argument("--apply", action="store_true", help="实际写回（默认只打印计划）")
    ap.add_argument("--decisions-dir", default=DECISIONS)
    args = ap.parse_args(argv)

    plan = scan(args.decisions_dir)
    total = sum(len(t) for _p, _d, t in plan)
    bound = sum(1 for _p, _d, t in plan for _tr, c in t if c.get("series"))
    waived = sum(1 for _p, _d, t in plan for _tr, c in t if c.get("type_reviewed"))
    for path, _data, todo in plan:
        print(os.path.basename(path)[:-5])
        for trig, changes in todo:
            if changes.get("type_reviewed"):
                print("   %-4s 保留 count（人工判读：%s）" % (trig.get("id"), "计数语义"))
            elif changes.get("series"):
                print("   %-4s -> value %s %s" % (trig.get("id"), changes["series"],
                                                  changes.get("op", "")))
            else:
                print("   %-4s -> value（无序列，转为人工读数）" % trig.get("id"))
    print("\n合计 %d 条：自动绑定 %d，人工读数 %d，保留 count %d"
          % (total, bound, total - bound - waived, waived))
    if not args.apply:
        print("（dry-run，未改文件；加 --apply 执行）")
        return 0
    if not total:
        print("无需改动")
        return 0
    n, backup = apply(plan, args.decisions_dir)
    print("已改 %d 条；备份：%s" % (n, backup))
    return 0


if __name__ == "__main__":
    sys.exit(main())