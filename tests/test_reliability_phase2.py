#!/usr/bin/env python3
"""第二阶段加固测试：账本原子写/锁、LLM 退避与熔断、采集 deadline、频率化健康阈值。

全部离线：网络调用一律 mock，文件只写 tempfile。
"""
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stdout
from datetime import date
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import forecast  # noqa: E402
import health  # noqa: E402
import llm  # noqa: E402
import macro_collect  # noqa: E402
import market_collect as mc  # noqa: E402
import score  # noqa: E402
import watch  # noqa: E402


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def _memo(stem="2026-12-01-test"):
    return {
        "stem": stem,
        "memo_date": "2026-12-01",
        "frontmatter": {"question": "q", "generated_at": "2026-12-01T00:00:00Z",
                        "horizon_days": "90"},
        "data": {
            "question": "q", "generated_at": "2026-12-01T00:00:00Z",
            "review_date": "2027-03-01",
            "scenarios": [{"name": "A", "prob": 60}, {"name": "B", "prob": 40}],
            "confidence": "medium", "horizon_days": 90,
        },
        "body": "## 1. 问题与边界\n\n最晚决策点：2027-01-10。\n",
    }


class ScoreLedgerTest(unittest.TestCase):
    def test_read_skips_bad_lines_and_warns(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "scores.jsonl")
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"memo": "a"}\n')
                f.write('{"memo": "broken"\n')
                f.write('[1, 2]\n')
                f.write('{"memo": "b"}\n')
            err = io.StringIO()
            with mock.patch.object(sys, "stderr", err):
                rows = score._read_scores(path)
            self.assertEqual([r["memo"] for r in rows], ["a", "b"])
            self.assertIn("第 2 行", err.getvalue())
            self.assertIn("第 3 行", err.getvalue())

    def test_write_leaves_no_temp_and_replaces_atomically(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "scores.jsonl")
            score._write_scores([{"memo": "a"}], path)
            score._write_scores([{"memo": "a"}, {"memo": "b"}], path)
            self.assertEqual([r["memo"] for r in score._read_scores(path)], ["a", "b"])
            self.assertEqual([n for n in os.listdir(d) if n.endswith(".tmp")], [])
            score.record_structural(_memo(), 90, [], path=path)
            self.assertTrue(os.path.exists(path + ".lock"))

    def test_backfill_rewrites_clean_file_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            decisions = os.path.join(d, "decisions")
            os.makedirs(decisions)
            m = _memo()
            fm = "\n".join("%s: %s" % (k, v) for k, v in m["frontmatter"].items())
            text = ("---\n%s\n---\n\n```json\n%s\n```\n\n%s\n"
                    % (fm, json.dumps(m["data"], ensure_ascii=False), m["body"]))
            with open(os.path.join(decisions, m["stem"] + ".md"), "w",
                      encoding="utf-8") as f:
                f.write(text)
            path = os.path.join(d, "scores.jsonl")
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"memo": "broken"\n')
            with mock.patch.object(sys, "stderr", io.StringIO()):
                self.assertEqual(
                    score.backfill_missing_memos(scores_path=path,
                                                 decisions_dir=decisions), 1)
                rows = score._read_scores(path)
            self.assertEqual([r["memo"] for r in rows], [m["stem"]])

    def test_record_outcome_keeps_other_rows(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "scores.jsonl")
            score._write_scores([{"memo": "other", "outcome": None}], path)
            score.record_outcome(_memo(), "A", path=path)
            rows = score._read_scores(path)
            self.assertIn("other", [r["memo"] for r in rows])
            target = [r for r in rows if r["memo"] == "2026-12-01-test"][0]
            self.assertEqual(target["outcome"]["occurred"], "A")


