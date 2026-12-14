"""复盘起草：复核日到了，让模型判断「实际走向最像哪个情景」。

分工与 KB 起草一致：**模型只管表态，代码负责否决。**

模型可能犯的错，逐条设卡：
- 编一个备忘里不存在的情景名 → `parse_verdict` 归一化，对不上记 unclear；
- 不给证据就下结论 → 没有材料编号一律记 unclear（v1 的规矩，保留）；
- 只写情景名前缀 / 写成 "[19]" 这种带方括号的编号 → 容错解析；
- 证据不足硬答 → 提示词明确要求答 unclear，解析时再兜一层。

**未到复核日也能起草，但结果只作演练。** 提前登记的 outcome 带 early=True，
不计入正式对账——v1 踩过「提前登记污染校准」的坑。
"""

from __future__ import annotations

import json
import re
from typing import Any

from geointel.analysis.review import OCCURRED_NONE, OCCURRED_UNCLEAR
from geointel.core.models import Item
from geointel.llm.client import LLMClient
from geointel.observability.logging import get_logger

log = get_logger("review")

MAX_ITEMS = 24
MAX_REASON_CHARS = 300

SYSTEM = """你是投资研究复盘员。给定一份几个月前写的决策备忘（含当时的情景与概率），
以及复核期间的材料，判断**截至复核日实际走向最符合哪个情景**。

铁律（违反会被代码丢弃）：
1. occurred 必须是备忘里列出的情景名**原文**，或 "none"（实际走向不在任何情景里），
   或 "unclear"（材料不足以判断）。
2. evidence 必须给出支持你判断的材料编号（整数），至少一条。
   没有材料支撑就不要下结论，直接答 unclear。
3. reason 不超过 150 字，只说因果链，不复述情景名。
4. 不要为了给结论而勉强匹配；宁可 unclear。

输出严格 JSON：{"occurred": "...", "confidence": "high|medium|low",
"reason": "...", "evidence": [1, 2]}"""

VERDICT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["occurred", "confidence", "reason", "evidence"],
    "properties": {
        "occurred": {"type": "string"},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "reason": {"type": "string"},
        "evidence": {"type": "array", "items": {"type": "integer"}},
    },
}


def scenario_names(memo: dict[str, Any]) -> list[str]:
    return [str(s.get("name") or "") for s in (memo.get("scenarios") or [])]


def format_materials(items: list[Item], limit: int = MAX_ITEMS) -> str:
    rows = []
    for i, it in enumerate(items[:limit], 1):
        rows.append(
            f"[{i}] {it.published[:10]} {it.source}｜{it.title}｜{(it.summary or '')[:300]}"
        )
    return "\n".join(rows) or "（无材料）"


def build_prompt(memo: dict[str, Any], items: list[Item]) -> str:
    scen = "\n".join(
        f"- {s.get('name')}（当时概率 {s.get('prob')}%）" for s in (memo.get("scenarios") or [])
    )
    return (
        f"决策问题：{memo.get('question') or memo.get('slug')}\n"
        f"备忘日期：{memo.get('memo_date')}\n"
        f"复核日：{memo.get('review_date')}\n\n"
        f"当时的情景：\n{scen or '（无）'}\n\n"
        f"复核期间材料（共 {min(len(items), MAX_ITEMS)} 条）：\n{format_materials(items)}\n\n"
        "请判断实际走向最符合哪个情景，严格按要求输出 JSON。"
    )


def parse_verdict(text: str, names: list[str]) -> dict[str, Any]:
    """把模型输出解析成可用的判断。任何不合规都降级为 unclear，不抛异常。"""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return _unclear("模型输出不是 JSON")
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return _unclear("模型输出 JSON 解析失败")
    if not isinstance(data, dict):
        return _unclear("模型输出不是对象")

    occurred = str(data.get("occurred") or "").strip()
    if occurred not in names and occurred not in (OCCURRED_NONE, OCCURRED_UNCLEAR):
        # 容忍只写了情景名前缀（模型常把长情景名截断）
        pref = (
            [n for n in names if n.startswith(occurred) or occurred.startswith(n[:12])]
            if occurred
            else []
        )
        occurred = pref[0] if len(pref) == 1 else OCCURRED_UNCLEAR

    evidence: list[int] = []
    for e in data.get("evidence") or []:
        if isinstance(e, int) and not isinstance(e, bool):
            evidence.append(e)
        else:
            found = re.search(r"\d+", str(e))  # 模型常写 "[19]" 或 "材料19"
            if found:
                evidence.append(int(found.group(0)))
    if not evidence:  # 有时只在理由里引用了 [n]
        evidence = [int(x) for x in re.findall(r"\[(\d+)\]", str(data.get("reason") or ""))]
    evidence = sorted({e for e in evidence if e >= 1})

    # 没有引用材料就不采纳（none 是"都不像"，也需要证据说明依据）
    if occurred != OCCURRED_UNCLEAR and not evidence:
        return _unclear("结论没有引用任何材料")

    return {
        "occurred": occurred,
        "confidence": data.get("confidence")
        if data.get("confidence") in ("high", "medium", "low")
        else "low",
        "reason": str(data.get("reason") or "")[:MAX_REASON_CHARS],
        "evidence": evidence,
    }


def _unclear(reason: str) -> dict[str, Any]:
    return {"occurred": OCCURRED_UNCLEAR, "confidence": "low", "reason": reason, "evidence": []}


def draft_verdict(
    memo: dict[str, Any], items: list[Item], client: LLMClient | None
) -> dict[str, Any]:
    """让模型给一个判断。客户端不可用/调用失败 → unclear（复盘不能靠猜）。"""
    if not items:
        return _unclear("复核期间没有检索到相关材料")
    if client is None:
        return _unclear("未配置 LLM，无法起草复盘")
    try:
        raw = client.complete(SYSTEM, build_prompt(memo, items), timeout=180)
    except Exception as exc:  # noqa: BLE001 - 复盘失败不该影响其他流程
        log.warning("review_llm_failed", error=str(exc)[:200])
        return _unclear("LLM 调用失败")
    verdict = parse_verdict(raw, scenario_names(memo))
    log.info(
        "review_drafted",
        slug=memo.get("slug"),
        occurred=verdict["occurred"],
        confidence=verdict["confidence"],
        evidence=len(verdict["evidence"]),
    )
    return verdict


def needs_human(verdict: dict[str, Any]) -> bool:
    """这个判断是否必须由人复核后才能入账。"""
    return verdict.get("occurred") == OCCURRED_UNCLEAR or verdict.get("confidence") == "low"
