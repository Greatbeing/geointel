"""管线 / 健康 / 指标 / CLI 测试。"""

from __future__ import annotations

import json
from datetime import UTC

import pytest

from geointel.cli.main import build_parser, main
from geointel.core.config import Settings
from geointel.core.store import Store
from geointel.observability import metrics
from geointel.observability.health import (
    Check,
    HealthReport,
    check_disk,
    check_freshness,
    check_gateway,
    diff_problems,
    run_checks,
)
from geointel.pipeline.orchestrator import Pipeline


def _recent_date(days_ago: int = 5) -> str:
    """相对今天的数据日期（避免测试随日历老化）。"""
    from datetime import datetime, timedelta

    return (datetime.now(UTC) - timedelta(days=days_ago)).strftime("%Y-%m-%d")


class TestMetrics:
    def setup_method(self):
        metrics.reset()

    def test_inc_and_snapshot(self):
        metrics.inc("collect_runs")
        metrics.inc("collect_runs")
        metrics.inc("errors", 3, source="fed")
        snap = metrics.snapshot()
        assert snap["collect_runs"] == 2
        assert snap['errors{source="fed"}'] == 3

    def test_observe(self):
        metrics.observe("render_duration_ms", 120)
        snap = metrics.snapshot()
        assert snap["render_duration_ms_sum"] == 120 and snap["render_duration_ms_count"] == 1

    def test_prometheus_text(self):
        metrics.inc("collect_runs")
        text = metrics.prometheus_text({"items_total": 42})
        assert "geointel_collect_runs 1" in text and "geointel_items_total 42" in text

    def test_reset(self):
        metrics.inc("x")
        metrics.reset()
        assert metrics.snapshot() == {}


class TestHealth:
    def test_db_ok(self, settings: Settings, store: Store):
        report = run_checks(settings, store, probe=lambda u: True)
        names = {c.name for c in report.checks}
        assert "db" in names and report.to_dict()["status"] in ("ok", "degraded", "down")

    def test_freshness_no_data(self, store: Store):
        assert check_freshness(store).status == "degraded"

    def test_freshness_fresh(self, store: Store, sample_items):
        store.upsert_items(sample_items)
        # sample_items 的 fetched 是 2026-12-14，相对 now 可能已陈旧 → 只断言语义
        assert check_freshness(store, hours=24 * 3650).status == "ok"

    def test_gateway_probe_true(self):
        assert check_gateway("http://x", probe=lambda u: True).status == "ok"

    def test_gateway_probe_false(self):
        assert check_gateway("http://x", probe=lambda u: False).status == "degraded"

    def test_disk(self, tmp_path):
        assert check_disk(tmp_path, min_gb=0).status == "ok"
        assert check_disk(tmp_path, min_gb=10**9).status == "degraded"

    def test_report_status_precedence(self):
        assert HealthReport([Check("a", "ok"), Check("b", "down")]).status == "down"
        assert HealthReport([Check("a", "degraded")]).status == "degraded"
        assert HealthReport([Check("a", "ok")]).status == "ok"
        assert HealthReport([]).status == "ok"

    def test_diff_problems_only_new(self, tmp_path):
        state = tmp_path / "health.json"
        state.write_text(json.dumps({"problems": ["db:down"]}))
        report = HealthReport([Check("db", "down"), Check("disk", "degraded")])
        new = diff_problems(state, report)
        assert new == ["disk:degraded"]

    def test_diff_problems_none_new(self, tmp_path):
        state = tmp_path / "health.json"
        report = HealthReport([Check("db", "ok")])
        assert diff_problems(state, report) == []
        assert diff_problems(state, report) == []  # 第二次无新问题


