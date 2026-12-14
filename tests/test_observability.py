"""可观测性与 LLM 熔断回归测试。

覆盖：
- log.py：格式、run_id 稳定性、级别过滤、自身永不抛异常
- llm.py：连续失败熔断、冷却后半开放行、总预算、有效超时收敛到剩余预算
"""
import io
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import llm  # noqa: E402
import log  # noqa: E402


class FakeClock:
    """可控时钟：替换 llm._now，避免测试真的等待。"""

    def __init__(self, start=1000.0):
        self.t = start

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


class LogTest(unittest.TestCase):
    def _capture(self, fn, **env):
        buf = io.StringIO()
        base = {"GEOINTEL_LOG_LEVEL": "debug", "GEOINTEL_LOG_JSON": "0",
                "GEOINTEL_RUN_ID": "abc12345"}
        base.update(env)
        with mock.patch.object(sys, "stderr", buf), mock.patch.dict(os.environ, base, clear=False):
            log.reset()
            fn()
        return buf.getvalue()

    def test_plain_line_has_level_run_and_fields(self):
        out = self._capture(lambda: log.info("collect.done", items=3, source="amro"))
        self.assertIn("INFO", out)
        self.assertIn("run=abc12345", out)
        self.assertIn("collect.done", out)
        self.assertIn("items=3", out)
        self.assertIn("source=amro", out)

    def test_json_mode_is_parseable(self):
        out = self._capture(lambda: log.warn("llm.model_failed", model="m1"),
                            GEOINTEL_LOG_JSON="1")
        payload = json.loads(out.strip())
        self.assertEqual(payload["level"], "warn")
        self.assertEqual(payload["run"], "abc12345")
        self.assertEqual(payload["msg"], "llm.model_failed")
        self.assertEqual(payload["model"], "m1")
        self.assertIn("ts", payload)

    def test_level_filter_drops_lower_levels(self):
        out = self._capture(lambda: (log.info("nope"), log.warn("yes")),
                            GEOINTEL_LOG_LEVEL="warn")
        self.assertNotIn("nope", out)
        self.assertIn("yes", out)

    def test_run_id_is_stable_within_process(self):
        log.reset()
        with mock.patch.dict(os.environ, {"GEOINTEL_RUN_ID": ""}, clear=False):
            first = log.run_id()
            second = log.run_id()
        self.assertEqual(first, second)
        self.assertEqual(len(first), 8)

    def test_logging_never_raises(self):
        broken = mock.Mock()
        broken.write.side_effect = OSError("disk full")
        with mock.patch.object(sys, "stderr", broken):
            log.error("should not raise")  # 不抛就算通过

    def test_off_level_silences_everything(self):
        out = self._capture(lambda: (log.error("e"), log.warn("w")),
                            GEOINTEL_LOG_LEVEL="off")
        self.assertEqual(out, "")

    def test_value_with_space_is_quoted(self):
        out = self._capture(lambda: log.info("x", reason="a b"))
        self.assertIn('reason="a b"', out)


class CircuitBreakerTest(unittest.TestCase):
    def setUp(self):
        llm.reset_circuit()
        self.addCleanup(llm.reset_circuit)
        # 熔断测试会故意触发大量 warn/error 日志，压到 off 免得污染 CI 输出
        env = mock.patch.dict(os.environ, {"GEOINTEL_LOG_LEVEL": "off",
                                            "GEOINTEL_LLM_LEDGER": "off"}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        self.clock = FakeClock()
        self.patches = [
            mock.patch.object(llm, "_now", self.clock),
            mock.patch.object(llm, "_sleep", lambda _s: None),
            mock.patch.object(llm, "RETRY_JITTER", 0),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def _fail_all(self):
        return mock.patch.object(llm, "_once", side_effect=RuntimeError("boom"))

    def test_circuit_opens_after_consecutive_failures(self):
        with self._fail_all() as once:
            for _ in range(llm.CIRCUIT_FAILS):
                with self.assertRaises(RuntimeError):
                    llm._chat_local(None, [], 100, 5, budget_seconds=10_000)
            calls_when_open = once.call_count
            # 熔断后：所有模型被跳过，一次请求都不该再发
            with self.assertRaises(RuntimeError) as ctx:
                llm._chat_local(None, [], 100, 5, budget_seconds=10_000)
            self.assertEqual(once.call_count, calls_when_open)
        self.assertIn("circuit open", str(ctx.exception))
        self.assertTrue(llm.circuit_state()[llm.MODELS[0]]["open"])

    def test_circuit_half_opens_after_cooldown(self):
        with self._fail_all():
            for _ in range(llm.CIRCUIT_FAILS):
                with self.assertRaises(RuntimeError):
                    llm._chat_local(None, [], 100, 5, budget_seconds=10_000)
        self.assertTrue(llm.circuit_state()[llm.MODELS[0]]["open"])
        self.clock.advance(llm.CIRCUIT_COOLDOWN + 1)
        self.assertFalse(llm.circuit_state()[llm.MODELS[0]]["open"])
        # 冷却结束应重新尝试（半开）
        with mock.patch.object(llm, "_once", return_value=("ok", "stop", 1, {})) as once:
            self.assertEqual(llm._chat_local(None, [], 100, 5, budget_seconds=10_000), "ok")
            self.assertEqual(once.call_count, 1)

    def test_success_resets_failure_count(self):
        with mock.patch.object(llm, "_once", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                llm._chat_local(llm.MODELS[0], [], 100, 5, budget_seconds=10_000)
        self.assertEqual(llm.circuit_state()[llm.MODELS[0]]["fails"], 1)
        with mock.patch.object(llm, "_once", return_value=("ok", "stop", 1, {})):
            llm._chat_local(llm.MODELS[0], [], 100, 5, budget_seconds=10_000)
        self.assertNotIn(llm.MODELS[0], llm.circuit_state())

    def test_total_budget_stops_rotation(self):
        def slow_once(*_a, **_k):
            self.clock.advance(400)  # 每次请求耗掉 400s
            raise RuntimeError("timeout")

        with mock.patch.object(llm, "_once", side_effect=slow_once):
            with self.assertRaises(RuntimeError) as ctx:
                llm._chat_local(None, [], 100, 420, budget_seconds=500)
        self.assertIn("total budget", str(ctx.exception))

    def test_effective_timeout_capped_by_remaining_budget(self):
        seen = []

        def fake_once(_m, _messages, _budget, timeout):
            seen.append(timeout)
            raise RuntimeError("boom")

        with mock.patch.object(llm, "_once", side_effect=fake_once):
            with self.assertRaises(RuntimeError):
                llm._chat_local(None, [], 100, 420, budget_seconds=120)
        # 时钟未推进，剩余预算恒为 120，因此每次超时都应被压到 120 而非 420
        self.assertTrue(seen)
        self.assertTrue(all(t == 120.0 for t in seen), seen)


if __name__ == "__main__":
    unittest.main()