"""评分：结构分（memo 是否守规矩）+ 分析分（判断是否站得住）。

v1 score.py + analysis_score.py 合并，语义保留：
- 结构分：情景概率和为 100、有触发条件、有子预测、有失效条件、字数达标
- 分析分：引用密度、数字密度、框架术语命中、无弱词堆砌
"""

from __future__ import annotations

import re
from typing import Any

from geointel.core.taxonomy import has_weak_word

SCENARIO_SUM_TOLERANCE = 0.5


def structural_score(memo: dict[str, Any]) -> dict[str, Any]:
    """0-100 结构分 + 扣分明细。"""
    score = 100.0
    issues: list[str] = []

    scenarios = memo.get("scenarios") or []
    if not scenarios:
        score -= 30
        issues.append("no_scenarios")
    else:
        total = sum(float(s.get("prob", 0)) for s in scenarios if isinstance(s, dict))
        if abs(total - 100) > SCENARIO_SUM_TOLERANCE:
            score -= 20
            issues.append(f"scenario_sum={total}")
        if len(scenarios) < 2:
            score -= 10
            issues.append("single_scenario")

    if not (memo.get("triggers") or []):
        score -= 15
        issues.append("no_triggers")
    if not (memo.get("forecasts") or []):
        score -= 15
        issues.append("no_forecasts")
    if not memo.get("invalidation"):
        score -= 10
        issues.append("no_invalidation")
    if len(str(memo.get("body", ""))) < 500:
        score -= 10
        issues.append("body_too_short")
    if not memo.get("confidence"):
        score -= 5
        issues.append("no_confidence")

    return {"score": max(0.0, score), "issues": issues}


def analytical_score(memo: dict[str, Any], items_used: int = 0) -> dict[str, Any]:
    """0-100 分析分：引用密度 / 数字密度 / 框架命中 / 弱词惩罚。"""
    body = str(memo.get("body", ""))
    if not body:
        return {"score": 0.0, "components": {}}

    words = max(len(body.split()), 1)
    citations = len(re.findall(r"\[\^?\d+\]", body)) + len(re.findall(r"「[^」]{2,40}」", body))
    numbers = len(re.findall(r"\d+(?:\.\d+)?%?", body))
    framework_terms = len(
        re.findall(
            r"传导|领先指标|期限溢价|信用利差|实际利率|通胀预期|库存周期|产能利用率|"
            r"transmission|leading indicator|term premium|credit spread|real rate",
            body,
            re.I,
        )
    )

    cite_density = min(1.0, citations / max(items_used, 5) * 2)
    num_density = min(1.0, numbers / (words / 120))
    fw_density = min(1.0, framework_terms / 4)
    weak_penalty = 0.2 if has_weak_word(body) else 0.0

    score = 100 * (0.4 * cite_density + 0.3 * num_density + 0.3 * fw_density) * (1 - weak_penalty)
    return {
        "score": round(score, 1),
        "components": {
            "citation_density": round(cite_density, 3),
            "number_density": round(num_density, 3),
            "framework_density": round(fw_density, 3),
            "weak_word_penalty": weak_penalty,
        },
    }


def overall(memo: dict[str, Any], items_used: int = 0) -> dict[str, Any]:
    s = structural_score(memo)
    a = analytical_score(memo, items_used)
    return {
        "structural": s["score"],
        "analytical": a["score"],
        "overall": round(0.6 * s["score"] + 0.4 * a["score"], 1),
        "issues": s["issues"],
        "components": a["components"],
    }
