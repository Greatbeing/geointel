"""复盘与周报作业：到期对账 + 周报生成。

从 orchestrator.py 拆出来的原因：单文件不得超过 350 行（见 docs/REVIEW.md），
而这两个作业的边界很清楚——都只读 memo + 账本，产出 dict，不碰渲染。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from geointel.core.store import Store
from geointel.core.utils import load_json, utcnow
from geointel.observability.logging import get_logger

log = get_logger("review")


@dataclass
class JobOutcome:
    """一个作业的结果（与 orchestrator.JobResult 同形状，避免循环导入）。"""

    job: str
    ok: bool
    stats: dict[str, Any]
    error: str = ""


def load_memo_dicts(data_dir: Path) -> list[dict[str, Any]]:
    """读 data/memo-*.json，补上 slug。解析失败的文件跳过，不让一条坏数据毁掉整轮。"""
    memos = []
    for p in sorted(data_dir.glob("memo-*.json")):
        d = load_json(p, default=None)
        if isinstance(d, dict):
            d.setdefault("slug", p.stem.replace("memo-", ""))
            memos.append(d)
    return memos


def run_review(
    data_dir: Path,
    store: Store,
    *,
    draft: bool = False,
    record: bool = False,
    today: str | None = None,
) -> JobOutcome:
    """到期复盘：列出该对账的备忘，(可选)起草判断，(可选)登记入账。

    默认只读：不调模型、不写账本。要 LLM 起草加 draft，要真正入账加 record。
    两道闸分开，是因为「看一看」和「改账本」的风险完全不同。
    """
    from geointel.analysis.review import (
        apply_outcome,
        as_date,
        build_rows,
        calibration_stats,
        due_reviews,
        load_outcomes,
        save_outcomes,
        upcoming_reviews,
    )

    day = as_date(today) or utcnow().date()
    memos = load_memo_dicts(data_dir)
    path = data_dir / "review_outcomes.json"
    outcomes = load_outcomes(path)

    client = None
    if draft:
        from geointel.llm.client import build_client

        client = build_client(store)

    rows = build_rows(memos, outcomes)
    pending = due_reviews(rows, day)
    upcoming = upcoming_reviews(rows, day)
    drafted: list[dict[str, Any]] = []
    recorded: list[str] = []

    for row in pending:
        memo = next((m for m in memos if str(m.get("slug")) == row.slug), {})
        entry: dict[str, Any] = {
            "slug": row.slug,
            "question": row.question,
            "review_date": row.review_date,
        }
        if draft:
            from geointel.analysis.review_draft import draft_verdict, needs_human

            items = store.recent(days=120, limit=200)
            verdict = draft_verdict(memo, items, client)
            entry["verdict"] = verdict
            entry["needs_human"] = needs_human(verdict)
            # 只有「明确判断 + 有证据 + 置信度不低」才自动入账
            if record and not entry["needs_human"] and verdict["occurred"] != "unclear":
                out = apply_outcome(memo, verdict["occurred"], day)
                out["occurred_at"] = utcnow().isoformat(timespec="seconds")
                out["by"] = "llm"
                out["evidence"] = verdict["evidence"]
                out["reason"] = verdict["reason"]
                outcomes[row.slug] = out
                recorded.append(row.slug)
        drafted.append(entry)

    if recorded:
        save_outcomes(outcomes, path)
        rows = build_rows(memos, outcomes)

    stats = {
        **calibration_stats(rows),
        "drafted": len(drafted),
        "recorded": len(recorded),
    }
    log.info(
        "review_done", due=len(pending), recorded=len(recorded), pending=stats.get("n_pending")
    )
    return JobOutcome(
        "review",
        True,
        {
            **stats,
            "today": str(day),
            "due": drafted,
            "upcoming": [
                {"slug": r.slug, "review_date": r.review_date, "question": r.question}
                for r in upcoming
            ],
        },
    )


def run_weekly(data_dir: Path, *, today: str | None = None, days: int = 7) -> JobOutcome:
    """生成周报文本（不调 LLM、不发网）。"""
    from geointel.analysis.review import as_date, build_rows, load_outcomes
    from geointel.analysis.weekly import build_weekly

    day = as_date(today) or utcnow().date()
    outcomes = load_outcomes(data_dir / "review_outcomes.json")
    rows = build_rows(load_memo_dicts(data_dir), outcomes)
    summary = build_weekly(rows, day, days=days)
    log.info("weekly_done", new=len(summary.new_rows), due=len(summary.due_rows))
    return JobOutcome(
        "weekly",
        True,
        {
            "today": str(day),
            "start": str(summary.start),
            "new": len(summary.new_rows),
            "due": len(summary.due_rows),
            "upcoming": len(summary.upcoming_rows),
            "stats": summary.stats,
            "text": summary.text,
        },
    )
