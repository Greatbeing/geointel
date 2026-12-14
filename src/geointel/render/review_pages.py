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
    return " · 提前登记" if outcome.get("early") else ""


def review_page(rows: list[MemoRow], next_up: Any = None) -> str:
    """复盘页：战绩卡 + 已对账 + 待对账 + 备忘自检。"""
    stats = calibration_stats(rows)
    parts = [
        '<p class="lede">备忘到期就对答案。判错了就记错，主情景没命中就写没命中——'
        "这一页存在的意义是让判断可以被检验。</p>",
    ]

    # 累计战绩：没有正式对账时不给数字，避免"0 份已复盘"被读成"全对"
    # v1 的读法是 ul.caliber（等宽小字标签 + 衬线数值），不是卡片网格
    parts.append('<ul class="caliber">')
    if stats["n_reviewed"]:
        parts.append(
            f"<li><b>Brier</b> {stats['mean_brier']} · 越低越好；0 完美，0.25 相当于抛硬币</li>"
        )
        parts.append(
            f"<li><b>命中</b> {pct(float(stats['top_hit_rate']), 1)}"
            " · 既然写下了主情景，就按它算账</li>"
        )
        parts.append(f"<li><b>校准</b> {stats['mean_calibration']}/100 · 100 ×（1 − Brier/2）</li>")
    else:
        parts.append(
            "<li><b>对账</b> 还没有正式对账 · 首个复核日之前这一栏是空的，"
            "不拿「0 次失败」充战绩</li>"
        )
    parts.append(
        f"<li><b>待办</b> {stats['n_pending']} / {stats['n_total']} 待对账 · "
        f"覆盖失败 {stats['coverage_failures']} 次（实际走向不在列出的情景里）</li>"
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
            hit_text = "主情景命中" if hit else "主情景未中"
            brier = o.get("brier")
            reason = escape(str(o.get("reason") or ""))
            items.append(
                # index-list 是两栏网格：日期必须在 .when 里，否则标题会被挤成竖排
                f'<li><div class="when">{escape(r.review_date)}</div><div>'
                f'<p class="what">{escape(r.question)}</p>'
                f'<p class="note">{hit_text}{_early_note(o)} · 实际：{verdict}'
                + (f" · Brier {brier}" if brier is not None else "")
                + "</p>"
                + (f'<p class="note">{reason}</p>' if reason else "")
                + "</div></li>"
            )
        parts.append('<ul class="index-list">' + "".join(items) + "</ul>")

    pending = [r for r in rows if r.pending]
    if pending:
        parts.append("<h2>待对账</h2>")
        if next_up is not None:
            rd, row = next_up
            parts.append(
                f'<p class="lede">最近一次复核在 {escape(str(rd))}'
                f"（{escape(row.question[:40])}…）。</p>"
            )
        items = []
        for r in pending:
            top = r.top_scenario
            items.append(
                f'<li><div class="when">{escape(r.review_date)}</div><div>'
                f'<p class="what">{escape(r.question)}</p>'
                f'<p class="note">备忘 {escape(r.memo_date)} · 复核日 {escape(r.review_date)}'
                + (
                    f" · 当时主情景 {escape(str(top.get('name')))} {top.get('prob')}%"
                    if top
                    else ""
                )
                + "</p></div></li>"
            )
        parts.append('<ul class="index-list">' + "".join(items) + "</ul>")

    # 备忘自检：概率没加满 100% 的，主情景"命中"是虚的
    from geointel.analysis.review import bad_probability_sums

    bad = bad_probability_sums(rows)
    if bad:
        parts.append("<h2>备忘自检</h2>")
        parts.append(
            '<p class="lede">下面这些备忘的情景概率合计不是 100%。'
            "概率没加满，所谓主情景就是相对最高而已，对账结论要打折看。</p>"
        )
        items = "".join(
            f'<li><div class="when">合计</div><div>'
            f'<p class="what">{escape(r.question)}</p>'
            f'<p class="note">情景概率合计 {r.summed_prob:.0f}%</p></div></li>'
            for r in bad
        )
        parts.append('<ul class="index-list">' + items + "</ul>")

    if not reviewed and not pending:
        parts.append('<p class="mat-empty">还没有备忘需要复盘。</p>')
    return "\n".join(parts)
