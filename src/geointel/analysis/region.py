"""10+3 区域透镜：材料筛选规则（v1 `render.amro_material` 的移植）。

配置在 `region_config.py`；本文件只放匹配原语与筛选流程。
规则逐条来自 v1 的踩坑记录，测试把它们钉住，差分工具比对选中结果。
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from geointel.analysis.region_config import (
    CORE_MACRO_TERMS,
    JUNK_TERMS,
    WEAK_MACRO_TERMS,
    LensConfig,
    load_lens,
)
from geointel.core.models import Item

__all__ = [
    "CORE_MACRO_TERMS",
    "JUNK_TERMS",
    "WEAK_MACRO_TERMS",
    "LensConfig",
    "RegionalMaterial",
    "amro_material",
    "country_code_for_item",
    "diversify",
    "hit",
    "is_acceptable",
    "load_lens",
    "region_group",
    "strip_publisher",
]

TITLE_MIN_LEN = 15
PUBLISHER_MAX_WORDS = 6


# ---------------------------------------------------------------- 匹配原语
def hit(text: str, terms: Iterable[str]) -> bool:
    """词项命中：ASCII 词要求词边界（允许复数 s），CJK 词仍用子串。

    裸子串会把 "BIS" 命中到 "Guinea-Bissau"、"data" 命中到 "database"。
    """
    t = (text or "").lower()
    for w in terms:
        wl = w.lower()
        if not wl:
            continue
        if all(ord(ch) < 128 for ch in wl):
            tail = r"s?" if not wl.endswith("s") else ""
            if re.search(r"(?<![a-z0-9])" + re.escape(wl) + tail + r"(?![a-z0-9])", t):
                return True
        elif wl in t:
            return True
    return False


def strip_publisher(title: str) -> str:
    """去掉 Google News 标题尾部的「 - 出版方」，只用于词项匹配。

    出版方名常含宏观词（"Monetary Authority of Singapore"），不剥离的话
    一篇纯礼节新闻也会命中 monetary。只剥最后一段且该段不超过 6 个词。
    """
    title = title or ""
    head, sep, tail = title.rpartition(" - ")
    if not sep or not head.strip() or not tail.strip():
        return title
    if len(tail.split()) > PUBLISHER_MAX_WORDS:
        return title
    return head


def is_acceptable(item: dict[str, Any] | Item) -> bool:
    """标题质量门槛：空标题、纯机构名、模板页、订阅页不进板块。"""
    title = (_get(item, "title") or "").strip()
    if len(title) < TITLE_MIN_LEN or title[0] in "-–—":
        return False
    low = title.lower()
    return not any(w in low for w in JUNK_TERMS)


def region_group(item: dict[str, Any] | Item, cfg: LensConfig | None = None) -> str:
    """条目归属哪个经济体。国别官方源直接读 region 代码，其余按标题文本匹配。"""
    cfg = cfg or load_lens()
    code = _get(item, "region")
    if code in cfg.country_codes:
        return str(code)
    blob = (_get(item, "title") or "") + " " + (_get(item, "summary") or "")
    t = blob.lower()
    for w in cfg.region_terms:
        if w in t:
            return w
    return "other"


def country_code_for_item(item: dict[str, Any] | Item, cfg: LensConfig | None = None) -> str:
    """映射到 10+3 成员 + 单列的香港经济体；无法归属返回空串。"""
    cfg = cfg or load_lens()
    group = region_group(item, cfg)
    return group if group in cfg.country_names_zh else cfg.region_group_to_code.get(group, "")


def diversify(rows: list[Item], per_group: int = 2, cfg: LensConfig | None = None) -> list[Item]:
    """按成员轮转取数：单一经济体的新闻再多也只占 per_group 条。

    不这么做，中国/日本的宏观新闻会把区域一节刷满，「10+3」就名不副实了。
    """
    cfg = cfg or load_lens()
    buckets: dict[str, list[Item]] = {}
    order: list[str] = []
    for it in rows:
        g = region_group(it, cfg)
        if g not in buckets:
            buckets[g] = []
            order.append(g)
        if len(buckets[g]) < per_group:
            buckets[g].append(it)
    out: list[Item] = []
    while any(buckets[g] for g in order):
        for g in order:
            if buckets[g]:
                out.append(buckets[g].pop(0))
    return out


def _get(item: dict[str, Any] | Item, key: str) -> str:
    if isinstance(item, dict):
        return str(item.get(key) or "")
    return str(getattr(item, key, "") or "")


# ---------------------------------------------------------------- 主筛选
@dataclass
class RegionalMaterial:
    published: list[Item] = field(default_factory=list)
    regional: list[Item] = field(default_factory=list)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    country_coverage: dict[str, dict[str, Any]] = field(default_factory=dict)
    limits: dict[str, int] = field(default_factory=dict)

    @property
    def counts(self) -> tuple[int, int, int]:
        return (len(self.published), len(self.regional), len(self.decisions))


def amro_material(  # noqa: PLR0917
    items: list[Item],
    decisions: list[dict[str, Any]],
    published_limit: int = 12,
    regional_limit: int = 26,
    decision_limit: int = 8,
    cfg: LensConfig | None = None,
) -> RegionalMaterial:
    """从材料与决策里挑出板块的三组内容。纯函数，便于单测。"""
    cfg = cfg or load_lens()
    amro_items: list[Item] = []
    asean_items: list[Item] = []
    regional: list[Item] = []
    # 每个国家两个不同类型的计数器。早先没写标注，mypy 把值推成 object，
    # 于是 coverage[code]["count"] += 1 和 max(coverage[code]["latest"], ...)
    # 全都报 operator 错——不是误报，是类型真的没交代清楚。
    coverage: dict[str, dict[str, Any]] = {
        code: {"count": 0, "latest": ""} for code in cfg.country_names_zh
    }

    for it in items:
        if not is_acceptable(it):
            continue
        if it.source in cfg.global_only_sources:
            continue  # 全球主干信源不进 10+3 板块
        # 匹配用去掉出版方的标题（社名常含宏观词），展示仍用原标题
        blob = f"{strip_publisher(it.title)} {it.summary or ''}"
        if it.category == "amro":
            amro_items.append(it)
        elif it.category == "asean3":
            if hit(blob, cfg.institution_terms):
                asean_items.append(it)
        else:
            official = it.region in cfg.country_codes
            in_region = official or hit(blob, cfg.region_terms)
            # 官方源摘要常是机构模板话术（含 monetary/statistics），只看标题；
            # 非官方新闻仍用标题+摘要，保住召回率。
            macro_blob = strip_publisher(it.title) if official else blob
            macro = hit(macro_blob, cfg.core_macro_terms) or (
                official and hit(macro_blob, cfg.weak_macro_terms)
            )
            if in_region and macro:
                regional.append(it)
                code = country_code_for_item(it, cfg)
                if code:
                    coverage[code]["count"] += 1
                    coverage[code]["latest"] = max(coverage[code]["latest"], it.published or "")

    key = lambda i: i.published or ""  # noqa: E731
    amro_items.sort(key=key, reverse=True)
    asean_items.sort(key=key, reverse=True)
    # AMRO 是研究机构，排前面；秘书处研究类条目补位，不让礼节新闻占满一屏
    published = amro_items + asean_items

    regional.sort(key=key, reverse=True)
    related = [d for d in decisions if hit(str(d.get("question") or ""), cfg.decision_terms)]
    regional = diversify(regional, per_group=2, cfg=cfg)
    # 先按日期排（轮转保证各经济体拿最新两条），再按日期倒序，
    # 避免渲染后日期在 10-28 与 12-09 之间来回跳
    regional.sort(key=key, reverse=True)

    return RegionalMaterial(
        published=published[:published_limit],
        regional=regional[:regional_limit],
        decisions=related[:decision_limit],
        country_coverage=coverage,
        limits={
            "published": published_limit,
            "regional": regional_limit,
            "decisions": decision_limit,
        },
    )
