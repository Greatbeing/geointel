"""复盘页：备忘录层面的到期对账。

与 `forecasts.html`（子预测自动结算）是**两件事**：
- 子预测是「2027-03-01 前 10Y 不低于 4.0%」这种机器能判真假的命题；
- 备忘录是「美联储会不会再降一次」这种判断，要靠人在复核日对答案。

v1 把这两者混在 scores/calibration 体系里，读者很难分清哪个分数在说什么。
这里分开：本页只讲备忘录对不对得上，且**主情景命中率再难看也照实显示**。
"""

from __future__ import annotations

from typing import Any

from geointel.analysis.review import MemoRow, calibration_stats
from geointel.core.utils import escape, pct


def _early_note(outcome: dict[str, Any]) -> str:
    return ' <span class="pill">提前登记</span>' if outcome.get("early") else ""


def review_page(rows: list[MemoRow], next_up: Any = None) -> str:
    """复盘页：战绩卡 + 已对账 + 待对账 + 备忘自检。"""
    stats = calibration_stats(rows)
    parts = [
        "<h1>复盘战绩</h1>",
        '<p class="dek">备忘到期就对答案。判错了就记错，主情景没命中就写没命中——'
        "这一页存在的意义是让判断可以被检验。</p>",
    ]

    # 累计战绩：没有正式对账时不给数字，避免"0 份已复盘"被读成"全对"
    parts.append('<div class="grid">')
    if stats["n_reviewed"]:
        parts.append(
            f'<div class="card"><h3>平均 Brier</h3>'
            f'<p class="meta">{stats["mean_brier"]}</p>'
            f'<p class="s">越低越好；0 完美，0.25 相当于抛硬币</p></div>'
        )
        parts.append(
            f'<div class="card"><h3>主情景命中率</h3>'
            f'<p class="meta">{pct(float(stats["top_hit_rate"]), 1)}</p>'
            f'<p class="s">既然写下了主情景，就按它算账</p></div>'
        )
        parts.append(
            f'<div class="card"><h3>平均校准度</h3>'
            f'<p class="meta">{stats["mean_calibration"]}/100</p>'
            f'<p class="s">100 ×（1 − Brier/2）</p></div>'
        )
    else:
        parts.append(
            '<div class="card"><h3>还没有正式对账</h3>'
            '<p class="meta">—</p>'
            '<p class="s">首个复核日之前，这一栏是空的，不拿「0 次失败」充战绩</p></div>'
        )
    parts.append(
        f'<div class="card"><h3>待对账</h3>'
        f'<p class="meta">{stats["n_pending"]} / {stats["n_total"]}</p>'
        f'<p class="s">覆盖失败 {stats["coverage_failures"]} 次'
        f"（实际走向不在列出的情景里）</p></div>"
    )
    parts.append("</div>")

    reviewed = [r for r in rows if r.outcome]
    if reviewed:
        parts.append("<h2>已对账</h2>")
        items = []
        for r in sorted(reviewed, key=lambda x: (x.review_date or "", x.slug)):
            o = r.outcome or {}
            verdict = escape(str(o.get("occurred") or "—"))
            hit = o.get("top_hit")
            hit_text = (
                '<span class="pill">主情景命中</span>'
                if hit
                else '<span class="pill">主情景未中</span>'
            )
            brier = o.get("brier")
            reason = escape(str(o.get("reason") or ""))
            items.append(
                f'<li><p class="t">{escape(r.question)}</p>'
                f'<p class="meta">{hit_text}{_early_note(o)} '
                f"复核日 {escape(r.review_date)} · 实际：{verdict}"
                + (f" · Brier {brier}" if brier is not None else "")
                + "</p>"
                + (f'<p class="s">{reason}</p>' if reason else "")
                + "</li>"
            )
        parts.append('<ul class="items">' + "".join(items) + "</ul>")

    pending = [r for r in rows if r.pending]
    if pending:
        parts.append("<h2>待对账</h2>")
        if next_up is not None:
            rd, row = next_up
            parts.append(
                f'<p class="dek">最近一次复核在 {escape(str(rd))}'
                f"（{escape(row.question[:40])}…）。</p>"
            )
        items = []
        for r in pending:
            top = r.top_scenario
            items.append(
                f'<li><p class="t">{escape(r.question)}</p>'
                f'<p class="meta">备忘 {escape(r.memo_date)} · 复核日 {escape(r.review_date)}'
                + (
                    f" · 当时主情景 {escape(str(top.get('name')))} {top.get('prob')}%"
                    if top
                    else ""
                )
                + "</p></li>"
            )
        parts.append('<ul class="items">' + "".join(items) + "</ul>")

    # 备忘自检：概率没加满 100% 的，主情景"命中"是虚的
    from geointel.analysis.review import bad_probability_sums

    bad = bad_probability_sums(rows)
    if bad:
        parts.append("<h2>备忘自检</h2>")
        parts.append(
            '<p class="dek">下面这些备忘的情景概率合计不是 100%。'
            "概率没加满，所谓主情景就是相对最高而已，对账结论要打折看。</p>"
        )
        items = "".join(
            f'<li><p class="t">{escape(r.question)}</p>'
            f'<p class="meta">合计 {r.summed_prob:.0f}%</p></li>'
            for r in bad
        )
        parts.append('<ul class="items">' + items + "</ul>")

    if not reviewed and not pending:
        parts.append('<p class="empty">还没有备忘需要复盘。</p>')
    return "\n".join(parts)
