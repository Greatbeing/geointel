"""触发器扫描：把每一条材料挂到已有判断的触发条件上。

## 要解决的问题

实测数据：4257 条材料入库，只产出 2 篇备忘。线上 46 篇备忘覆盖 13 个问题，
其中单个问题被重写了 7 次。也就是说——

- 材料的认知价值被押在少数几次昂贵的 LLM 长文生成上
- 一篇备忘只用 37 条材料，4257 条要 115 天才被消费一遍
- 同一个问题反复重写，而**新增材料到底有没有推动判断变化**，没人知道

## 为什么这件事能做（零件都已存在）

备忘的 JSON 里已经有 202 个触发器，每个都带
`{id, description, keywords, threshold, type, action}`。
`count` 型的语义就是「滚动窗口内命中条数 ≥ threshold」——
**判定逻辑是备忘自己写好的**，不需要我发明。缺的只是拿 keywords 去数材料。

## 关键词匹配的精度边界（重要，别自欺）

本模块最初用「任一关键词命中即算」，实测得出 60.8% 的材料覆盖率。
抽样一看是假的：`['rare earth','export restrictions','China','retaliation']`
命中 339 条，其中 337 条只是文章里提到了 China。
「提到中国」被算成了「中国发布了稀土出口管制」。

改成「两个不同实质词共现」后：覆盖率 11.2%，触发 30/107。
再抽 10 条人工看，约 1/3 切题。典型错判：

    触发器「中东局势出现明确缓和」
    材料   「Saudi airstrikes cut power in Yemen」     ← 方向完全相反

**关键词匹配判断不了方向、否定和时态。** 这是方法本身的硬限制，不是调参
能解决的。所以本模块的定位是：**候选召回**，不是判定。它把 2365 条材料筛成
30 条值得人看一眼的候选，这个价值是真的；但它永远不能替人下结论。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from geointel.analysis.trigger_lint import suggest_kind
from geointel.core.models import Item

_JSON_FENCE = re.compile(r"```json\s*\n(.*?)```", re.S)

# 某个词在这批材料里的出现比例超过这个数，就当「背景词」——它描述的是
# 语料主题（China / US / tariff），不是某个具体事件发生了。
BACKGROUND_RATIO = 0.10

# 需要几个不同的实质词同时出现才算一次命中。
# 1 = 会虚高（chips t4：339 条里 337 条只提了 China）
# 2 = 实测精度约 1/3，仍然不高，但避免了荒谬的假阳性
MIN_COOCCURRENCE = 2


@dataclass
class Trigger:
    """一条备忘里的触发条件。

    keywords 为空的多半是 value 型（「指数回撤 10%」），系统无法自动判定，
    必须人工读数——这类要显式列出来，不能让它们悄悄装作被覆盖了。
    """

    memo: str
    id: str
    description: str
    keywords: list[str] = field(default_factory=list)
    threshold: int = 1
    kind: str = "count"
    action: str = ""

    @property
    def scannable(self) -> bool:
        return self.kind == "count" and bool(self.keywords)


@dataclass
class TriggerHit:
    trigger: Trigger
    count: int  # 有效命中条数（双词共现）
    threshold: int
    evidence: list[Item] = field(default_factory=list)
    background: list[str] = field(default_factory=list)
    raw_count: int = 0  # 未降权前的命中数，用来看规则抹掉了多少
    matched_ids: set[str] = field(default_factory=set)

    @property
    def fired(self) -> bool:
        return self.threshold > 0 and self.count >= self.threshold

    @property
    def inflation(self) -> float:
        """原始命中被放大了多少倍。用来发现「关键词形同虚设」的触发器。"""
        return self.raw_count / self.count if self.count else float(self.raw_count)


def load_triggers(decisions_dir: Path) -> list[Trigger]:
    """从备忘 Markdown 的 JSON 块里读触发器。

    触发器写在正文末尾的 ```json 块里（情景 + 触发器）。渲染时会把它剥掉
    不展示给读者，但它是机器可读的**判断本体**。
    """
    decisions_dir = Path(decisions_dir)
    if not decisions_dir.is_dir():
        return []

    out: list[Trigger] = []
    for md in sorted(decisions_dir.glob("*.md")):
        m = _JSON_FENCE.search(md.read_text(encoding="utf-8"))
        if not m:
            continue
        try:
            payload = json.loads(m.group(1))
        except ValueError:
            continue
        for t in payload.get("triggers") or []:
            if not isinstance(t, dict):
                continue
            kws = [str(k) for k in (t.get("keywords") or []) if str(k).strip()]
            try:
                threshold = int(t.get("threshold") or 1)
            except (TypeError, ValueError):
                threshold = 1
            # 早先这里默认兜成 "count"，是 28 个「数值判据被标成 count」的来源。
            # 现在按描述推断：含数值判据的是 value，系统本来就不该拿它去数文章。
            kind = str(t.get("type") or "").strip() or suggest_kind(
                str(t.get("description") or ""), bool(kws)
            )
            out.append(
                Trigger(
                    memo=md.stem,
                    id=str(t.get("id") or "?"),
                    description=str(t.get("description") or ""),
                    keywords=kws,
                    threshold=threshold,
                    kind=kind,
                    action=str(t.get("action") or ""),
                )
            )
    return out


def _compile(keywords: list[str]) -> re.Pattern[str] | None:
    """把一组关键词编成一个正则。

    ASCII 词加词边界，否则 "BIS" 会命中 "Guinea-Bissau"、"data" 会命中
    "database"——v1 的 region.py 已经踩过这个坑，用同样的处理。
    CJK 词直接子串匹配。
    """
    ascii_parts: list[str] = []
    cjk_parts: list[str] = []
    for k in keywords:
        kl = (k or "").strip().lower()
        if not kl:
            continue
        (ascii_parts if all(ord(c) < 128 for c in kl) else cjk_parts).append(re.escape(kl))
    alts: list[str] = []
    if ascii_parts:
        alts.append(r"(?<![a-z0-9])(?:" + "|".join(ascii_parts) + r")(?![a-z0-9])")
    if cjk_parts:
        alts.append("(?:" + "|".join(cjk_parts) + ")")
    return re.compile("|".join(alts)) if alts else None


def _blobs(items: list[Item]) -> list[str]:
    """材料文本小写化。整个语料只做一次，供所有触发器复用。"""
    return [((it.title or "") + " " + (it.summary or "")).lower() for it in items]


def _mask(blobs: list[str], keyword: str) -> int:
    """「哪些材料命中了这个词」压成一个整数位掩码。

    逐条 if 判断再 append 是 Python 层的双重循环；位运算交给 C 跑，
    2365 条 × 202 个触发器从 18.5 秒降到 3.3 秒。
    """
    pat = _compile([keyword])
    if pat is None:
        return 0
    out = 0
    for i, b in enumerate(blobs):
        if pat.search(b):
            out |= 1 << i
    return out


def _split_background(
    keywords: list[str], df: dict[str, int], n: int, ratio: float
) -> tuple[list[str], set[str]]:
    """分出「实质词」和「背景词」。

    背景词 = 铺满语料、描述主题而非事件的词。但这条规则有两条护栏，
    都是被测试逼出来的：

    1. **绝对下限**：只出现一两次的词不可能「铺满语料」。语料小的时候
       比例会失真——10 条材料里出现 1 次就是 10%，不该判成背景词。
    2. **最多降一半**：如果所有词都被判成背景词，说明这条规则在这批
       材料上失效了，而不是「这个触发器没有信息量」。此时宁可少降，
       保留最不常见的那几个词去匹配。
    """
    if len(keywords) < 2:
        return list(keywords), set()

    ranked = sorted(keywords, key=lambda k: -df.get(k, 0))
    budget = len(keywords) // 2
    bg: set[str] = set()
    for k in ranked:
        if len(bg) >= budget:
            break
        c = df.get(k, 0)
        if c >= 2 and c / n > ratio:
            bg.add(k)
    return [k for k in keywords if k not in bg], bg


def scan(
    triggers: list[Trigger],
    items: list[Item],
    evidence_limit: int = 3,
    background_ratio: float = BACKGROUND_RATIO,
    min_cooccurrence: int = MIN_COOCCURRENCE,
) -> list[TriggerHit]:
    """数每个触发器命中了多少条材料——只数有效命中。"""
    n = len(items) or 1
    blobs = _blobs(items)
    hits: list[TriggerHit] = []

    for trig in triggers:
        if not trig.scannable:
            hits.append(TriggerHit(trigger=trig, count=0, threshold=trig.threshold))
            continue

        masks = {k: _mask(blobs, k) for k in trig.keywords}
        df = {k: bin(m).count("1") for k, m in masks.items()}
        substance, bg = _split_background(trig.keywords, df, n, background_ratio)

        raw_mask = 0
        for m in masks.values():
            raw_mask |= m

        need = min(min_cooccurrence, len(substance)) if substance else 0
        counts: dict[int, int] = {}
        for k in substance:
            m = masks[k]
            while m:
                low = m & -m
                idx = low.bit_length() - 1
                counts[idx] = counts.get(idx, 0) + 1
                m ^= low

        valid_mask = 0
        for i, c in counts.items():
            if c >= need:
                valid_mask |= 1 << i

        matched = [it for i, it in enumerate(items) if valid_mask >> i & 1]
        hits.append(
            TriggerHit(
                trigger=trig,
                count=len(matched),
                threshold=trig.threshold,
                evidence=matched[:evidence_limit],
                background=sorted(bg),
                raw_count=bin(raw_mask).count("1"),
                matched_ids={it.id for it in matched},
            )
        )
    return hits


def summary(hits: list[TriggerHit], n_items: int) -> dict[str, Any]:
    """一次扫描的体检报告。数字比形容词可靠。"""
    filled: set[str] = set()
    for h in hits:
        filled |= h.matched_ids
    total = n_items or 1
    return {
        "items": n_items,
        "triggers": len(hits),
        "scannable": sum(1 for h in hits if h.trigger.scannable),
        "fired": sum(1 for h in hits if h.fired),
        "unscannable": [
            f"{h.trigger.memo}:{h.trigger.id}" for h in hits if not h.trigger.scannable
        ],
        "consumed_items": len(filled),
        "consumption_rate": round(len(filled) / total, 4),
        # 原始命中 / 有效命中，中位数。数字大说明关键词太泛，
        # 该去改备忘里的 keywords，而不是调扫描器的参数。
        "median_inflation": _median([h.inflation for h in hits if h.trigger.scannable]),
    }


def _median(xs: list[float]) -> float:
    if not xs:
        return 0.0
    s = sorted(xs)
    mid = len(s) // 2
    return round(s[mid] if len(s) % 2 else (s[mid - 1] + s[mid]) / 2, 2)
