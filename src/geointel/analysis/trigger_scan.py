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
能解决的。所以本模块的定位是：**候选召回**，不是判定。

## 三种口径的实测权衡（语料 2365 条 / 60 天 / 202 个触发器）

    A 全部要求双词共现       消费率  8.5%  已触发 20  精度 ≈20%
    B 全部命任一即算         消费率 48.2%  已触发 55  精度 ≈ 8%
    C 按词结构自适应（当前）  消费率 40.0%  已触发 43  精度 ≈28%

（精度 = 随机抽 25 条证据，人工判断「材料主题与触发器领域是否一致」）

C 在两个维度都优于 A 和 B，所以留 C。

**但「精度」这个数本身测不准。** 它是随机抽 30 条证据、用「材料主题与
触发器领域是否一致」这个粗糙代理判出来的，噪声约 ±10 个百分点。
试过再加一层「主题锚词」过滤，测出来从 27% 掉到 10%——但两组数字的
差异完全落在噪声里，无法据此下结论。**所以不要基于这个数做优化决策**，
它只能告诉你「大约四分之三的命中不切题」这个量级。

典型误匹配（这些是确定的，来自逐条人工抽查）：

    触发器「中国央行下调 LPR（宽货币）」
    材料  「Nutribullet blenders recalled」        ← cut + 召回事故
    触发器「日央行声明出现加息表述」
    材料  「ECB at risk of a third rate hike」     ← 把 ECB 当成 BOJ

**所以它的正确用法是给人看的候选清单，不是自动判定。** 任何把它当
「已触发 43 个判断，请据此行动」来用的做法都是错的。

## 已修掉的三个判定 bug（都是实测暴露的）

1. `inflation` 在有效命中为 0 时返回 raw_count，把「从未触发」报成
   「放大 N 倍」。14 个告警里 9 个是这种误报。
2. 背景词判定会把**唯一有命中**的词降掉，substance 变空、命中归零。
   现在要求降完必须还剩至少一个有命中的词。
3. 背景词用固定百分比阈值，在小样本上失效（8 条材料里出现 4 次 = 50%）。
   改成和「本语料里词的平均出现率」比，判据与语料规模无关。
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

# 多维合取型触发器需要几个不同的实质词同时出现。
# 1 = 会虚高（chips t4：339 条里 337 条只提了 China）
# 2 = 实测精度约 1/3，仍然不高，但避免了荒谬的假阳性
MIN_COOCCURRENCE = 2

# 同义词平铺型触发器：词是「同一件事的不同说法」，命中任一即可。
# 判定方法：实测共现率低于这个数，就认为是同义词而非不同方面。
#
# 为什么必须分开：触发器的 keywords 有截然不同的两种结构——
#   合取型 ['rare earth','export restrictions','China']  → 要共现
#   平铺型 ['协议','达成','签署','agreement','deal']      → 命中即成立
# 对平铺型强制双词共现，等于要求「同时出现两个不同的说法」，结构上不可能。
# 实测这条错误的代价：41 个触发器被误报成「从未触发」。
SYNONYM_COOCCURRENCE_RATIO = 0.15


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
        """原始命中被放大了多少倍。发现「关键词形同虚设」的触发器。

        **有效命中为 0 时返回 1.0，不是 raw_count。** 踩过这个坑：
        原来写成 `raw / count if count else float(raw)`，于是「Ukraine=30、
        有效命中 0」报成「放大 30×」——但一个**从没命中过**的触发器
        不是「关键词太泛」，是「从未触发」。两件事的处置完全相反：
        前者该改词，后者该问是不是这条支线根本没走到。

        放大倍数的定义域是「命中了，但命中的大部分是噪声」，
        count=0 落不到这个定义域里。
        """
        if self.count <= 0:
            return 1.0
        return self.raw_count / self.count

    @property
    def never_fires(self) -> bool:
        """有原始命中，但经过共现口径后一条都不剩。

        这才是「关键词太泛」——词确实匹配上了，但匹配到的全是噪声。
        和「原始命中也是 0」的「从没触发」要分开看：
        后者往往是这条支线本来就没发生，不是词写错了。
        """
        return self.count == 0 and self.raw_count > 0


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


