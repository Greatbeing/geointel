#!/usr/bin/env python3
"""fix_numeric_triggers.py — 把「数值判据却标成 count」的触发器改成 value。

## 为什么需要它

`trigger_lint` 在存量备忘录里查出 28 条 `numeric-as-count`，活跃集里有 11 条。
count 型意味着扫描器去数「提到 5.25% 的文章有几篇」——数出来的东西和
「收益率是否破 5.25%」毫无关系，这类触发器永远不会按字面意思工作。

## 第一版为什么是错的（重要）

第一版只做两件事：`type: count → value` + 复用 `watch.infer_series` 绑序列。
在真实数据上一跑就产出 **4 条假告警**：

    美元/日元升破 165.0     → 观测值 161.33（USDJPY >= 3）  ← 3 是文章条数
    10年期美债突破 5.00%    → 观测值 4.88（DGS10 >= 3）    ← 同上
    联邦基金利率上限 4.0% 以下 → 4.14 >= 4 → 触发          ← 方向反了

根因：count 型的 `threshold` 是**文章条数**，价位只写在描述文字里。
直接翻转类型，`eval_value_trigger` 就拿行情值去比文章条数。

## 现在怎么做（三步，缺一不可）

1. **从描述里解析价位**（`extract_level`）：带 `%` 或无单位的数字才算价位；
   `bp`/`日`/`天`/`条`/`篇` 等是变动幅度或持续性要求，跳过。
   解析出的价位写进 `threshold`，原来的条数阈值存进 `count_threshold`。
2. **方向与序列**：备忘录里显式写过的 `series`/`op` 优先；缺的按方向词
   （`watch.UP_WORDS`）与 `infer_series` 补。
3. **硬守卫**：转换后立刻用当前行情试算一次，**只要 fired 就不转换**。
   一条历史触发器不该在迁移当天就报警——要么价位解析错了，要么这个条件
   早已成立，两种情况都该由人看一眼，而不是自动上架。

三步任一不满足就转「人工读数」（`type: value` 但不给 series/op），
这在告警页上会显式写「需人工读数」，比数文章诚实。

## 用法

    python3 fix_numeric_triggers.py            # 只打印计划（默认，不动文件）
    python3 fix_numeric_triggers.py --apply    # 先整目录备份，再改
"""
import argparse
import glob
import json
import os
import re
import shutil
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
DECISIONS = os.path.join(HERE, "out", "decisions")

# 判读为「数值是事件规模、判定靠计数」的触发器：保留 count，只打人工复核标记。
# key = (备忘 slug, 触发器 id)，value = 判读理由。
WAIVERS = {
    ("2026-12-09-mdb-lending-policy-90d", "t1"):
        "≥150 亿美元是单笔贷款的规模门槛，判定靠「有几条这样的宣布」，是计数语义",
}

# 数字 + 可选单位。单位决定它是不是价位：
#   bp/bps 是变动幅度（"扩大 30bp"）、日/天/条/篇/次/周/月/年 是持续性或计数要求，
#   都不是价位；只有 % 和无单位才算。
# 两侧都要求不是字母：`2s10s` 这类标识符里的数字不是价位
# （与 translate.tokens_of 同一处理）。
_NUM_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d+(?:\.\d+)?)(?![A-Za-z0-9])\s*"
    r"(%|bps|bp|个交易日|交易日|日|天|条|篇|次|周|月|年|期)?")


def _direction_anchors(desc):
    """方向词在描述里的位置（用来挑「离方向词最近的数字」）。"""
    import watch
    pos = []
    for word in watch.UP_WORDS + watch.DOWN_WORDS:
        if not word:
            continue
        start = desc.find(word)
        while start >= 0:
            pos.append(start)
            start = desc.find(word, start + 1)
    return pos


def extract_level(desc):
    """从描述里取出价位；取不到返回 None。

    多候选时取离方向词最近的那个（「美联储再次加息 25bp，利率上限 4.0% 以下」
    里 25bp 不是价位，4.0% 才是）；没有方向词时取最后一个数字。
    """
    desc = desc or ""
    cands = []
    for m in _NUM_RE.finditer(desc):
        unit = (m.group(2) or "").strip().lower()
        if unit and unit != "%":
            continue  # bp / 日 / 天 / 条 / 期 …… 不是价位
        cands.append((float(m.group(1)), m.start()))
    if not cands:
        return None
    anchors = _direction_anchors(desc)
    if anchors:
        return min(cands, key=lambda c: min(abs(c[1] - a) for a in anchors))[0]
    return cands[-1][0]


