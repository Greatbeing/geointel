"""KB 起草：让 LLM 从材料里抽事实，交给 kb.py 逐条校验。

分工刻意如此：**模型只管抽取，代码负责否决。** 模型无法把没出现的数字写进知识库，
因为它写的每个数字都要在原文里找到。
"""

from __future__ import annotations

import json
from typing import Any

from geointel.core.models import Item
from geointel.llm.client import LLMClient
from geointel.observability.logging import get_logger

log = get_logger("kb")

KB_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["entries"],
    "properties": {
        "entries": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["kind", "title", "facts"],
                "properties": {
                    "kind": {"type": "string", "enum": ["org", "indicator", "term"]},
                    "title": {"type": "string"},
                    "aliases": {"type": "array", "items": {"type": "string"}},
                    "points": {"type": "array", "items": {"type": "string"}},
                    "facts": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["text", "src"],
                            "properties": {
                                "text": {"type": "string"},
                                "src": {"type": "array", "items": {"type": "string"}},
                            },
                        },
                    },
                    "fields": {"type": "object"},
                    "related": {"type": "array", "items": {"type": "string"}},
                },
            },
        }
    },
}

SYSTEM = """你是知识库编辑。任务：从给定材料中抽取可核验的条目。

铁律（违反即被代码丢弃，不是建议）：
1. 每条 fact 的 src 必须填写材料编号，格式 "item:<编号>"。不得引用其他来源。
2. fact 里的每一个数字（含百分比、年份、日期）都必须在该材料原文里逐字出现。
   原文没有的数字，一个都不要写。
3. 只写材料明确说的，不推断、不补充常识、不用「一般来说」。
4. kind 只能是 org（机构）/ indicator（指标）/ term（术语）。
5. 宁可少写：没有一个可靠 fact 的条目不要输出。

输出严格 JSON：{"entries": [{"kind","title","aliases","points","facts":[{"text","src"}],"related"}]}
title 用中文；英文名放进 aliases。"""


def build_sources(items: list[Item], limit: int = 40) -> dict[str, str]:
    """材料 ID → 原文（标题 + 摘要），供 kb.verify_fact 校验。"""
    out: dict[str, str] = {}
    for it in items[:limit]:
        out[f"item:{it.id}"] = f"{it.title}\n{it.summary}"
    return out


def format_materials(items: list[Item], limit: int = 40) -> str:
    rows = []
    for it in items[:limit]:
        rows.append(
            f"[{it.id}] {it.source} | {it.published[:10]}\n"
            f"  标题：{it.title}\n  摘要：{it.summary[:400]}"
        )
    return "\n\n".join(rows)


def draft_entries(
    items: list[Item], existing_titles: list[str], client: LLMClient, n: int = 10
) -> list[dict[str, Any]]:
    """让模型起草 n 条新词条。失败返回空列表（KB 不是关键路径，不能拖垮整轮）。"""
    if not items:
        return []
    known = "、".join(existing_titles[:80]) or "（空）"
    user = (
        f"已有词条（不要重复创建，可增量补充）：{known}\n\n"
        f"材料（共 {min(len(items), 40)} 条）：\n{format_materials(items)}\n\n"
        f"请抽取最多 {n} 条新的机构/指标/术语，严格按要求输出 JSON。"
    )
    try:
        data = client.complete_json(SYSTEM, user, KB_SCHEMA)
    except Exception as exc:  # noqa: BLE001 - KB 失败不影响主流程
        log.warning("kb_draft_failed", error=str(exc)[:300])
        return []
    entries = data.get("entries")
    return entries if isinstance(entries, list) else []


def update_kb(
    store: Any, items: list[Item], client: LLMClient, max_new: int = 10, kb: Any = None
) -> dict[str, Any]:
    """完整流程：起草 → 校验 → 合并入库。返回统计。"""
    from geointel.analysis.kb import MAX_NEW_PER_DAY
    from geointel.analysis.kb_store import KnowledgeBase

    kb = kb or KnowledgeBase(store)
    existing = kb.all()
    drafts = draft_entries(items, [e.title for e in existing], client, n=max_new)
    sources = build_sources(items)
    stats = kb.ingest(drafts, sources, max_new=max_new or MAX_NEW_PER_DAY)
    log.info(
        "kb_updated",
        drafts=len(drafts),
        **{k: v for k, v in stats.items() if k not in ("reasons", "slugs")},
    )
    return dict(stats)


def to_json(stats: dict[str, Any]) -> str:
    return json.dumps(stats, ensure_ascii=False, indent=2)