class ForecastLedgerTest(unittest.TestCase):
    def _ledger(self, d, rows):
        path = os.path.join(d, "forecasts.jsonl")
        forecast._write_ledger(rows, path)
        return path

    def test_missing_decisions_dir_keeps_ledger(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._ledger(d, [{"memo": "m1", "id": "f1"}])
            n = forecast.settle(today=date(2027, 2, 1),
                                decisions_dir=os.path.join(d, "nope"),
                                ledger_path=path, history_fn=lambda s: [])
            self.assertEqual(n, 0)
            self.assertEqual(len(forecast.read_ledger(path)), 1)

    def test_empty_decisions_dir_keeps_ledger(self):
        with tempfile.TemporaryDirectory() as d:
            dec = os.path.join(d, "decisions")
            os.makedirs(dec)
            path = self._ledger(d, [{"memo": "m1", "id": "f1"},
                                    {"memo": "m2", "id": "f2"}])
            n = forecast.settle(today=date(2027, 2, 1), decisions_dir=dec,
                                ledger_path=path, history_fn=lambda s: [])
            self.assertEqual(n, 0)
            self.assertEqual(len(forecast.read_ledger(path)), 2)

    def test_unreadable_memos_do_not_wipe_ledger(self):
        with tempfile.TemporaryDirectory() as d:
            dec = os.path.join(d, "decisions")
            os.makedirs(dec)
            with open(os.path.join(dec, "broken.json"), "w", encoding="utf-8") as f:
                f.write("{not json")
            path = self._ledger(d, [{"memo": "m1", "id": "f1"}])
            self.assertEqual(forecast.settle(today=date(2027, 2, 1), decisions_dir=dec,
                                             ledger_path=path, history_fn=lambda s: []), 0)
            self.assertEqual(len(forecast.read_ledger(path)), 1)

    def test_write_is_atomic_and_orphans_still_pruned(self):
        with tempfile.TemporaryDirectory() as d:
            dec = os.path.join(d, "decisions")
            os.makedirs(dec)
            with open(os.path.join(dec, "2026-12-01-live.json"), "w", encoding="utf-8") as f:
                json.dump({"generated_at": "2026-12-01T00:00:00Z",
                           "forecasts": [{"id": "f1", "prob": 60,
                                          "resolution": {"series": "DGS10", "op": ">=",
                                                         "value": 4.0, "date": "2027-01-15"}}]}, f)
            path = self._ledger(d, [{"memo": "gone", "id": "old"}])
            n = forecast.settle(today=date(2027, 2, 1), decisions_dir=dec,
                                ledger_path=path, history_fn=lambda s: [("2027-01-15", 4.5)])
            self.assertEqual(n, 1)
            rows = forecast.read_ledger(path)
            self.assertEqual({r["memo"] for r in rows}, {"2026-12-01-live"})
            self.assertEqual([n for n in os.listdir(d) if n.endswith(".tmp")], [])


class LlmReliabilityTest(unittest.TestCase):
    def setUp(self):
        llm.reset_state()

    def tearDown(self):
        llm.reset_state()

    def _http_error(self, code, retry_after=None):
        headers = {} if retry_after is None else {"Retry-After": retry_after}
        return urllib.error.HTTPError("http://x", code, "err", headers, None)

    def test_models_env_override(self):
        with mock.patch.dict(os.environ, {"GEOINTEL_LLM_MODELS": "a/b, c/d"}):
            self.assertEqual(llm.models(), ["a/b", "c/d"])
        os.environ.pop("GEOINTEL_LLM_MODELS", None)
        self.assertEqual(llm.models(), llm.MODELS)

    def test_retry_on_429_honors_retry_after(self):
        with mock.patch.dict(os.environ, {"GEOINTEL_LLM_MAX_RETRIES": "2",
                                          "GEOINTEL_LLM_BACKOFF": "9"}), \
             mock.patch.object(llm, "_post",
                               side_effect=[self._http_error(429, "0"), ("ok", "stop", 1, {})]), \
             mock.patch.object(llm.time, "sleep") as sleep:
            out = llm._once("m", [], 100, 5)
        self.assertEqual(out[0], "ok")
        sleep.assert_called_once_with(0.0)

    def test_5xx_exhausts_then_breaker_opens(self):
        env = {"GEOINTEL_LLM_MAX_RETRIES": "2", "GEOINTEL_LLM_BACKOFF": "0",
               "GEOINTEL_LLM_BREAKER_FAILS": "1", "GEOINTEL_LLM_BREAKER_COOLDOWN": "60"}
        with mock.patch.dict(os.environ, env), \
             mock.patch.object(llm, "_post", side_effect=self._http_error(503)), \
             mock.patch.object(llm.time, "sleep"):
            with self.assertRaises(urllib.error.HTTPError):
                llm._once("m", [], 100, 5)
            with self.assertRaises(llm.CircuitOpen):
                llm._once("m", [], 100, 5)

    def test_non_retryable_error_not_retried(self):
        with mock.patch.dict(os.environ, {"GEOINTEL_LLM_MAX_RETRIES": "3"}), \
             mock.patch.object(llm, "_post", side_effect=self._http_error(400)) as post, \
             mock.patch.object(llm.time, "sleep") as sleep:
            with self.assertRaises(urllib.error.HTTPError):
                llm._once("m", [], 100, 5)
        self.assertEqual(post.call_count, 1)
        sleep.assert_not_called()

    def test_cost_cap_stops_further_calls(self):
        with mock.patch.dict(os.environ, {"GEOINTEL_LLM_MAX_COMPLETION_TOKENS": "100"}):
            llm._charge(100)
            self.assertEqual(llm.completion_used(), 100)
            with mock.patch.object(llm, "_post") as post:
                with self.assertRaises(llm.BudgetExceeded):
                    llm._once("m", [], 100, 5)
            post.assert_not_called()

    def test_reset_state_clears_budget(self):
        llm._charge(50)
        llm.reset_state()
        self.assertEqual(llm.completion_used(), 0)


class WatchVerifyLimitsTest(unittest.TestCase):
    def _hits(self, n):
        return [{"id": "h%d" % i, "title": "t", "summary": "s"} for i in range(n)]

    def test_max_items_skips_rest_but_keeps_them(self):
        reviewed = []

        def fake_verify(t, it, timeout=90):
            reviewed.append(it["id"])
            return {"verdict": "yes", "reason": "ok", "quote": "", "ok": True}

        with mock.patch.object(watch, "verify_hit", side_effect=fake_verify):
            kept, meta = watch.verify_hits({}, self._hits(5), max_items=2)
        self.assertEqual(reviewed, ["h0", "h1"])
        self.assertEqual(len(kept), 5)
        self.assertTrue(meta["h4"]["skipped"])
        self.assertIn("未复核", meta["h4"]["reason"])

    def test_total_timeout_skips_all(self):
        with mock.patch.object(watch, "verify_hit") as verify:
            kept, meta = watch.verify_hits({}, self._hits(3), total_timeout=-1)
        verify.assert_not_called()
        self.assertEqual(len(kept), 3)
        self.assertTrue(all(meta[h["id"]]["skipped"] for h in self._hits(3)))

    def test_env_number_parsing(self):
        with mock.patch.dict(os.environ, {watch.LLM_VERIFY_MAX_ENV: "7"}):
            self.assertEqual(watch._env_number(watch.LLM_VERIFY_MAX_ENV, 20), 7)
        with mock.patch.dict(os.environ, {watch.LLM_VERIFY_MAX_ENV: "bad"}):
            self.assertEqual(watch._env_number(watch.LLM_VERIFY_MAX_ENV, 20), 20)

    def test_scripts_do_not_force_llm_verify(self):
        for rel in ("run-collect.sh", "run-watch.sh"):
            with self.subTest(rel=rel):
                self.assertNotIn("--llm-verify", _read(rel))
        self.assertIn("默认关闭", _read("README.md"))


class MarketConcurrencyTest(unittest.TestCase):
    def test_all_fred_series_fetched_with_retry(self):
        calls = {}

        def flaky(fid, start, end):
            calls[fid] = calls.get(fid, 0) + 1
            if fid == "DFF" and calls[fid] == 1:
                raise RuntimeError("transient")
            return [("2026-12-11", 4.0)]

        with mock.patch.object(mc, "fetch_fred", side_effect=flaky), \
             mock.patch.object(mc, "collect_regional", return_value=([], [])), \
             mock.patch.object(mc.time, "sleep"):
            rows, failed = mc.collect()
        self.assertTrue({name for name in mc.FRED_MAP.values()}
                        <= {r["series"] for r in rows})
        self.assertFalse([f for f in failed if f.startswith("FRED/DFF")])
        self.assertGreaterEqual(calls["DFF"], 2)

    def test_deadline_marks_failed_without_calling_sources(self):
        with mock.patch.object(mc, "_deadline_seconds", return_value=-1), \
             mock.patch.object(mc, "fetch_fred") as fetch:
            rows, failed = mc.collect()
        fetch.assert_not_called()
        self.assertEqual(rows, [])
        self.assertTrue(any("deadline" in f for f in failed))

    def test_deadline_env_is_clamped_below_service_timeout(self):
        with mock.patch.dict(os.environ, {mc.DEADLINE_ENV: "9999"}):
            self.assertEqual(mc._deadline_seconds(), mc.DEADLINE_CAP)
        with mock.patch.dict(os.environ, {mc.DEADLINE_ENV: "1"}):
            self.assertEqual(mc._deadline_seconds(), 30.0)
        with mock.patch.dict(os.environ, {mc.DEADLINE_ENV: "nope"}):
            self.assertEqual(mc._deadline_seconds(), mc.DEFAULT_DEADLINE)


class MacroStatusTest(unittest.TestCase):
    def _payload(self, url, value):
        path = url.split("/country/", 1)[1].split("/indicator/", 1)[0]
        return [{"page": 1}, [{"country": {"id": code}, "date": "2024", "value": value}
                              for code in path.split(";")]]

    def test_http_200_but_parsed_zero_is_failed(self):
        rows, status = macro_collect.fetch_indicator(
            "gdp_growth", macro_collect.INDICATORS["gdp_growth"], 2024, 2024,
            lambda url: self._payload(url, None))
        self.assertEqual(rows, {})
        self.assertEqual(status["status"], "failed")

    def test_snapshot_write_is_atomic(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "indicators.json")
            with redirect_stdout(io.StringIO()):
                macro_collect.collect_snapshot(
                    out, 2024, 2024, fetcher=lambda url: self._payload(url, 2.0),
                    retrieved_at="2026-12-14T00:00:00Z",
                    run_log_path=os.path.join(d, "runs.jsonl"))
            with open(out, encoding="utf-8") as f:
                self.assertIn("countries", json.load(f))
            self.assertEqual([n for n in os.listdir(d) if n.endswith(".tmp")], [])


class HealthFrequencyTest(unittest.TestCase):
    def _latest(self, d):
        return {n: {"date": d, "value": 1.0} for n in mc.SERIES}

    def test_weekly_series_10_bdays_ok_16_stale(self):
        latest = self._latest("2026-11-20")
        latest["TP10"] = {"date": "2026-11-10", "value": 1.0}   # 10 个工作日
        self.assertNotIn("market:TP10", health.check_market(date(2026, 11, 24), latest))
        latest["TP10"] = {"date": "2026-11-02", "value": 1.0}   # 16 个工作日
        self.assertIn("market:TP10", health.check_market(date(2026, 11, 24), latest))

    def test_monthly_series_60_bdays_ok(self):
        latest = self._latest("2026-11-20")
        latest["CPILFESL"] = {"date": "2026-09-01", "value": 1.0}  # 60 个工作日
        self.assertNotIn("market:CPILFESL", health.check_market(date(2026, 11, 24), latest))

    def test_daily_series_still_strict(self):
        latest = self._latest("2026-11-20")
        latest["DGS10"] = {"date": "2026-11-10", "value": 4.0}     # 10 个工作日
        self.assertIn("market:DGS10", health.check_market(date(2026, 11, 24), latest))

    def test_override_still_applies(self):
        latest = self._latest("2026-11-20")
        latest["DTWEXBGS"] = {"date": "2026-11-10", "value": 120.0}  # 10 个工作日
        self.assertNotIn("market:DTWEXBGS", health.check_market(date(2026, 11, 24), latest))


class PublishBackfillTest(unittest.TestCase):
    def test_backfill_failure_is_not_silenced(self):
        text = _read("publish.sh")
        self.assertNotIn("score.py --backfill-missing >/dev/null 2>&1", text)
        self.assertIn("score.py --backfill-missing", text)
        self.assertIn("score backfill failed", text)


if __name__ == "__main__":
    unittest.main()
