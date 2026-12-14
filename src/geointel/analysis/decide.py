"""分析层：决策备忘录生成（decide）+ 告警监控（watch）。

v1 decide.py 571 行、watch.py 667 行，prompt 硬编码在函数里、无 schema 校验。
v2：
- prompt 外置到 prompts/ 目录（版本化，可回归）
- 输出走 schema 校验 + 自动修复（LLMClient.complete_json）
- 结构分自检：概率和不为 100 直接重算/告警
- watch 的 LLM 复核改为可选、批量、带 schema
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from geointel.core.config import settings
from geointel.core.models import Item
from geointel.core.taxonomy import has_weak_word, is_official
from geointel.core.utils import escape
from geointel.llm.client import LLMClient
from geointel.llm.schema import MEMO_SCHEMA, WATCH_VERIFY_SCHEMA
from geointel.observability.logging import get_logger

log = get_logger("analysis")

#: 兜底 prompt（prompts/decide_system.md 缺失时使用，两者内容保持一致）
DECIDE_SYSTEM_FALLBACK = """你是宏观研究分析师。规则（不可违反）：
1. 只使用用户提供的材料，不得引入外部事实或数据。材料不足时明确写「材料不足」，不要编造。
2. 先讲机制（传导链条），再讲数据，最后给判断。
3. 情景概率必须加总为 100，至少两个情景。
4. 每个可验证的判断都要给出一条可自动结算的子预测（含 series/op/value/date）。
5. 必须给出失效条件（invalidation）。
6. 输出严格 JSON，不要任何解释性文字。"""


def load_decide_system(path: str | Path | None = None) -> str:
    """从 prompts/ 读取系统提示词（可版本化、可回归）；缺失时退回兜底常量。"""
    p = Path(path) if path else settings.repo_root / "prompts" / "decide_system.md"
    try:
        text = p.read_text(encoding="utf-8").split("版本：")[0].strip()
    except OSError:
        return DECIDE_SYSTEM_FALLBACK
    return text or DECIDE_SYSTEM_FALLBACK


DECIDE_SYSTEM = load_decide_system()

DECIDE_USER_TEMPLATE = """研究问题：{question}

时间范围：未来 {horizon} 天。复核日期：{review_date}。

可用材料（共 {n} 条，编号供引用）：
{materials}

可用数据序列：{series}

请输出 JSON，字段：
question, confidence(low|medium|high), scenarios[{{name,prob}}], triggers[],
forecasts[], invalidation, body(markdown 正文，600-1500 字)。
每条 forecast 形如：
{{"question": "...", "prob": 65,
  "resolution": {{"series": "<序列名>", "op": ">=", "value": 100, "date": "YYYY-MM-DD"}}}}