class TestPipeline:
    def _pipe(self, settings: Settings, store: Store) -> Pipeline:
        # 提供最小 sources.json / market_series.json，避免真实网络
        (settings.repo_root / "sources.json").write_text("[]")
        (settings.repo_root / "market_series.json").write_text("[]")
        return Pipeline(settings, store)

    def test_collect_no_sources(self, settings: Settings, store: Store):
        result = self._pipe(settings, store).collect()
        assert result.ok and result.stats["sources_ok"] == 0
        assert result.trace_id

    def test_collect_records_run(self, settings: Settings, store: Store):
        self._pipe(settings, store).collect()
        runs = list((settings.resolved_data() / "runs").glob("*collect.json"))
        assert len(runs) == 1
        assert json.loads(runs[0].read_text())["job"] == "collect"

    def test_market_no_series(self, settings: Settings, store: Store):
        assert self._pipe(settings, store).market().ok

    def test_settle_no_memos(self, settings: Settings, store: Store):
        result = self._pipe(settings, store).settle()
        assert result.ok and result.stats["total"] == 0

    def test_settle_with_memo(self, settings: Settings, store: Store):
        from geointel.core.models import MarketPoint

        store.upsert_market([MarketPoint("DGS10", _recent_date(1), 4.2)])
        memo = {
            "slug": "m1",
            "question": "q",
            "forecasts": [
                {
                    "id": "m1-0",
                    "prob": 70,
                    "resolution": {
                        "series": "DGS10",
                        "op": ">=",
                        "value": 4.0,
                        "date": _recent_date(),
                    },
                }
            ],
        }
        (settings.resolved_data() / "memo-m1.json").write_text(json.dumps(memo))
        result = self._pipe(settings, store).settle()
        assert result.stats["settled"] == 1
        ledger = json.loads((settings.resolved_data() / "forecast_results.json").read_text())
        assert ledger["stats"]["brier"] is not None

    def test_render(self, settings: Settings, store: Store, sample_items):
        store.upsert_items(sample_items)
        result = self._pipe(settings, store).render()
        assert result.ok and result.stats["written"] >= 8

    def test_watch_no_memos(self, settings: Settings, store: Store):
        assert self._pipe(settings, store).watch().stats["alerts"] == 0

    def test_watch_with_trigger(self, settings: Settings, store: Store, sample_items):
        from datetime import datetime

        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        for i in sample_items:
            i.fetched = now
            i.published = now
        store.upsert_items(sample_items)
        memo = {"slug": "m1", "triggers": [{"id": "t1", "keywords": ["fed"]}]}
        (settings.resolved_data() / "memo-m1.json").write_text(json.dumps(memo))
        result = self._pipe(settings, store).watch()
        assert result.stats["alerts"] >= 1

    def test_health_job(self, settings: Settings, store: Store):
        result = self._pipe(settings, store).health()
        assert "status" in result.stats

    def test_bench_job(self, settings: Settings, store: Store):
        result = self._pipe(settings, store).bench()
        assert "v2" in result.stats

    def test_run_all(self, settings: Settings, store: Store):
        results = self._pipe(settings, store).run_all()
        assert [r.job for r in results] == [
            "collect",
            "market",
            "settle",
            "review",
            "render",
            "health",
        ]


class TestCLI:
    def test_parser_requires_command(self):
        with pytest.raises(SystemExit):
            build_parser().parse_args([])

    def test_parser_collect(self):
        assert build_parser().parse_args(["collect"]).command == "collect"

    def test_parser_render_flags(self):
        args = build_parser().parse_args(["render", "--full", "--out", "/tmp/x"])
        assert args.full and args.out == "/tmp/x"

    def test_main_health(self, settings: Settings, monkeypatch, tmp_path):
        monkeypatch.setenv("GEOINTEL_DB", str(tmp_path / "cli.db"))
        monkeypatch.setenv("GEOINTEL_DATA_DIR", str(tmp_path / "data"))
        assert main(["health"]) in (0, 2)

    def test_main_render(self, settings: Settings, monkeypatch, tmp_path, sample_items, store):
        db = tmp_path / "cli.db"
        monkeypatch.setenv("GEOINTEL_DB", str(db))
        monkeypatch.setenv("GEOINTEL_DATA_DIR", str(tmp_path / "data"))
        monkeypatch.setenv("GEOINTEL_DOCS_DIR", str(tmp_path / "docs"))
        Store(db).upsert_items(sample_items)
        assert main(["render", "--out", str(tmp_path / "docs")]) in (0, 3)

    def test_main_llm_stats(self, monkeypatch, tmp_path):
        monkeypatch.setenv("GEOINTEL_DB", str(tmp_path / "s.db"))
        assert main(["llm", "stats"]) == 0

    def test_main_kb_stats(self, monkeypatch, tmp_path):
        monkeypatch.setenv("GEOINTEL_DB", str(tmp_path / "kb.db"))
        assert main(["kb", "stats"]) == 0

    def test_main_kb_list(self, monkeypatch, tmp_path):
        monkeypatch.setenv("GEOINTEL_DB", str(tmp_path / "kb2.db"))
        assert main(["kb", "list"]) == 0

    def test_main_kb_reviewed_missing(self, monkeypatch, tmp_path):
        monkeypatch.setenv("GEOINTEL_DB", str(tmp_path / "kb3.db"))
        assert main(["kb", "reviewed", "nope"]) == 1

    def test_main_kb_show_missing(self, monkeypatch, tmp_path):
        monkeypatch.setenv("GEOINTEL_DB", str(tmp_path / "kb4.db"))
        assert main(["kb", "show", "nope"]) == 1

    def test_main_bench(self, settings: Settings, monkeypatch, tmp_path):
        monkeypatch.setenv("GEOINTEL_DB", str(tmp_path / "b.db"))
        monkeypatch.setenv("GEOINTEL_DATA_DIR", str(tmp_path / "data"))
        assert main(["bench"]) == 0

    def test_main_unknown_failure_returns_1(self, monkeypatch, tmp_path):
        monkeypatch.setenv("GEOINTEL_DB", "/nonexistent/dir/x.db")
        assert main(["health"]) == 1


