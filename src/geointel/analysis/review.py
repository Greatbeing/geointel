"""备忘复盘：复核日到了就对答案。

这是「判断留痕、到期对账」闭环的最后一步，也是整个项目里**唯一允许给自己打低分**的
地方。三条纪律：

1. **分数算在代码里，不交给模型。** 模型只回答「实际走向最像哪个情景」，
   Brier 分由 `brier_score` 按公式算——和 v1 的 `score.py` 逐字对齐。
2. **没有证据的结论不采纳。** 模型给出的判断必须引用材料编号，否则记为
   `unclear`，宁可这次不对账，也不写一条编出来的复盘。
3. **提前登记要标记。** 复核日没到就登记，`early=True`，校准统计里单列，
   不混进正式对账（v1 的规矩，照搬）。

账本落地为 `data/review_outcomes.json`：{memo_slug: outcome}，随仓库提交。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from geointel.core.utils import load_json

# 情景名之外的两个特殊判定：实际走向不在任何情景里 / 证据不足
OCCURRED_NONE = "none"
OCCURRED_UNCLEAR = "unclear"


def as_date(value: Any) -> date | None:
    """把备忘里的日期字段解析成 date；**缺值或解析不出返回 None**。

    不能用 core.utils.parse_date：它在缺值时回落到「今天」，于是"没写复核日"会被
    当成"今天就该对账"——一条录错的备忘会立刻出现在逾期列表里。
    """
    if not value:
        return None
    # 直接按常见格式严格解析：parse_date 解析失败会静默回落到「现在」，
    # 拿它来解析垃圾字符串会得到"今天"，比解析失败更危险。
    text = str(value).strip()[:10]
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------- 计分
def brier_score(probs: list[float], occurred_idx: int | None) -> tuple[float | None, float | None]:
    """Brier 分数。probs 为 0-1 概率，occurred_idx 为实际情景下标（None = 都不发生）。

    返回 (brier, calibration 0-100)。Brier 越低越好；calibration = 100*(1 - brier/2)。
    与 v1 `score.brier_score` 同一公式——差分用例钉住，避免"重构把评分标准改了"。
    """
    n = len(probs)
    if n == 0:
        return None, None
    total = 0.0
    for i, p in enumerate(probs):
        observed = 1.0 if (occurred_idx is not None and i == occurred_idx) else 0.0
        total += (p - observed) ** 2
    brier = total / n
    return brier, max(0.0, 100.0 * (1.0 - brier / 2.0))


def top_index(probs: list[float]) -> int | None:
    """概率最高的情景下标；空列表返回 None。并列时取靠前的（与 v1 一致）。"""
    if not probs:
        return None
    return max(range(len(probs)), key=lambda i: probs[i])


def record_outcome(memo: dict[str, Any], occurred: str) -> dict[str, Any]:
    """登记一个备忘的实际走向，算出 outcome 记录。

    occurred 为情景名原样，或 "none"（实际走向不在情景里）。
    情景名对不上时抛 ValueError——**不猜、不模糊匹配**，让调用方知道录错了。
    """
    scenarios = memo.get("scenarios") or []
    names = [str(s.get("name") or "") for s in scenarios]
    probs = [float(s.get("prob") or 0) / 100.0 for s in scenarios]

    if occurred == OCCURRED_NONE:
        idx: int | None = None
        top_hit, coverage_failure = False, True
    elif occurred == OCCURRED_UNCLEAR:
        raise ValueError("unclear 不是可登记的结果，需要给出情景名或 none")
    else:
        if occurred not in names:
            raise ValueError(f"情景名 {occurred!r} 不在备忘的情景里：{names}")
        idx = names.index(occurred)
        top_hit = idx == top_index(probs)
        coverage_failure = False

    brier, calibration = brier_score(probs, idx)
    return {
        "occurred": occurred,
        "brier": round(brier, 4) if brier is not None else None,
        "calibration": round(calibration, 1) if calibration is not None else None,
        "top_hit": top_hit,
        "coverage_failure": coverage_failure,
    }


# ---------------------------------------------------------------- 账本
def outcome_key(memo: dict[str, Any]) -> str:
    return str(memo.get("slug") or memo.get("question") or "")


def load_outcomes(path: Any = None) -> dict[str, dict[str, Any]]:
    """读复盘账本；缺失/损坏返回空 dict，不抛异常。"""
    raw = load_json(path, default=None) if path else None
    if not isinstance(raw, dict):
        return {}
    return {str(k): v for k, v in raw.items() if isinstance(v, dict)}


def save_outcomes(outcomes: dict[str, dict[str, Any]], path: Any) -> bool:
    import json

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(outcomes, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
        )
        return True
    except OSError:
        return False


def is_early(memo: dict[str, Any], today: date) -> bool:
    """复核日未到就登记 → early=True，正式对账里单列。"""
    rd = as_date(memo.get("review_date"))
    return bool(rd and rd > today)


def apply_outcome(memo: dict[str, Any], occurred: str, today: date) -> dict[str, Any]:
    """算出并标记 early 的 outcome。登记动作本身（写账本）由调用方做。"""
    out = record_outcome(memo, occurred)
    out["early"] = is_early(memo, today)
    if out["early"]:
        # 提前登记的结果分仅供参考：不进正式对账，但保留原始分数便于回看
        out["occurred_at_review_date"] = str(memo.get("review_date") or "")
    return out


# ---------------------------------------------------------------- 视图
@dataclass
class MemoRow:
    """一条待对账的备忘（备忘本身 + 它的 outcome，如果有）。"""

    slug: str
    question: str
    memo_date: str
    review_date: str
    scenarios: list[dict[str, Any]] = field(default_factory=list)
    outcome: dict[str, Any] | None = None

    @property
    def pending(self) -> bool:
        return not self.outcome

    @property
    def top_scenario(self) -> dict[str, Any]:
        """当时的主情景（概率最高）。"""
        if not self.scenarios:
            return {}
        idx = top_index([float(s.get("prob") or 0) for s in self.scenarios])
        return self.scenarios[idx] if idx is not None else {}

    @property
    def summed_prob(self) -> float:
        """情景概率合计。不等于 100 说明备忘本身有问题，页面上要显眼。"""
        return sum(float(s.get("prob") or 0) for s in self.scenarios)


def build_rows(memos: list[dict[str, Any]], outcomes: dict[str, dict[str, Any]]) -> list[MemoRow]:
    """备忘 + 账本 → 对账行，按复核日升序。"""
    rows: list[MemoRow] = []
    for m in memos:
        slug = outcome_key(m)
        if not slug:
            continue
        rows.append(
            MemoRow(
                slug=slug,
                question=str(m.get("question") or slug),
                memo_date=str(m.get("memo_date") or ""),
                review_date=str(m.get("review_date") or ""),
                scenarios=list(m.get("scenarios") or []),
                outcome=outcomes.get(slug),
            )
        )
    rows.sort(key=lambda r: (r.review_date or "9999", r.slug))
    return rows


def _plus_days(d: date, n: int) -> date:
    return d + timedelta(days=n)


def due_reviews(rows: list[MemoRow], today: date) -> list[MemoRow]:
    """复核日已到、还没对账的备忘。"""
    out = []
    for r in rows:
        rd = as_date(r.review_date)
        if rd and rd <= today and r.pending:
            out.append(r)
    return sorted(out, key=lambda r: (r.review_date, r.slug))


def upcoming_reviews(rows: list[MemoRow], today: date, days: int = 14) -> list[MemoRow]:
    """未来 days 天内到复核日、还没对账的备忘。"""
    out = []
    for r in rows:
        rd = as_date(r.review_date)
        if rd and today < rd <= _plus_days(today, days) and r.pending:
            out.append(r)
    return sorted(out, key=lambda r: (r.review_date, r.slug))


def next_review(rows: list[MemoRow], today: date) -> tuple[date, MemoRow] | None:
    """最近一个尚未对账的复核日。

    固定窗口（14/7 天）会漏掉唯一的复核安排：备忘的 horizon 多是 90 天，
    首个复核日常在 3 周之后，落在窗口外就任何视图都看不见——闭环等于没有预警。
    v1 踩过这个坑，v2 保持「至少看得见下一条」。
    """
    pending = []
    for r in rows:
        rd = as_date(r.review_date)
        if rd and rd > today and r.pending:
            pending.append((rd, r))
    if not pending:
        return None
    pending.sort(key=lambda x: (x[0], x[1].slug))
    return pending[0]


def upcoming_window(rows: list[MemoRow], today: date, days: int = 14) -> tuple[int, bool]:
    """(实际窗口天数, 是否自动放宽)。保证默认视图至少看见下一条复核。"""
    nxt = next_review(rows, today)
    if nxt is None:
        return days, False
    gap = (nxt[0] - today).days
    if gap > days:
        return gap, True
    return days, False


def calibration_stats(rows: list[MemoRow]) -> dict[str, Any]:
    """对账概况。**提前登记的单独计数，不进正式口径。**"""
    reviewed = [r for r in rows if r.outcome]
    formal = [r for r in reviewed if not (r.outcome or {}).get("early")]
    briers = [
        r.outcome["brier"] for r in formal if r.outcome and r.outcome.get("brier") is not None
    ]
    calibs = [
        r.outcome["calibration"]
        for r in formal
        if r.outcome and r.outcome.get("calibration") is not None
    ]
    hits = [r for r in formal if r.outcome and r.outcome.get("top_hit")]
    return {
        "n_total": len(rows),
        "n_pending": sum(1 for r in rows if r.pending),
        "n_reviewed": len(formal),
        "n_early": len(reviewed) - len(formal),
        "mean_brier": round(sum(briers) / len(briers), 4) if briers else None,
        "mean_calibration": round(sum(calibs) / len(calibs), 1) if calibs else None,
        "top_hit_rate": round(100.0 * len(hits) / len(formal), 1) if formal else None,
        "coverage_failures": sum(
            1 for r in formal if r.outcome and r.outcome.get("coverage_failure")
        ),
    }


def bad_probability_sums(rows: list[MemoRow], tolerance: float = 0.5) -> list[MemoRow]:
    """情景概率合计不等于 100 的备忘。

    v1 没有这道检查：一份概率加起来 92% 的备忘，主情景「命中」其实是虚的。
    对账时把它们单独列出来，比默默算进平均分诚实。
    """
    return [r for r in rows if r.scenarios and abs(r.summed_prob - 100.0) > tolerance]