def plan_changes(trigger, decision="", trigger_id=None):
    """这条触发器该怎么改？返回要合并进去的字段；无需改动返回 None（纯函数）。

    只有「三步都凑齐」（价位 + 方向 + 序列）才给出 series/op；
    凑不齐就只改 type，让它在告警页上显式变成「需人工读数」。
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
    # 备忘录里显式写过的数值字段先单独拿着：**只有三步凑齐才合并进 changes**。
    # 否则会出现「有 series 但 threshold 仍是文章条数」的触发器——
    # 那正是第一版产出假告警的形态。
    explicit = {}
    for key in ("series", "op", "window", "measure"):
        value = trigger.get(key)
        if value not in (None, ""):
            explicit[key] = value

    level = extract_level(desc)
    if level is None:
        return changes  # 没有价位：转人工读数

    op = explicit.get("op")
    if not op:
        up = any(w in desc for w in watch.UP_WORDS)
        down = any(w in desc for w in watch.DOWN_WORDS)
        if up == down:
            return changes  # 方向不明：转人工读数
        op = ">=" if up else "<="

    series = explicit.get("series")
    measure = explicit.get("measure")
    if not series:
        sim = watch.infer_series({"kind": "value", "description": desc,
                                  "threshold": level})
        series = sim.get("series")
        measure = measure or sim.get("measure")
        if not series:
            return changes  # 绑不上序列：转人工读数

    changes.update(explicit)
    changes["series"] = series
    changes["op"] = op
    if measure:
        changes["measure"] = measure
    changes["count_threshold"] = trigger.get("threshold")  # 原条数阈值备查
    changes["threshold"] = level
    return changes


def _eval_status(trig):
    """用当前行情试算这条触发器。返回 ("fired"|"not-fired"|"no-data"|"stale"|"manual", detail)。"""
    import watch
    try:
        return watch.eval_value_trigger(trig)
    except Exception as exc:  # noqa: BLE001 — 试算失败就当没数据，不阻断迁移
        return "no-data", str(exc)[:120]


def plan_for(trigger, decision="", trigger_id=None, eval_fn=None):
    """带硬守卫的计划：返回 (changes 或 None, 说明)。

    守卫：转换后立刻 fired 的一律不转。一条历史触发器不该在迁移当天就报警——
    要么价位解析错了，要么这个条件早已成立，两种情况都该人看一眼。
    """
    eval_fn = eval_fn or _eval_status
    changes = plan_changes(trigger, decision, trigger_id)
    if not changes or "series" not in changes:
        return changes, ""
    status, detail = eval_fn(dict(changes, kind="value",
                                  description=str(trigger.get("description") or "")))
    if status == "fired":
        return None, "转换后会立刻触发（%s），需人工确认" % str(detail)[:60]
    if status == "stale":
        return None, "序列数据已过期（%s），先补数据" % str(detail)[:50]
    return changes, ""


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


def scan(decisions_dir=DECISIONS, eval_fn=None):
    """返回 [(path, data, [(trigger, changes, note)])]，只含有改动的备忘。"""
    out = []
    for path, data in iter_memos(decisions_dir):
        slug = os.path.basename(path)[:-5]
        todo = []
        for trig in data.get("triggers") or []:
            if not isinstance(trig, dict):
                continue
            changes, note = plan_for(trig, slug, eval_fn=eval_fn)
            if changes or note:
                todo.append((trig, changes, note))
        if todo:
            out.append((path, data, todo))
    return out


def apply(plan, decisions_dir=DECISIONS, stamp=None, backup_root=None):
    """整目录备份后写回。返回 (改动触发器数, 备份目录)。

    备份默认落在 `data/`（gitignore、不随发布推上去），**不要放 out/**：
    publish.sh 会把整个 out/ 同步到 artifacts 分支，两次备份就让仓库多 2.8MB。
    """
    import jsonio

    stamp = stamp or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    root = backup_root or os.path.join(HERE, "data")
    os.makedirs(root, exist_ok=True)
    backup = os.path.join(root, "decisions.bak-" + stamp)
    shutil.copytree(decisions_dir, backup)
    n = 0
    for path, data, todo in plan:
        for trig, changes, _note in todo:
            if not changes:
                continue
            trig.update(changes)
            n += 1
        if any(c for _t, c, _n in todo):
            jsonio.dump_json(path, data, indent=1)  # 与 decide.py 写备忘录的格式一致
    return n, backup


def main(argv=None):
    ap = argparse.ArgumentParser(description="把数值判据的 count 触发器改成 value")
    ap.add_argument("--apply", action="store_true", help="实际写回（默认只打印计划）")
    ap.add_argument("--decisions-dir", default=DECISIONS)
    args = ap.parse_args(argv)

    plan = scan(args.decisions_dir)
    auto = manual = waived = blocked = 0
    for path, _data, todo in plan:
        print(os.path.basename(path)[:-5])
        for trig, changes, note in todo:
            if note:
                blocked += 1
                print("   %-4s 跳过：%s" % (trig.get("id"), note))
            elif changes and changes.get("type_reviewed"):
                waived += 1
                print("   %-4s 保留 count（人工判读：计数语义）" % trig.get("id"))
            elif changes and changes.get("series"):
                auto += 1
                print("   %-4s -> value %s %s %g" % (trig.get("id"), changes["series"],
                                                     changes.get("op", ""), changes["threshold"]))
            elif changes:
                manual += 1
                print("   %-4s -> value（无序列/无价位，转为人工读数）" % trig.get("id"))
    print("\n合计：自动绑定 %d，转人工读数 %d，保留 count %d，守卫拦下 %d"
          % (auto, manual, waived, blocked))
    if not args.apply:
        print("（dry-run，未改文件；加 --apply 执行）")
        return 0
    n, backup = apply(plan, args.decisions_dir)
    print("已改 %d 条；备份：%s" % (n, backup))
    return 0


if __name__ == "__main__":
    sys.exit(main())