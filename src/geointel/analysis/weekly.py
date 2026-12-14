"""周报：把过去一周的判断与对账情况拼成一段可推送的文本。

**全部来自仓库已有数据，不调 LLM。** 这是刻意的：周报是给人看进度的，
不该有延迟、也不该有一次模型调用失败就让周报缺一块。

v1 的 `weekly_summary.py` 把「拼文本」和「发飞书」混在一个文件里（230 行，含
HTTP 调用）。v2 拆开：文本生成纯函数、可单测；发送是独立的薄封装，
且默认不发（`--send` 才发）。

相比 v1 多做了两件事：

1. **逾期单列并置顶。** v1 把「已逾期未复盘」排在「即将复盘」后面，读者容易
   略过——逾期恰恰是最该被追的问题。
2. **概率合计异常单独提示。** 一份概率合计 92% 的备忘，主情景"命中"是虚的。
   v1 没有这道检查，v2 在对账时把它摆出来。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from geointel.analysis.review import (
    MemoRow,
    bad_probability_sums,
    calibration_stats,
    due_reviews,
    next_review,
    upcoming_reviews,
    upcoming_window,
)

# 飞书 text 消息正文上限留余量，超长截断（v1 同名常量）
MAX_MESSAGE_CHARS = 10_000
TRUNCATED_SUFFIX = "\n……（内容过长，已截断）"


@dataclass
class WeeklySummary:
    start: date
    end: date
    new_rows: list[MemoRow]
    due_rows: list[MemoRow]
    upcoming_rows: list[MemoRow]
    window_days: int
    window_widened: bool
    next_up: tuple[date, MemoRow] | None
    stats: dict[str, Any]
    bad_sums: list[MemoRow]
    lines: list[str]

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


def _fmt_row(r: MemoRow) -> str:
    """一行备忘：日期《问题》——主情景 + 概率。"""
    top = r.top_scenario
    bits = [f"{r.memo_date}《{r.question}》"]
    if top:
        bits.append(f"主情景 {top.get('name')} {top.get('prob')}%")
    if r.review_date:
        bits.append(f"复核日 {r.review_date}")
    return "- " + " · ".join(bits)


def _fmt_outcome(r: MemoRow) -> str:
    o = r.outcome or {}
    verdict = o.get("occurred") or "—"
    parts = [f"实际：{verdict}"]
    if o.get("top_hit") is not None:
        parts.append("主情景命中" if o["top_hit"] else "主情景未中")
    if o.get("brier") is not None:
        parts.append(f"Brier {o['brier']}")
    if o.get("early"):
        parts.append("提前登记，仅供参考")
    return " · ".join(parts)


def build_weekly(
    rows: list[MemoRow],
    today: date,
    days: int = 7,
) -> WeeklySummary:
    """生成周报。rows 来自 review.build_rows（备忘 + 账本）。"""
    from datetime import timedelta

    start = today - timedelta(days=days)
    due = due_reviews(rows, today)
    window_days, widened = upcoming_window(rows, today, days=7)
    upcoming = upcoming_reviews(rows, today, days=window_days)
    nxt = next_review(rows, today)
    stats = calibration_stats(rows)
    bad = bad_probability_sums(rows)

    def _in_window(r: MemoRow) -> bool:
        d = r.memo_date[:10]
        return bool(d) and str(start) < d <= str(today)

    new_rows = [r for r in rows if _in_window(r)]
    reviewed_this_week = [
        r for r in rows if r.outcome and str(r.outcome.get("occurred_at") or "")[:10] > str(start)
    ]

    lines: list[str] = [f"# 每周汇总（{start} ~ {today}）", ""]

    # 逾期置顶：最该被追的问题不该排在第三段
    lines.append(f"## 逾期未对账（{len(due)}）")
    if due:
        for r in due:
            # 先取一次再判空：写成 `x if _d(v) else 0` 时 mypy 看不到
            # 两个 _d(v) 是同一个值，于是报 date - None。早点取出来也更省一次解析。
            reviewed_on = _d(r.review_date)
            late = (today - reviewed_on).days if reviewed_on else 0
            lines.append(f"{_fmt_row(r)}（已逾期 {late} 天）")
    else:
        lines.append("无。这一周没有欠账。")
    lines.append("")

    lines.append(f"## 本周新判断（{len(new_rows)}）")
    if new_rows:
        for r in new_rows:
            lines.append(_fmt_row(r))
    else:
        lines.append("本周没有新备忘。")
    lines.append("")

    # 窗口被放宽过就要说出来：否则读者以为"7 天内只有这些"，其实是"最近一条在 90 天后"
    header = f"## 即将到复核日（{len(upcoming)}）"
    if widened:
        header += f"　※ 7 天内无复核，窗口已放宽至 {window_days} 天"
    lines.append(header)
    if upcoming:
        for r in upcoming:
            lines.append(_fmt_row(r))
    elif nxt is not None:
        gap = (nxt[0] - today).days
        note = "，窗口已自动放宽到该日" if widened else ""
        lines.append(f"未来 7 天无复核；最近一次在 {gap} 天后（{nxt[0]}）{note}：")
        lines.append(_fmt_row(nxt[1]))
    else:
        lines.append("无待复核项。")
    lines.append("")

    if reviewed_this_week:
        lines.append(f"## 本周已对账（{len(reviewed_this_week)}）")
        for r in reviewed_this_week:
            lines.append(f"- {r.question}")
            lines.append(f"  {_fmt_outcome(r)}")
        lines.append("")

    lines.append("## 对账战绩")
    if stats["n_reviewed"]:
        lines.append(
            f"已正式对账 {stats['n_reviewed']} 份，平均 Brier {stats['mean_brier']}，"
            f"平均校准度 {stats['mean_calibration']}/100，"
            f"主情景命中率 {stats['top_hit_rate']}%，"
            f"覆盖失败 {stats['coverage_failures']} 次。"
        )
    else:
        lines.append("还没有到期的正式对账——首个复核日之前，这份战绩是空的，不编。")
    if stats["n_early"]:
        lines.append(f"另有 {stats['n_early']} 份提前登记，不计入正式口径。")
    lines.append(f"待对账 {stats['n_pending']} 份 / 共 {stats['n_total']} 份。")

    if bad:
        lines.append("")
        lines.append(f"## 备忘自检（{len(bad)} 份概率合计异常）")
        for r in bad:
            lines.append(f"- {r.question}：情景概率合计 {r.summed_prob:.0f}%，不是 100%")
        lines.append("概率没加满，主情景「命中」就是虚的，这几点要先修备忘。")

    return WeeklySummary(
        start=start,
        end=today,
        new_rows=new_rows,
        due_rows=due,
        upcoming_rows=upcoming,
        window_days=window_days,
        window_widened=widened,
        next_up=nxt,
        stats=stats,
        bad_sums=bad,
        lines=lines,
    )


def _d(value: str) -> date | None:
    from geointel.analysis.review import as_date

    return as_date(value)


# ---------------------------------------------------------------- 推送格式
def to_plain_text(markdown: str) -> str:
    """周报是 markdown；纯文本渠道不渲染，去掉标题行的 # 号，其余原样。"""
    out = []
    for raw in markdown.split("\n"):
        stripped = raw.lstrip()
        out.append(stripped.lstrip("#").strip() if stripped.startswith("#") else raw)
    return "\n".join(out)


def build_webhook_payload(markdown: str) -> dict[str, Any]:
    """飞书自定义机器人 text 消息格式。纯函数，不发网，便于测试。"""
    plain = to_plain_text(markdown).strip("\n")
    if len(plain) > MAX_MESSAGE_CHARS:
        plain = plain[: MAX_MESSAGE_CHARS - len(TRUNCATED_SUFFIX)] + TRUNCATED_SUFFIX
    return {"msg_type": "text", "content": {"text": plain}}
