#!/usr/bin/env python3
"""trigger_lint.py — 触发器写法体检（实现取自 PR #68 analysis/trigger_lint.py）。

## 为什么需要这个模块

触发器是「到期对账」的执行部件：系统靠它判断「材料里出现这件事了吗」。
但触发器是模型写的，模型每次自由发挥，于是写出来的东西常常**没法机械执行**，
而且失败得完全静默——不报错、不告警，只是那条触发器永远不触发。

三类典型失效：

1. **数值判据混进 count 通道**。「UST 10Y 升破 5.25%」被写成 type=count，
   扫描器于是去数「提到 5.25% 的文章有几篇」，数出来的东西和收益率毫无关系。
   这类判据必须 type=value，走行情序列结算（见 forecast.py）。
2. **泛词污染**。`billion`、`B`、`cut` 这类词在语料里到处都是，
   关键词形同虚设，命中数虚高几十倍。
3. **单关键词在共现口径下永不触发**。只有 1 个词时「两个词同时出现」
   在结构上不可能成立——静默失效。

## 两道关

- `lint_trigger()`：**生成时**用，新备忘写完立刻体检
- `lint_triggers()`：**存量**用，把已有备忘全过一遍（`python3 trigger_lint.py`）

## 为什么不在生成时直接拒收

体检报 error 时**不阻断入库**，只记录并打日志。一份 triggers 写得不好、
但正文完整的备忘录，远比因为触发器不合格而丢掉整篇判断有价值。
（PR #68 的教训：schema 把 type 设成必填后，一条备忘因缺字段重试三次、整篇报废。）
"""
import argparse
import glob
import json
import os
import re
import sys
from dataclasses import dataclass, field

HERE = os.path.dirname(os.path.abspath(__file__))

# 描述里出现这些词，说明**本来就是**在数命中条数，不是数值判据。
# 没有这条排除，"关键词命中次数超过阈值"会因为含"超过"被误判成数值型。
_COUNTING = re.compile(r"命中|条数|次数|篇数|≥\s*\d+\s*条|\d+\s*条以上")

# 数值判据的特征：描述里有比较符或数字阈值。这类必须是 type=value。
_NUMERIC = re.compile(
    r"[<>≤≥]"
    r"|\d+(?:\.\d+)?\s*(?:%|bp|bps|倍|万亿|亿美元)"
    r"|升破|跌破|突破|超过|低于|高于|回落至|升至|降至"
)

# 结构性问题用 error（会误导执行），品味问题用 warn。
SEVERITY_ERROR = "error"
SEVERITY_WARN = "warn"


@dataclass
class Finding:
    memo: str
    trigger_id: str
    code: str
    severity: str
    message: str


@dataclass
class LintReport:
    findings: list = field(default_factory=list)

    @property
    def errors(self):
        return [f for f in self.findings if f.severity == SEVERITY_ERROR]

    @property
    def warns(self):
        return [f for f in self.findings if f.severity == SEVERITY_WARN]

    def codes(self):
        out = {}
        for f in self.findings:
            out[f.code] = out.get(f.code, 0) + 1
        return dict(sorted(out.items(), key=lambda kv: -kv[1]))

    def to_dict(self):
        return {
            "errors": len(self.errors),
            "warns": len(self.warns),
            "codes": self.codes(),
            "findings": [{"memo": f.memo, "trigger_id": f.trigger_id,
                          "code": f.code, "severity": f.severity,
                          "message": f.message} for f in self.findings],
        }


def numeric_judgement(description):
    """这个描述是不是**数值**判据（要读行情，不是数新闻）。

    公开出来是因为体检端和生成端必须共用同一个判据：两处各写一份，
    迟早出现「体检说该改成 value、生成端还在写 count」的分裂。
    """
    return bool(_NUMERIC.search(description or "")) and not _COUNTING.search(description or "")


def suggest_kind(description, has_keywords):
    """按描述建议 type。与 lint_trigger 的 V1 用同一个判据，故意复用。"""
    if numeric_judgement(description):
        return "value"
    return "count" if has_keywords else "value"


