"""知识库（KB）：机构 / 指标 / 术语三类词条，带来源校验与增量合并。

移植自 v1 `kb.py` 的核心纪律——**正确比全面重要**：

1. 模型只负责「从给定材料里抽取事实」，每条事实必须引用材料 ID。
2. **代码校验，不靠模型**：引用的 ID 必须存在；事实里的每个数字/日期必须出现在被引用原文里。
   不通过的事实直接丢弃；一条事实都不剩的词条不入库。
3. 备忘录是模型写的，**不能当事实出处**（只接受 `item:` 前缀）。
4. 已有词条只做增量合并，每次修改写 `kb_revisions`；涉及数值或改动过大标记「待复核」。

模块划分（各自可单测）：
- `kb.py`（本文件）：数据模型 + 校验（纯函数，零 LLM、零 IO）
- `kb_store.py`：存储、增量合并、复核状态
- `kb_draft.py`：LLM 起草，产出交给校验层否决
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from geointel.core.utils import sha1, slugify_cjk

KINDS: dict[str, str] = {"org": "机构", "indicator": "指标", "term": "术语"}
MAX_NEW_PER_DAY = 10
REVIEW_CHANGE_RATIO = 0.5

# 数字按「独立记号」切分后再按数值比较，而不是裸子串匹配。
# v1 用子串匹配，有两个实测缺陷（见 tools/diff_v1_v2.py 的 kb.verify_fact 用例）：
#   1. 假阳性：事实写「降息 50bp」，原文只有「3.50%」——子串能匹配上，错的被放进知识库。
#   2. 假阴性：事实写「3.5%」，原文写「3.50%」——同一数值被判不通过，对的被丢掉。
# 现在：两边都抽成数值集合再比对，两个问题一起修掉。
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_WS_RE = re.compile(r"\s+")


def number_values(text: str) -> set[float]:
    """把文本里的数字抽成规范数值集合（3.50 与 3.5 视为同一个）。"""
    vals: set[float] = set()
    for raw in _NUM_RE.findall(text or ""):
        try:
            vals.add(round(float(raw), 6))
        except ValueError:
            continue
    return vals


# ---------------------------------------------------------------- 数据模型
@dataclass
class Fact:
    text: str
    src: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"text": self.text, "src": list(self.src)}


@dataclass
class Entry:
    slug: str
    kind: str
    title: str
    aliases: list[str] = field(default_factory=list)
    points: list[str] = field(default_factory=list)
    facts: list[Fact] = field(default_factory=list)
    fields: dict[str, str] = field(default_factory=dict)
    related: list[str] = field(default_factory=list)
    status: str = "ok"
    created: str = ""
    updated: str = ""

    @property
    def kind_zh(self) -> str:
        return KINDS.get(self.kind, self.kind)

    def to_row(self) -> tuple[Any, ...]:
        import json

        return (
            self.slug,
            self.kind,
            self.title,
            json.dumps(self.aliases, ensure_ascii=False),
            json.dumps(self.points, ensure_ascii=False),
            json.dumps([f.to_dict() for f in self.facts], ensure_ascii=False),
            json.dumps(self.fields, ensure_ascii=False),
            json.dumps(self.related, ensure_ascii=False),
            self.status,
        )

    @classmethod
    def from_row(cls, row: tuple[Any, ...]) -> Entry:
        import json

        return cls(
            slug=row[0],
            kind=row[1],
            title=row[2],
            aliases=json.loads(row[3] or "[]"),
            points=json.loads(row[4] or "[]"),
            facts=[Fact(**f) for f in json.loads(row[5] or "[]")],
            fields=json.loads(row[6] or "{}"),
            related=json.loads(row[7] or "[]"),
            status=row[8] or "ok",
            created=row[9] if len(row) > 9 else "",
            updated=row[10] if len(row) > 10 else "",
        )

    def to_dict_like(self) -> dict[str, Any]:
        """API 序列化（不含 created/updated 之外的内部字段）。"""
        return {
            "slug": self.slug,
            "kind": self.kind,
            "kind_zh": self.kind_zh,
            "title": self.title,
            "aliases": self.aliases,
            "points": self.points,
            "fields": self.fields,
            "related": self.related,
            "status": self.status,
            "facts": [{"text": f.text, "src": f.src} for f in self.facts],
            "created": self.created,
            "updated": self.updated,
        }

    def signature(self) -> str:
        """用于判定「改动过大」的内容指纹。"""
        blob = self.title + "".join(f.text for f in self.facts) + "".join(self.points)
        return sha1(blob)


# ---------------------------------------------------------------- 校验
def normalize(text: str) -> str:
    return _WS_RE.sub(" ", (text or "").lower())


def numbers_in(text: str) -> list[str]:
    return _NUM_RE.findall(text or "")


def verify_fact(fact: dict[str, Any] | Fact, sources: dict[str, str]) -> tuple[bool, str]:
    """纯字符串比对：引用必须存在，且事实里每个数字必须出现在被引用原文里。

    sources: {材料 ID: 原文}。只接受 `item:` 前缀（备忘录不算一手材料）。
    """
    data = fact.to_dict() if isinstance(fact, Fact) else (fact or {})
    text = str(data.get("text", "")).strip()
    src = [str(s).strip() for s in (data.get("src") or []) if isinstance(s, str)]
    # 模型常漏 "item:" 前缀：裸 ID 能对上材料就补全
    src = [("item:" + s) if s not in sources and ("item:" + s) in sources else s for s in src]

    if not text:
        return False, "empty"
    if not src:
        return False, "no source"
    missing = [s for s in src if s not in sources]
    if missing:
        return False, f"unknown source {missing[0]}"
    if any(not s.startswith("item:") for s in src):
        return False, "non-primary source"

    # 数值集合比对（不是裸子串）：假阳性与假阴性都收窄
    allowed = number_values(" ".join(sources[s] for s in src))
    for raw in _NUM_RE.findall(text):
        if len(raw) == 1:  # 单个数字（如「3 个」）误伤太多，跳过
            continue
        try:
            if round(float(raw), 6) not in allowed:
                return False, f"number {raw} not in source"
        except ValueError:
            continue
    return True, ""


def verify_entry(draft: dict[str, Any], sources: dict[str, str]) -> tuple[Entry | None, list[str]]:
    """过滤草稿：丢掉校验不过的事实与要点；一条事实都不剩则整条丢弃。"""
    kind = draft.get("kind")
    title = str(draft.get("title") or "").strip()
    if kind not in KINDS or not title:
        return None, ["bad kind/title"]

    dropped: list[str] = []
    facts: list[Fact] = []
    for raw in draft.get("facts") or []:
        ok, why = verify_fact(raw, sources)
        if ok:
            data = raw.to_dict() if isinstance(raw, Fact) else dict(raw)
            facts.append(Fact(text=str(data["text"]).strip(), src=list(dict.fromkeys(data["src"]))))
        else:
            dropped.append(why)
    if not facts:
        return None, dropped or ["no facts"]

    fact_blob = normalize(" ".join(f.text for f in facts))
    fact_numbers = number_values(fact_blob)

    # 要点与字段只能复述已校验事实里的数字（防二次编造）
    points: list[str] = []
    for raw_point in (draft.get("points") or [])[:3]:
        point = str(raw_point or "").strip()
        if not point:
            continue
        if all(len(n) == 1 or round(float(n), 6) in fact_numbers for n in _NUM_RE.findall(point)):
            points.append(point)
        else:
            dropped.append("point number unverified")

    def _safe_fields(raw_fields: dict[str, Any] | None) -> dict[str, str]:
        out: dict[str, str] = {}
        for k, raw_value in (raw_fields or {}).items():
            value = str(raw_value).strip() if isinstance(raw_value, str) else ""
            if value and all(
                len(n) == 1 or round(float(n), 6) in fact_numbers for n in _NUM_RE.findall(value)
            ):
                out[str(k)] = value
        return out

    status = "ok"
    if kind != "indicator":
        fields: dict[str, str] = {}  # 职能/上级等描述无出处可核，不收
    else:
        fields = _safe_fields(draft.get("fields"))
        status = "review"  # 指标口径来自模型，必须人工复核

    aliases = [
        str(a).strip() for a in draft.get("aliases") or [] if isinstance(a, str) and a.strip()
    ][:8]

    # 标题强制中文：没有中文就用别名里的中文顶上，英文名转别名
    if not _CJK_RE.search(title):
        zh = next((a for a in aliases if _CJK_RE.search(a)), None)
        if zh:
            aliases = [title] + [a for a in aliases if a != zh]
            title = zh

    related = [slugify_cjk(str(r)) for r in draft.get("related") or [] if isinstance(r, str)][:8]

    return Entry(
        slug=slugify_cjk(title),
        kind=kind,
        title=title,
        aliases=aliases,
        points=points,
        facts=facts,
        fields=fields,
        related=related,
        status=status,
    ), dropped