"""


@dataclass
class DecideResult:
    ok: bool
    memo: dict[str, Any] | None = None
    error: str = ""
    issues: list[str] | None = None


def _format_materials(items: list[Item], limit: int = 40) -> str:
    rows = []
    for i, it in enumerate(items[:limit], 1):
        rows.append(f"[{i}] {it.source} | {it.published[:10]} | {it.title}\n    {it.summary[:300]}")
    return "\n".join(rows) if rows else "（无材料）"


def normalize_scenarios(memo: dict[str, Any]) -> list[str]:
    """保证概率和为 100；否则按比例归一（并记 issue）。"""
    issues = []
    scenarios = [s for s in (memo.get("scenarios") or []) if isinstance(s, dict)]
    if not scenarios:
        return ["no_scenarios"]
    total = sum(float(s.get("prob", 0)) for s in scenarios)
    if abs(total - 100) > 0.5:
        if total <= 0:
            even = 100 / len(scenarios)
            for s in scenarios:
                s["prob"] = round(even, 1)
            issues.append("scenarios_zero_total_redistributed")
        else:
            for s in scenarios:
                s["prob"] = round(float(s.get("prob", 0)) / total * 100, 1)
            # 修正四舍五入误差
            diff = 100 - sum(s["prob"] for s in scenarios)
            if scenarios and abs(diff) > 0.01:
                scenarios[0]["prob"] = round(scenarios[0]["prob"] + diff, 1)
            issues.append(f"scenarios_renormalized_from_{total:.1f}")
    memo["scenarios"] = scenarios
    return issues


def generate_memo(  # noqa: PLR0917
    question: str,
    items: list[Item],
    client: LLMClient,
    horizon: int = 90,
    review_date: str = "",
    series: list[str] | None = None,
) -> DecideResult:
    if not items:
        return DecideResult(False, error="材料不足：没有可用材料，不生成备忘录")

    # 补位材料标记：非官方源 + 弱词 → 降权并提示
    usable = [it for it in items if it.matched]
    weak = [it for it in items if has_weak_word(it.title) and not is_official(it.source)]

    user = DECIDE_USER_TEMPLATE.format(
        question=question,
        horizon=horizon,
        review_date=review_date or "—",
        n=len(usable),
        materials=_format_materials(usable),
        series=", ".join(series or []) or "（无）",
    )

    try:
        memo = client.complete_json(DECIDE_SYSTEM, user, MEMO_SCHEMA)
    except Exception as exc:
        log.error("decide_failed", question=question[:80], error=str(exc))
        return DecideResult(False, error=str(exc))

    issues = normalize_scenarios(memo)
    if weak:
        issues.append(f"{len(weak)}_weak_material_excluded_from_evidence")
    memo["items_used"] = len(usable)
    memo["question"] = memo.get("question") or question
    memo.setdefault("horizon_days", horizon)
    return DecideResult(True, memo=memo, issues=issues)


# ---------------------------------------------------------------- watch
@dataclass
class Alert:
    trigger_id: str
    memo_slug: str
    hits: list[Item]
    action: str = ""
    verified: bool | None = None
    reason: str = ""


def match_trigger(trigger: dict[str, Any], items: list[Item]) -> list[Item]:
    """关键词组匹配：组内 AND、组间 OR；弱词只对官方源成立。"""
    groups = trigger.get("keyword_groups") or []
    keywords = [k.lower() for k in (trigger.get("keywords") or [])]
    excludes = [k.lower() for k in (trigger.get("exclude_keywords") or [])]
    threshold = int(trigger.get("threshold", 1))

    hits = []
    for it in items:
        blob = f"{it.title} {it.summary}".lower()
        if any(e in blob for e in excludes):
            continue
        if has_weak_word(blob) and not is_official(it.source):
            continue
        if groups:
            ok = any(all(k.lower() in blob for k in group) for group in groups)
        else:
            ok = all(k in blob for k in keywords) if keywords else False
        if ok:
            hits.append(it)
    return hits if len(hits) >= threshold else []


def verify_with_llm(alert: Alert, client: LLMClient) -> Alert:
    """可选的 LLM 复核：判断命中是否真的相关（v1 逐条串行，v2 只复核聚合结果）。"""
    titles = "\n".join(f"- {escape(h.title[:160])}" for h in alert.hits[:10])
    try:
        verdict = client.complete_json(
            "你是严格的新闻相关性审核员。只根据标题判断命中的材料是否真的与触发条件相关。"
            "宁可判 false，不可误报。",
            f"触发条件：{alert.action or alert.trigger_id}\n命中标题：\n{titles}",
            WATCH_VERIFY_SCHEMA,
        )
        alert.verified = bool(verdict.get("relevant"))
        alert.reason = str(verdict.get("reason", ""))[:300]
    except Exception as exc:
        log.warning("watch_verify_failed", trigger=alert.trigger_id, error=str(exc))
        alert.verified = None
    return alert


def scan_triggers(
    memos: list[dict[str, Any]],
    items: list[Item],
    client: LLMClient | None = None,
    llm_verify: bool = False,
) -> list[Alert]:
    alerts: list[Alert] = []
    for memo in memos:
        slug = str(memo.get("slug", ""))
        for trig in memo.get("triggers") or []:
            if not isinstance(trig, dict):
                continue
            hits = match_trigger(trig, items)
            if not hits:
                continue
            alert = Alert(
                trigger_id=str(trig.get("id", "")),
                memo_slug=slug,
                hits=hits,
                action=str(trig.get("action", "")),
            )
            if llm_verify and client:
                alert = verify_with_llm(alert, client)
                if alert.verified is False:
                    continue
            alerts.append(alert)
    return alerts
