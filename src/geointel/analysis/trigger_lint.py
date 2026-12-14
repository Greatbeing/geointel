"""触发器写法体检：在生成端和执行端各设一道关。

## 为什么需要这个模块

上一轮把 triggers 接上材料流后，发现 107 个可扫触发器里只有 30 个报触发。
逐个看下来，问题不在扫描口径，**在触发器本身的写法**：

1. **95 个触发器无法自动扫**（47%）。核实后的构成：
   68 个 value 型无 keywords、26 个 value 型有 keywords、1 个 count 型无 keywords。
   它们是数值判据——「UST 10Y ≥ 5.25%」「美元指数跌破 120.0」。
   系统读不到实时行情，这类**永远无法自动判定**。
   （初稿这里写成"95 个没有 keywords"，是把"不可扫"当成了"无词"，已核实改正。）
2. **泛词污染**：AIIB 那条带 `billion` 和 `B`，`B` 命中 31 条（"plan B"、"grade B"）；
   美联储那条带 `cut`、`pivot`，于是任何提到降息的文章都算命中。
   实测 chips t4 的原始命中 339 条，有效 1 条——放大 339 倍。
3. **语义方向被压平**：「中东局势出现明确缓和」和「Saudi airstrikes in Yemen」
   在关键词层面是同一件事。这个 linter 抓不到，必须承认。

根因在 `llm/schema.py`：`"triggers": {"type": "array"}`，元素结构零约束。
LLM 每次自由发挥，于是写出来的东西没法机械执行。这里把约束补上。

## 两道关

- `lint_trigger()` 在**生成时**用：新备忘不合规就别入库
- `lint_triggers()` 在**存量上**用：把已有的 202 个全过一遍

恶词不靠人工词表，靠**实测放大倍数**反推：一个词如果在语料里到处都是，
它就不是判据。这比维护一张「泛词黑名单」可维护得多。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# 描述里出现这些词，说明**本来就是**在数命中条数，不是数值判据。
# 没有这条排除，"关键词命中次数超过阈值" 会因为含"超过"被误判成数值型——
# 实测 36 个 numeric-as-count 里有相当一部分是这种误报。
_COUNTING = re.compile(r"命中|条数|次数|篇数|≥\s*\d+\s*条|\d+\s*条以上")

# 数值判据的特征：描述里有比较符或数字阈值。
# 这类触发器必须 type="value"，不能混进 count。
_NUMERIC = re.compile(
    r"[<>≤≥]"
    r"|\d+(?:\.\d+)?\s*(?:%|bp|bps|倍|万亿|亿美元)"
    r"|升破|跌破|突破|超过|低于|高于|回落至|升至|降至"
)

# 结构性问题用 error（会误导执行），品味问题用 warning。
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
    findings: list[Finding] = field(default_factory=list)
    bad_keywords: list[str] = field(default_factory=list)

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == SEVERITY_ERROR]

    @property
    def warns(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == SEVERITY_WARN]

    def codes(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for f in self.findings:
            out[f.code] = out.get(f.code, 0) + 1
        return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def numeric_judgement(description: str) -> bool:
    """这个描述是不是**数值**判据（要读行情，不是数新闻）。

    公开出来是因为订正脚本、生成端、体检查都要用同一个判据。
    三处各写一份的话，迟早出现「体检说该改、脚本没改」的分裂。
    """
    return bool(_NUMERIC.search(description or "")) and not _COUNTING.search(description or "")


def lint_trigger(t: Any) -> list[Finding]:
    """体检单个触发器。t 可以是 Trigger，也可以是备忘 JSON 里的原始 dict。

    只看这一条自身能不能被机械执行，不需要语料——所以可以在生成时就拦下。
    """
    if isinstance(t, dict):
        memo = ""
        tid = str(t.get("id") or "?")
        desc = str(t.get("description") or "")
        kws = [str(k) for k in (t.get("keywords") or []) if str(k).strip()]
        # 缺 type 时按描述推断，**和 load_triggers 用同一个判据**。
        # 早先这里默认 count，而扫描器那边用 suggest_kind 推断——
        # 体检测的是 count，扫描器当 value 处理，问题就永远报不出来。
        kind = str(t.get("type") or "").strip() or suggest_kind(desc, bool(kws))
    else:
        memo = getattr(t, "memo", "")
        tid = t.id
        desc = t.description
        kws = list(t.keywords)
        kind = t.kind

    out: list[Finding] = []

    def add(code: str, severity: str, msg: str) -> None:
        out.append(Finding(memo, tid, code, severity, msg))

    numeric = numeric_judgement(desc)

    # V1：数值判据必须是 value 型。标成 count 会让扫描器拿关键词去数文章，
    # 数出来的东西和「收益率是否破 5.25%」毫无关系。
    if numeric and kind != "value":
        add(
            "numeric-as-count",
            SEVERITY_ERROR,
            f"描述含数值判据但 type={kind!r}；应为 value，系统无法从文本判定",
        )

    # V2：count 型没有 keywords 就无法执行。要么补词，要么改成 value。
    if kind == "count" and not kws:
        add("count-without-keywords", SEVERITY_ERROR, "count 型没有 keywords，无法执行")

    # V3：单关键词在双词共现口径下永远不触发——这是静默失效。
    if kind == "count" and len(kws) == 1:
        add(
            "single-keyword-never-fires",
            SEVERITY_WARN,
            f"只有 1 个关键词 {kws[0]!r}，双词共现口径下永远不会命中",
        )

    # V4：单字母/过短的 ASCII 词会被词边界之外的语境命中（B 命中 "plan B"）。
    #
    # 只查 count 型。value 型的 keywords 根本不参与匹配（见 trigger_scan.scannable），
    # 它们只是给人读的注释——对注释提执行层面的错误是误报。
    # 订正脚本把 28 个数值判据改成 value 后，这里报了 6 个「5% 太短」「B 太短」，
    # 全部是这种误报。
    if kind == "count":
        for k in kws:
            kl = k.strip()
            if len(kl) <= 2 and all(ord(c) < 128 for c in kl):
                add("too-short-keyword", SEVERITY_ERROR, f"关键词 {kl!r} 太短，几乎必然误命中")

    return out


def lint_triggers(
    triggers: list[Any], inflation_by_key: dict[str, float] | None = None
) -> LintReport:
    """批量体检。inflation_by_key 用 f"{memo}:{id}" 提供实测放大倍数。

    放大倍数是最有力的证据来源：它直接说明「这个触发器的关键词形同虚设」，
    不需要任何人凭经验判断哪个词太泛。
    """
    rep = LintReport()
    inflation_by_key = inflation_by_key or {}
    for t in triggers:
        rep.findings.extend(lint_trigger(t))
        key = f"{getattr(t, 'memo', '')}:{getattr(t, 'id', '?')}"
        infl = inflation_by_key.get(key)
        # 实测口径：原始命中被有效命中放大 20 倍以上，说明关键词基本没在筛选。
        # 注意 inflation 在有效命中为 0 时返回 1.0——那种情况是「从未触发」，
        # 不是「放大」，两者的处置完全相反，不能混报。
        if infl is not None and infl >= 20:
            rep.findings.append(
                Finding(
                    memo=key.split(":", maxsplit=1)[0],
                    trigger_id=(key.split(":", maxsplit=1) + ["?"])[1],
                    code="keyword-inflation",
                    severity=SEVERITY_WARN,
                    message=f"实测命中放大 {infl:.0f}×：关键词几乎不筛任何东西，需重写",
                )
            )
    return rep


def suggest_kind(description: str, has_keywords: bool) -> str:
    """给生成端用：按描述自动建议 type，省得 LLM 每次都猜。

    这条规则和 lint_trigger 的 V1 是同一个判据，故意复用——
    检查器和建议器用两套逻辑，迟早会互相打架。
    """
    if numeric_judgement(description):
        return "value"
    return "count" if has_keywords else "value"