def lint_trigger(t):
    """体检单个触发器。t 可以是备忘 JSON 里的 dict，也可以是带属性的对象。"""
    if isinstance(t, dict):
        memo = ""
        tid = str(t.get("id") or "?")
        desc = str(t.get("description") or "")
        kws = [str(k) for k in (t.get("keywords") or []) if str(k).strip()]
        # 缺 type 时按描述推断——与扫描器用同一个判据，否则
        # 「体检测的是 count、扫描器当 value 处理」，问题永远报不出来
        kind = str(t.get("type") or "").strip() or suggest_kind(desc, bool(kws))
    else:
        memo = getattr(t, "memo", "")
        tid = t.id
        desc = t.description
        kws = list(t.keywords)
        kind = t.kind

    out = []

    def add(code, severity, msg):
        out.append(Finding(memo, tid, code, severity, msg))

    numeric = numeric_judgement(desc)
    # 人工判读过的（数值其实是事件规模、判定本就靠计数）不再重复报：
    # 体检的作用是把「需要人看一眼的」挑出来，人看过了就该停止。
    reviewed = bool(t.get("type_reviewed")) if isinstance(t, dict) else \
        bool(getattr(t, "type_reviewed", False))

    # V1：数值判据必须是 value 型。标成 count 会让扫描器去数文章条数，
    # 数出来的东西和「收益率是否破 5.25%」毫无关系。
    if numeric and kind != "value" and not reviewed:
        add("numeric-as-count", SEVERITY_ERROR,
            "描述含数值判据但 type=%r；应为 value，系统无法从文本判定" % kind)

    # V2：count 型没有 keywords 就无法执行。要么补词，要么改成 value。
    if kind == "count" and not kws:
        add("count-without-keywords", SEVERITY_ERROR, "count 型没有 keywords，无法执行")

    # V3：单关键词在共现口径下永不触发——静默失效。
    if kind == "count" and len(kws) == 1:
        add("single-keyword-never-fires", SEVERITY_WARN,
            "只有 1 个关键词 %r，共现口径下永远不会命中" % kws[0])

    # V4：过短的 ASCII 词会被词边界之外的语境命中（B 命中 "plan B"）。
    # 只查 count 型：value 型的 keywords 不参与匹配，只是给人读的注释，
    # 对注释提执行层面的错误是误报。
    if kind == "count":
        for k in kws:
            kl = k.strip()
            if len(kl) <= 2 and all(ord(c) < 128 for c in kl):
                add("too-short-keyword", SEVERITY_ERROR,
                    "关键词 %r 太短，几乎必然误命中" % kl)

    return out


def lint_triggers(triggers, inflation_by_key=None):
    """批量体检。inflation_by_key 用 f"{memo}:{id}" 提供实测放大倍数。

    放大倍数是裁泛词最有力的证据：它直接说明「这个触发器的关键词形同虚设」，
    不需要人凭经验判断哪个词太泛。
    """
    rep = LintReport()
    inflation_by_key = inflation_by_key or {}
    for t in triggers:
        for f in lint_trigger(t):
            if not f.memo:
                f.memo = getattr(t, "memo", "")
            rep.findings.append(f)
        key = "%s:%s" % (getattr(t, "memo", ""), getattr(t, "id", "?"))
        infl = inflation_by_key.get(key)
        # 放大 20 倍以上说明关键词基本没在筛选。
        # 注意有效命中为 0 时 inflation 记 1.0（那是「从未触发」，不是「放大」），
        # 两者处置相反，不能混报。
        if infl is not None and infl >= 20:
            memo, _, tid = key.partition(":")
            rep.findings.append(Finding(
                memo, tid, "keyword-inflation", SEVERITY_WARN,
                "实测命中放大 %.0f×：关键词几乎不筛任何东西，需重写" % infl))
    return rep


def scan_dir(decisions_dir=None):
    """把 out/decisions 下所有备忘录的触发器过一遍。返回 (LintReport, 触发器数)。"""
    decisions_dir = decisions_dir or os.path.join(HERE, "out", "decisions")
    rows = []
    total = 0
    for path in sorted(glob.glob(os.path.join(decisions_dir, "*.json"))):
        if path.endswith(".state.json"):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            continue
        name = os.path.basename(path)[:-5]
        for t in (meta.get("triggers") or []):
            if isinstance(t, dict):
                total += 1
                for finding in lint_trigger(t):
                    finding.memo = name
                    rows.append(finding)
    rep = LintReport(findings=rows)
    return rep, total


def _main(argv=None):
    ap = argparse.ArgumentParser(description="体检备忘录里触发器的写法")
    ap.add_argument("--dir", help="备忘录目录（默认 out/decisions）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(argv)

    rep, total = scan_dir(args.dir)
    if args.json:
        payload = rep.to_dict()
        payload["triggers"] = total
        print(json.dumps(payload, ensure_ascii=False, indent=1))
        return 0 if not rep.errors else 1

    print("触发器 %d 个：error %d，warn %d" % (total, len(rep.errors), len(rep.warns)))
    for code, n in rep.codes().items():
        print("  %-26s %d" % (code, n))
    if rep.errors:
        print("\n前 10 条 error：")
        for f in rep.errors[:10]:
            print("  %s:%s [%s] %s" % (f.memo, f.trigger_id, f.code, f.message))
    return 0 if not rep.errors else 1


if __name__ == "__main__":
    sys.exit(_main())