class TestReviewWeeklyCli:
    """review / weekly 子命令：默认只读，缺推送地址时明确报错而不是静默成功。"""

    def test_main_weekly_prints_text(self, monkeypatch, tmp_path, capsys):
        monkeypatch.setenv("GEOINTEL_DB", str(tmp_path / "w.db"))
        monkeypatch.setenv("GEOINTEL_DATA_DIR", str(tmp_path / "data"))
        assert main(["weekly", "--today", "2026-12-14"]) == 0
        assert "每周汇总" in capsys.readouterr().out

    def test_main_weekly_writes_file(self, monkeypatch, tmp_path):
        monkeypatch.setenv("GEOINTEL_DB", str(tmp_path / "w2.db"))
        monkeypatch.setenv("GEOINTEL_DATA_DIR", str(tmp_path / "data2"))
        target = tmp_path / "weekly.md"
        assert main(["weekly", "--today", "2026-12-14", "--out", str(target)]) == 0
        assert target.exists() and "每周汇总" in target.read_text(encoding="utf-8")

    def test_main_weekly_send_without_url_fails_loudly(self, monkeypatch, tmp_path, capsys):
        monkeypatch.setenv("GEOINTEL_DB", str(tmp_path / "w3.db"))
        monkeypatch.setenv("GEOINTEL_DATA_DIR", str(tmp_path / "data3"))
        monkeypatch.delenv("GEOINTEL_WEEKLY_WEBHOOK", raising=False)
        assert main(["weekly", "--today", "2026-12-14", "--send"]) == 2
        err = capsys.readouterr().err
        assert "未配置推送渠道" in err and "GEOINTEL_WEEKLY_WEBHOOK" in err

    def test_main_review_readonly(self, monkeypatch, tmp_path, capsys):
        monkeypatch.setenv("GEOINTEL_DB", str(tmp_path / "r.db"))
        monkeypatch.setenv("GEOINTEL_DATA_DIR", str(tmp_path / "rdata"))
        assert main(["review", "--today", "2026-12-14"]) == 0
        assert '"job": "review"' in capsys.readouterr().out

    def test_review_picks_up_due_memo_without_recording(self, monkeypatch, tmp_path, capsys):
        import json as _json

        data = tmp_path / "rdata2"
        data.mkdir()
        (data / "memo-due.json").write_text(
            _json.dumps(
                {
                    "slug": "due",
                    "question": "到期了吗？",
                    "memo_date": "2026-09-01",
                    "review_date": "2026-12-01",
                    "scenarios": [{"name": "是", "prob": 60}, {"name": "否", "prob": 40}],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        monkeypatch.setenv("GEOINTEL_DB", str(tmp_path / "r2.db"))
        monkeypatch.setenv("GEOINTEL_DATA_DIR", str(data))
        assert main(["review", "--today", "2026-12-14"]) == 0
        out = capsys.readouterr().out
        assert '"slug": "due"' in out
        # 默认不写账本：--record 需要配合 --draft
        assert not (data / "review_outcomes.json").exists()
