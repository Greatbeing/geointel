"""管线编排：collect → digest → decide → watch → settle → render。

v1 用 15 个 run-*.sh + systemd unit 手工拼装，加一步要改 4 处。
v2：一个 Job 抽象 + 一条命令 `geointel run <job|all>`，systemd 只需一个模板 unit。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from geointel.analysis.bench import scorecard
from geointel.analysis.decide import scan_triggers
from geointel.collectors.market import collect_market, load_series
from geointel.collectors.rss import collect_all, load_sources, persist
from geointel.core.config import Settings
from geointel.core.forecast import brier, calibration_table, extract_forecasts, settle
from geointel.core.store import Store
from geointel.core.utils import dump_json, load_json, utcnow
from geointel.observability import metrics
from geointel.observability.health import diff_problems, run_checks
from geointel.observability.logging import get_logger, new_trace_id
from geointel.render.builder import SiteBuilder

log = get_logger("pipeline")


@dataclass
class JobResult:
    job: str
    ok: bool
    stats: dict[str, Any]
    trace_id: str
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "job": self.job,
            "ok": self.ok,
            "stats": self.stats,
            "trace_id": self.trace_id,
            "error": self.error,
        }


class Pipeline:
    def __init__(self, settings: Settings, store: Store | None = None) -> None:
        self.settings = settings
        self.store = store or Store(settings.resolved_db())
        self.data_dir = settings.resolved_data()

    # -- 采集 ------------------------------------------------------------
    def collect(self) -> JobResult:
        tid = new_trace_id()
        sources = load_sources(str(self.settings.repo_root / "sources.json"))
        results = collect_all(sources, self.settings, self.store)
        stats = persist(results, self.store)
        metrics.inc("collect_runs")
        metrics.inc("collect_sources_ok", stats["sources_ok"])
        metrics.inc("collect_sources_failed", stats["sources_failed"])
        log.info("collect_done", trace_id=tid, **stats)
        self._record_run("collect", stats, tid)
        return JobResult("collect", True, stats, tid)

    def market(self) -> JobResult:
        tid = new_trace_id()
        specs = load_series(str(self.settings.repo_root / "market_series.json"))
        stats = collect_market(specs, self.settings, self.store)
        log.info("market_done", trace_id=tid, **{k: v for k, v in stats.items() if k != "errors"})
        self._record_run("market", stats, tid)
        return JobResult("market", stats.get("series_failed", 0) == 0, stats, tid)

    # -- 结算 ------------------------------------------------------------
    def settle(self) -> JobResult:
        """把 memo 里的子预测拿去结算，写 forecast_results.json（渲染消费）。"""
        tid = new_trace_id()
        memos = []
        for p in sorted(self.data_dir.glob("memo-*.json")):
            d = load_json(p, default=None)
            if isinstance(d, dict):
                d.setdefault("slug", p.stem.replace("memo-", ""))
                memos.append(d)
        all_forecasts = []
        per_memo: list[dict[str, Any]] = []
        for m in memos:
            fs = extract_forecasts(m, str(m.get("slug", "")))
            all_forecasts.extend(fs)
            per_memo.append(
                {"slug": m.get("slug"), "question": m.get("question"), "total": len(fs)}
            )
        resolutions = settle(all_forecasts, self.store.market_history)
        # 归属用「这条子预测当初来自哪篇备忘」，而不是对 id 做 startswith 猜：
        # startswith 会把 fed-path 的结果算进 fed-path-90d，也会漏掉不带前缀的 id。
        owner = {f.id: str(f.memo_slug or "") for f in all_forecasts}
        for rec in per_memo:
            slug = str(rec["slug"])
            rec["settled"] = sum(
                1 for r in resolutions if owner.get(r.forecast_id) == slug and r.outcome is not None
            )

        results = {
            "generated_at": utcnow().isoformat(timespec="seconds"),
            "stats": {
                "brier": brier(resolutions),
                "total": len(all_forecasts),
                "settled": sum(1 for r in resolutions if r.outcome is not None),
                "unresolved": sum(1 for r in resolutions if r.outcome is None),
            },
            "calibration": calibration_table(resolutions),
            "settled": [
                {
                    "id": r.forecast_id,
                    "outcome": r.outcome,
                    "prob": r.prob,
                    "observed": r.observed,
                    "note": r.note,
                }
                for r in resolutions
            ],
            "ledger": per_memo,
        }
        dump_json(self.data_dir / "forecast_results.json", results)
        log.info("settle_done", trace_id=tid, **results["stats"])
        self._record_run("settle", results["stats"], tid)
        return JobResult("settle", True, results["stats"], tid)

    # -- 复盘 / 周报 ------------------------------------------------------
    def review(
        self, draft: bool = False, record: bool = False, today: str | None = None
    ) -> JobResult:
        from geointel.pipeline.review_jobs import run_review

        tid = new_trace_id()
        out = run_review(self.data_dir, self.store, draft=draft, record=record, today=today)
        self._record_run(out.job, out.stats, tid)
        return JobResult(out.job, out.ok, out.stats, tid, out.error)

    def weekly(self, today: str | None = None, days: int = 7) -> JobResult:
        from geointel.pipeline.review_jobs import run_weekly

        tid = new_trace_id()
        out = run_weekly(self.data_dir, today=today, days=days)
        self._record_run(out.job, out.stats, tid)
        return JobResult(out.job, out.ok, out.stats, tid, out.error)

    # -- 健康 ------------------------------------------------------------
    def health(self) -> JobResult:
        tid = new_trace_id()
        report = run_checks(self.settings, self.store)
        new_problems = diff_problems(self.data_dir / "health_state.json", report)
        if new_problems and self.settings.health_webhook:
            self._notify(new_problems)
        self._record_run("health", {"status": report.status, "new_problems": new_problems}, tid)
        return JobResult(
            "health",
            report.status != "down",
            {"status": report.status, "new_problems": new_problems},
            tid,
        )

    # -- 渲染 ------------------------------------------------------------
    def render(
        self,
        incremental: bool = True,
        out_dir: Path | None = None,
        translate: bool = False,
    ) -> JobResult:
        """建站。translate=True 时才构造 LLM 客户端去翻新标题——
        默认不联网：没配 key、断网、预算耗尽都不该影响建站。
        """
        tid = new_trace_id()
        client = None
        if translate:
            from geointel.llm.client import build_client

            client = build_client(self.store)
        report = SiteBuilder(
            self.settings, self.store, incremental=incremental, translate_client=client
        ).build(out_dir)
        metrics.observe("render_duration_ms", report.duration_ms)
        metrics.inc("render_pages_written", report.written)
        self._record_run("render", report.to_dict(), tid)
        return JobResult(
            "render",
            not report.dead_links,
            report.to_dict(),
            tid,
            error="; ".join(report.dead_links[:3]),
        )

    # -- watch -----------------------------------------------------------
    def watch(self) -> JobResult:
        tid = new_trace_id()
        memos = []
        for p in sorted(self.data_dir.glob("memo-*.json")):
            d = load_json(p, default=None)
            if isinstance(d, dict):
                d.setdefault("slug", p.stem.replace("memo-", ""))
                memos.append(d)
        items = self.store.recent(days=3, limit=500)
        alerts = scan_triggers(memos, items)
        for a in alerts:
            log.warning(
                "trigger_hit",
                trace_id=tid,
                trigger=a.trigger_id,
                memo=a.memo_slug,
                hits=len(a.hits),
            )
        stats = {"alerts": len(alerts), "memos": len(memos), "items_scanned": len(items)}
        self._record_run("watch", stats, tid)
        return JobResult("watch", True, stats, tid)

    # -- bench -----------------------------------------------------------
    def bench(self, v1_root: str | None = None) -> JobResult:
        tid = new_trace_id()
        card = scorecard(self.settings, v1_root)
        dump_json(self.data_dir / "scorecard.json", card)
        return JobResult("bench", True, card, tid)

    # -- 辅助 ------------------------------------------------------------
    def _record_run(self, job: str, stats: dict[str, Any], tid: str) -> None:
        runs_dir = self.data_dir / "runs"
        runs_dir.mkdir(parents=True, exist_ok=True)
        stamp = utcnow().strftime("%Y%m%dT%H%M%SZ")
        dump_json(
            runs_dir / f"{stamp}-{job}.json",
            {"job": job, "trace_id": tid, "at": stamp, "stats": stats},
        )

    def _notify(self, problems: list[str]) -> None:
        import json
        import urllib.request

        payload = json.dumps({"text": "geointel 健康告警：" + "; ".join(problems)}).encode()
        try:
            req = urllib.request.Request(
                self.settings.health_webhook,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=10).close()
        except Exception as exc:
            log.warning("notify_failed", error=str(exc))

    def run_all(self) -> list[JobResult]:
        """全流程。复盘放在 render 之后：渲染读的是账本，账本要先更新。

        注意 run_all 里 **不自动入账**（review(record=False)）——自动对账会改判分账本，
        让它悄悄发生在夜间定时任务里不合适；入账仍是显式动作。
        """
        return [
            self.collect(),
            self.market(),
            self.settle(),
            self.review(),
            self.render(),
            self.health(),
        ]