def _looks_synonymous(masks: dict[str, int], substance: list[str]) -> bool:
    """这批词是「同一件事的不同说法」还是「同一件事的不同方面」？

    判据：把每对词的命中集合求交，看平均重叠率。
    同义词几乎不同时出现（说"协议"的句子不会同时说"达成"），
    而「稀土」和「出口限制」这类不同方面则会共现。

    这是**实测**出来的判定，不是维护一张同义词表——换一批语料、
    换一种语言，判据自己跟着变。
    """
    live = [k for k in substance if masks[k]]
    # 只有一个词有命中时这是**真歧义**：无法区分「同义词里只剩一个在用」
    # 还是「合取型只命中了一个方面」。两种解释的结论完全相反。
    #
    # 选了保守一边（判成合取、不降 need），因为错判成同义词会重现
    # 「提到中国就算稀土管制落地」的 20 倍虚高。代价是这类触发器
    # 会显得「从未触发」——所以 scan 之外由 lint 把它标出来给人看
    # （ambiguous-keyword-set），不能静默猜。
    if len(live) < 2:
        return False
    overlaps = 0.0
    pairs = 0
    for i, a in enumerate(live):
        for b in live[i + 1 :]:
            both = (masks[a] & masks[b]).bit_count()
            smaller = min(masks[a].bit_count(), masks[b].bit_count())
            if smaller:
                overlaps += both / smaller
                pairs += 1
    return pairs > 0 and (overlaps / pairs) < SYNONYM_COOCCURRENCE_RATIO


def _split_background(
    keywords: list[str], df: dict[str, int], n: int, ratio: float
) -> tuple[list[str], set[str]]:
    """分出「实质词」和「背景词」。

    背景词 = 铺满语料、描述主题而非事件的词。三条护栏，都是被实测逼出来的：

    1. **绝对下限**：只出现一两次的词不可能「铺满语料」。
    2. **相对判据**：除了「占全语料 ratio 以上」，还要「明显高于这份语料里
       词的平均出现率」。小样本上光看比例会失效——8 条材料里出现 4 次
       就是 50%，但那只说明这 8 条都在讲这件事，不说明它是背景噪声。
    3. **最多降一半**，且降完必须还剩至少一个真有命中的词——否则
       唯一携带信息的词会被降掉，substance 变空、命中直接归零。
    """
    if len(keywords) < 2:
        return list(keywords), set()

    live_counts = [df.get(k, 0) for k in keywords if df.get(k, 0) > 0]
    if not live_counts:
        return list(keywords), set()
    # 这份语料里「一个词平均出现多少次」——用它当基准，判据就与语料规模无关
    baseline = max(sum(live_counts) / len(live_counts), 2.0)

    ranked = sorted(keywords, key=lambda k: -df.get(k, 0))
    budget = len(keywords) // 2
    nonzero = sum(1 for k in keywords if df.get(k, 0) > 0)

    bg: set[str] = set()
    for k in ranked:
        if len(bg) >= budget:
            break
        c = df.get(k, 0)
        if c < 2 or c / n <= ratio:
            continue
        if c < baseline * 1.5:
            continue  # 不比别的词更普遍，就不是背景词
        if c > 0 and nonzero <= len(bg) + 1:
            break  # 最后一个有命中的词，不能降
        bg.add(k)
    return [k for k in keywords if k not in bg], bg


def scan(  # noqa: PLR0917
    triggers: list[Trigger],
    items: list[Item],
    evidence_limit: int = 3,
    background_ratio: float = BACKGROUND_RATIO,
    min_cooccurrence: int = MIN_COOCCURRENCE,
    adapt_synonyms: bool = True,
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
        # 平铺型降为 1：词之间共现率极低说明它们是同义词，命任一个就够。
        if adapt_synonyms and need > 1 and _looks_synonymous(masks, substance):
            need = 1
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
