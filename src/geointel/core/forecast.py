"""预测结算与校准：二元子预测 → 市场序列结算 → Brier 台账。

v1 forecast.py 语义完整保留并强化：
- normalize：从 memo 提取可自动结算的子预测（series/op/value/date）
- settle：拿序列值判真伪；拿不到数据记 unresolved（不猜、不补零）
- STALE_DAYS=7：序列超过 7 天未更新视为陈旧，不结算
- brier / calibration：分数 + 可靠性图
v2 新增：Brier 分解（可靠性 + 分辨率 + 不确定性）、滚动校准、回测。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from geointel.core.models import Forecast

STALE_DAYS = 7

OPS: dict[str, Callable[[float, float], bool]] = {
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    "==": lambda a, b: abs(a - b) < 1e-9,
}


@dataclass
class Resolution:
    forecast_id: str
    outcome: int | None  # 1=真 0=假 None=无法结算
    prob: float
    observed: float | None = None
    note: str = ""

    @property
    def brier(self) -> float | None:
        if self.outcome is None:
            return None
        p = max(0.0, min(1.0, self.prob / 100.0))
        return (p - self.outcome) ** 2


def _prob01(r: Resolution) -> float:
    """把概率夹到 [0,1]。

    统计层不能假设调用方给了合法概率：备忘是模型写的，出现过 140 和 -20 这种值。
    不夹的话可靠性曲线会印出「predicted=-0.2」「predicted=1.4」这种不可能的数，
    Brier 也会被虚高——一页看起来很正常、结论完全错的校准报告。
    normalize() 对 Forecast 已经夹过，但 Resolution 可以在任何地方被构造。
    """
    try:
        p = float(r.prob) / 100.0
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(1.0, p))


def normalize(raw: dict[str, Any], memo_slug: str = "", idx: int = 0) -> Forecast | None:
    """把 memo JSON 里的一条 forecast 规范化为 Forecast；不可结算返回 None。"""
    if not isinstance(raw, dict):
        return None
    res = raw.get("resolution") or {}
    series, op, value, when = (
        res.get("series"),
        res.get("op", ">="),
        res.get("value"),
        res.get("date"),
    )
    if not (series and op in OPS and isinstance(value, (int, float)) and when):
        return None
    try:
        # 显式给 None 兜底：模型偶尔会写 {"prob": null}，float(None) 直接 TypeError，
        # 被下面的 except 吃掉后就变成「这条预测没有概率」——静默丢数据。
        raw_prob = raw.get("prob", raw.get("probability", 0))
        prob = float(raw_prob if raw_prob is not None else 0)
    except (TypeError, ValueError):
        return None
    if not 0 <= prob <= 100:
        prob = max(0.0, min(100.0, prob))
    # id 必须能唯一定位到备忘：结算时按 id 前缀把结果归到台账里，
    # 一个光秃秃的 "f1" 会归错账（更糟的是 fed-path 与 fed-path-90d 互相误吃）。
    # 已经有约定格式的 id 保持原样，避免改变既有台账的历史键。
    raw_id = str(raw.get("id") or "").strip()
    if memo_slug and not (raw_id == memo_slug or raw_id.startswith(f"{memo_slug}-")):
        fid = f"{memo_slug}-{raw_id or idx}"
    else:
        fid = raw_id or f"{memo_slug or 'x'}-{idx}"
    return Forecast(
        id=fid,
        question=str(raw.get("question", "")),
        prob=prob,
        series=str(series),
        op=str(op),
        value=float(value),
        date=str(when),
        memo_slug=memo_slug,
    )


def extract_forecasts(memo_json: dict[str, Any], memo_slug: str = "") -> list[Forecast]:
    out: list[Forecast] = []
    for i, raw in enumerate(memo_json.get("forecasts") or []):
        f = normalize(raw, memo_slug, i)
        if f:
            out.append(f)
    return out


def _pick_observation(
    history: Sequence[tuple[str, float]], target: str, tolerance_days: int = 7
) -> float | None:
    """在序列中取目标日期当天或之后 tolerance 天内的值（不早于目标日，避免前视偏差）。"""
    if not history:
        return None
    ordered = sorted(history, key=lambda t: t[0])
    target_d = datetime.fromisoformat(str(target).strip()[:10]).date()
    for d, v in ordered:
        try:
            dd = datetime.fromisoformat(str(d).strip()[:10]).date()
        except (TypeError, ValueError):
            continue
        if target_d <= dd <= target_d + timedelta(days=tolerance_days):
            return v
    return None


def settle(
    forecasts: Iterable[Forecast],
    fetch_history: Callable[[str], Sequence[tuple[str, float]]],
    today: date | None = None,
) -> list[Resolution]:
    """结算到期子预测。未到期跳过；到期无数据记 unresolved。"""
    today = today or datetime.now(UTC).date()
    results: list[Resolution] = []
    for f in forecasts:
        try:
            # "2027-01-01T00:00:00" 这种带时间的写法 fromisoformat 能解析，但
            # 带尾缀/空格的脏数据会抛 ValueError。这里统一先切到日期部分：
            # 一条脏数据不该让整轮结算崩掉——到期对账是闭环的最后一步。
            fdate = datetime.fromisoformat(str(f.date).strip()[:10]).date()
        except (TypeError, ValueError):
            results.append(Resolution(f.id, None, f.prob, note="bad date"))
            continue
        if fdate > today:
            continue  # 未到期
        hist = fetch_history(f.series)
        if not hist:
            results.append(Resolution(f.id, None, f.prob, note=f"no series {f.series}"))
            continue
        # 陈旧检查
        latest_date = max(h[0] for h in hist)
        try:
            if (
                today - datetime.fromisoformat(str(latest_date).strip()[:10]).date()
            ).days > STALE_DAYS:
                results.append(Resolution(f.id, None, f.prob, note="stale series"))
                continue
        except ValueError:
            pass
        obs = _pick_observation(hist, f.date)
        if obs is None:
            results.append(Resolution(f.id, None, f.prob, note="no observation at date"))
            continue
        outcome = 1 if OPS[f.op](obs, f.value) else 0
        results.append(
            Resolution(
                f.id, outcome, f.prob, observed=obs, note=f"{f.series} {f.op} {f.value} @ {f.date}"
            )
        )
    return results


def brier(resolutions: Iterable[Resolution]) -> float | None:
    vals = [r.brier for r in resolutions if r.brier is not None]
    if not vals:
        return None
    return sum(vals) / len(vals)


def brier_decomposition(resolutions: Iterable[Resolution], bins: int = 10) -> dict[str, float]:
    """Murphy 分解：Brier = 可靠性(Rel) − 分辨率(Res) + 不确定性(Unc)。

    Rel 越小越好（校准），Res 越大越好（区分度），Unc 由样本基准率决定。

    注意：用**子桶**做分解时三项是分桶近似，恒等式只在「每个桶内预测值相同」
    时严格成立（即 binning 本身引入残差）。所以这里额外返回 binning 残差，
    让三者与 brier 的差有解释，而不是让人以为公式写错了。
    """
    rs = [r for r in resolutions if r.outcome is not None]
    if not rs:
        return {
            "brier": 0.0,
            "reliability": 0.0,
            "resolution": 0.0,
            "uncertainty": 0.0,
            "binning": 0.0,
            "n": 0,
        }
    n = len(rs)
    base = sum(1 for r in rs if r.outcome == 1) / n
    buckets: dict[int, list[Resolution]] = {}
    for r in rs:
        k = min(bins - 1, max(0, int(_prob01(r) * bins)))
        buckets.setdefault(k, []).append(r)
    rel = res = 0.0
    for group in buckets.values():
        nk = len(group)
        fk = sum(_prob01(r) for r in group) / nk
        ok = sum(1 for r in group if r.outcome == 1) / nk
        rel += nk * (fk - ok) ** 2
        res += nk * (ok - base) ** 2
    bs = sum((_prob01(r) - (r.outcome or 0)) ** 2 for r in rs) / n
    unc = base * (1 - base)
    # 分桶近似残差：三项之和与实际 Brier 的差
    binning = bs - ((rel / n) - (res / n) + unc)
    return {
        "brier": round(bs, 4),
        "reliability": round(rel / n, 4),
        "resolution": round(res / n, 4),
        "uncertainty": round(unc, 4),
        "binning": round(binning, 4),
        "n": n,
    }


def calibration_table(resolutions: Iterable[Resolution], bins: int = 10) -> list[dict[str, Any]]:
    """可靠性图数据：每个概率桶的预测均值 vs 实际命中率。"""
    rs = [r for r in resolutions if r.outcome is not None]
    buckets: dict[int, list[Resolution]] = {}
    for r in rs:
        k = min(bins - 1, max(0, int(r.prob / 100 * bins)))
        buckets.setdefault(k, []).append(r)
    table = []
    for k in sorted(buckets):
        group = buckets[k]
        table.append(
            {
                "bin": f"{k * 10}-{(k + 1) * 10}%",
                "n": len(group),
                "predicted": round(sum(_prob01(r) for r in group) / len(group), 3),
                "observed": round(sum(1 for r in group if r.outcome == 1) / len(group), 3),
            }
        )
    return table


def backtest(
    ledger: Sequence[dict[str, Any]], fetch_history: Callable[[str], Sequence[tuple[str, float]]]
) -> dict[str, Any]:
    """全量回放历史 memo 的子预测，输出校准曲线 + Brier（v2 新增）。"""
    all_f: list[Forecast] = []
    for rec in ledger:
        slug = str(rec.get("slug", ""))
        all_f.extend(extract_forecasts(rec, slug))
    settled = settle(all_f, fetch_history)
    return {
        "total": len(all_f),
        "settled": sum(1 for r in settled if r.outcome is not None),
        "unresolved": sum(1 for r in settled if r.outcome is None),
        "brier": brier(settled),
        "decomposition": brier_decomposition(settled),
        "calibration": calibration_table(settled),
    }
