"""llm.py 的真实 HTTP 路径：响应解析、错误体、空回复重试与 fallback 降级。

背景（2026-12-30 评审 P1）：此前用例都 mock 在 _post / _once 之上，_post 的
JSON 解析、HTTPError 读错误体、空回复（finish=length）预算翻倍重试、fallback
端点的失败路径从未执行过。这里 mock 到 urllib.request.urlopen 本身。
"""
import contextlib
import io
import json
import os
import sys
import unittest
import urllib.error
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import llm  # noqa: E402


class _Resp:
    """urlopen 返回的上下文管理器替身。"""

    def __init__(self, body):
        self._body = body

    def read(self, amt=None):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _UnreadableBodyError(urllib.error.HTTPError):
    """HTTPError 但 body 读不出来（连接已断等）。"""

    def read(self, amt=None):
        raise OSError("body gone")


def _http_error(code=500, body=b"upstream boom"):
    return urllib.error.HTTPError("http://example.invalid/v1/chat/completions",
                                  code, "err", {}, io.BytesIO(body))


CFG = {"base_url": "https://api.example.com/v1", "model": "fb-model", "api_key": "k"}


class PostParsingTest(unittest.TestCase):
    def setUp(self):
        # 套件默认离线（test_00_offline_default）；这里要跑 _post 本体，显式关掉
        p = mock.patch.dict(os.environ, {"GEOINTEL_LLM_OFFLINE": "0"}, clear=False)
        p.start()
        self.addCleanup(p.stop)

    def _call(self, body, captured=None, timeout=7):
        def fake_urlopen(req, timeout=None):
            if captured is not None:
                captured.append((req, timeout))
            return _Resp(body)

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            return llm._post("http://example.invalid/v1/chat/completions",
                             {"Content-Type": "application/json"},
                             {"model": "m", "messages": []}, timeout)

    def test_parses_content_finish_and_usage(self):
        body = json.dumps({
            "choices": [{"message": {"content": "  hello  "}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 7,
                      "completion_tokens_details": {"reasoning_tokens": 3}},
        }).encode()
        text, finish, used, detail = self._call(body)
        self.assertEqual(text, "hello")
        self.assertEqual(finish, "stop")
        self.assertEqual(used, 7)
        self.assertEqual(detail, {"reasoning_tokens": 3, "prompt_tokens": 11})

    def test_tolerates_missing_choices_and_usage(self):
        text, finish, used, detail = self._call(b"{}")
        self.assertEqual(text, "")
        self.assertIsNone(finish)
        self.assertIsNone(used)
        self.assertEqual(detail, {"prompt_tokens": None})

    def test_request_carries_json_body_and_timeout(self):
        seen = []
        self._call(b'{"choices": []}', captured=seen, timeout=9)
        req, timeout = seen[0]
        self.assertEqual(req.full_url, "http://example.invalid/v1/chat/completions")
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(timeout, 9)
        self.assertEqual(json.loads(req.data.decode("utf-8")),
                         {"model": "m", "messages": []})
        headers = {k.lower(): v for k, v in req.header_items()}
        self.assertEqual(headers["content-type"], "application/json")


class ChatLocalFailureTest(unittest.TestCase):
    def setUp(self):
        llm.reset_circuit()
        self.addCleanup(llm.reset_circuit)
        llm._tokens_today = 0
        self.addCleanup(setattr, llm, "_tokens_today", 0)
        for p in (mock.patch.dict(os.environ, {"GEOINTEL_LLM_LEDGER": "off",
                                                "GEOINTEL_LLM_OFFLINE": "0"}, clear=False),
                  mock.patch.object(llm, "RETRY_JITTER", 0)):
            p.start()
            self.addCleanup(p.stop)

    def test_http_error_body_is_included_in_error_message(self):
        with mock.patch.object(llm, "_once", side_effect=_http_error(500, b"upstream boom")):
            with self.assertRaises(RuntimeError) as ctx:
                llm._chat_local("m-500", [], 100, 5, budget_seconds=60)
        self.assertIn("HTTPError", str(ctx.exception))
        self.assertIn("upstream boom", str(ctx.exception))

    def test_http_error_with_unreadable_body_still_reported(self):
        err = _UnreadableBodyError("http://x", 502, "bad", {}, None)
        with mock.patch.object(llm, "_once", side_effect=err):
            with self.assertRaises(RuntimeError) as ctx:
                llm._chat_local("m-badbody", [], 100, 5, budget_seconds=60)
        # 读不出错误体不能把原始异常吞掉：仍报模型与预算
        self.assertIn("m-badbody@100", str(ctx.exception))
        self.assertIn("_UnreadableBodyError", str(ctx.exception))

    def test_empty_length_reply_doubles_budget_and_retries(self):
        budgets = []

        def fake_once(model, messages, max_tokens, timeout):
            budgets.append(max_tokens)
            if max_tokens == 100:
                return ("", "length", 50, {"reasoning_tokens": 50})
            return ("real text", "stop", 20, {"prompt_tokens": 5})

        with mock.patch.object(llm, "_once", side_effect=fake_once):
            out = llm._chat_local("m-length", [], 100, 5, budget_seconds=60)
        self.assertEqual(out, "real text")
        self.assertEqual(budgets, [100, 200])

    def test_empty_stop_moves_to_next_model(self):
        calls = []

        def fake_once(model, messages, max_tokens, timeout):
            calls.append(model)
            if model == "m-empty":
                return ("", "stop", 10, {"reasoning_tokens": 9})
            return ("ok", "stop", 1, {})

        with mock.patch.object(llm, "MODELS", ["m-empty", "m-good"]), \
                mock.patch.object(llm, "_once", side_effect=fake_once):
            out = llm._chat_local(None, [], 100, 5, budget_seconds=60)
        self.assertEqual(out, "ok")
        self.assertEqual(calls, ["m-empty", "m-good"])

    def test_all_models_empty_raises(self):
        with mock.patch.object(llm, "MODELS", ["m-a", "m-b"]), \
                mock.patch.object(llm, "_once", return_value=("", "stop", 0, {})):
            with self.assertRaises(RuntimeError) as ctx:
                llm._chat_local(None, [], 100, 5, budget_seconds=60)
        self.assertIn("local gateway models exhausted", str(ctx.exception))


class ChatFallbackTest(unittest.TestCase):
    def test_http_error_body_included(self):
        with mock.patch.object(llm, "_once", side_effect=_http_error(500, b"fallback boom")):
            with self.assertRaises(RuntimeError) as ctx:
                llm._chat_fallback(CFG, [], 100, 5)
        self.assertIn("fallback endpoint failed", str(ctx.exception))
        self.assertIn("fallback boom", str(ctx.exception))

    def test_http_error_with_unreadable_body(self):
        err = _UnreadableBodyError("http://x", 502, "bad", {}, None)
        with mock.patch.object(llm, "_once", side_effect=err):
            with self.assertRaises(RuntimeError) as ctx:
                llm._chat_fallback(CFG, [], 100, 5)
        self.assertIn("fallback endpoint failed", str(ctx.exception))

    def test_empty_length_retries_with_doubled_budget(self):
        budgets = []

        def fake_once(model, messages, max_tokens, timeout, base_url=None, api_key=None):
            budgets.append(max_tokens)
            if max_tokens == 100:
                return ("", "length", 30, {"reasoning_tokens": 30})
            return ("fallback text", "stop", 5, {})

        with mock.patch.object(llm, "_once", side_effect=fake_once):
            out = llm._chat_fallback(CFG, [], 100, 5)
        self.assertEqual(out, "fallback text")
        self.assertEqual(budgets, [100, 200])

    def test_empty_stop_raises(self):
        with mock.patch.object(llm, "_once", return_value=("", "stop", 0, {})):
            with self.assertRaises(RuntimeError) as ctx:
                llm._chat_fallback(CFG, [], 100, 5)
        self.assertIn("returned empty", str(ctx.exception))

    def test_length_twice_exhausts_retries(self):
        with mock.patch.object(llm, "_once",
                               return_value=("", "length", 0, {"reasoning_tokens": 0})):
            with self.assertRaises(RuntimeError) as ctx:
                llm._chat_fallback(CFG, [], 100, 5)
        self.assertIn("fallback endpoint failed", str(ctx.exception))


class ChatMessagesFallbackTest(unittest.TestCase):
    MSG = [{"role": "user", "content": "hi"}]

    def test_local_failure_without_fallback_raises_local_error(self):
        with mock.patch.object(llm, "_chat_local", side_effect=RuntimeError("local down")), \
                mock.patch.object(llm, "fallback_config", return_value=None):
            with self.assertRaises(RuntimeError) as ctx:
                llm._chat_messages(self.MSG)
        self.assertEqual(str(ctx.exception), "local down")

    def test_local_failure_uses_fallback_when_configured(self):
        with mock.patch.object(llm, "_chat_local", side_effect=RuntimeError("local down")), \
                mock.patch.object(llm, "fallback_config", return_value=CFG), \
                mock.patch.object(llm, "_chat_fallback", return_value="from fallback"):
            self.assertEqual(llm._chat_messages(self.MSG), "from fallback")

    def test_local_and_fallback_failure_reports_both(self):
        with mock.patch.object(llm, "_chat_local", side_effect=RuntimeError("local down")), \
                mock.patch.object(llm, "fallback_config", return_value=CFG), \
                mock.patch.object(llm, "_chat_fallback", side_effect=RuntimeError("fb down")):
            with self.assertRaises(RuntimeError) as ctx:
                llm._chat_messages(self.MSG)
        msg = str(ctx.exception)
        self.assertIn("all endpoints failed", msg)
        self.assertIn("local down", msg)
        self.assertIn("fb down", msg)


class LlmMiscTest(unittest.TestCase):
    def test_record_ok_unknown_model_is_noop(self):
        llm.reset_circuit()
        llm._record_ok("never-failed-model")

    def test_daily_token_budget_invalid_value_is_zero(self):
        with mock.patch.dict(os.environ, {"GEOINTEL_LLM_DAILY_TOKENS": "not-a-number"}):
            self.assertEqual(llm.daily_token_budget(), 0)

    def test_llm_stats_returns_empty_when_store_fails(self):
        import store
        with mock.patch.object(store, "llm_stats", side_effect=RuntimeError("db down")):
            self.assertEqual(llm.llm_stats(7), {})

    def test_scan_json_handles_escaped_quotes(self):
        self.assertEqual(llm.extract_json_block('{"t": "a\\"b", "n": 1}'),
                         {"t": 'a"b', "n": 1})

    def test_extract_json_block_empty_text_is_none(self):
        self.assertIsNone(llm.extract_json_block(""))

    def test_dead_letter_write_failure_is_swallowed(self):
        import store
        with mock.patch.object(store, "add_dead_letter", side_effect=OSError("disk full")):
            llm._dead_letter("k", "payload", "reason")

    def test_main_prints_stats_and_dead_letters(self):
        stats = {"days": 7, "calls": 3, "tokens": 100, "failures": 1,
                 "avg_latency_ms": 12,
                 "by_model": [{"model": "m1", "calls": 2, "tokens": 50, "failures": 1},
                              {"model": None, "calls": 1, "tokens": 50, "failures": 0}]}
        buf = io.StringIO()
        with mock.patch.object(llm, "llm_stats", return_value=stats), \
                mock.patch("store.dead_letter_count", return_value=2), \
                contextlib.redirect_stdout(buf):
            rc = llm._main(["--days", "7"])
        out = buf.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn("3 次调用", out)
        self.assertIn("(未记录)", out)
        self.assertIn("死信", out)

    def test_main_reports_unavailable_ledger(self):
        buf = io.StringIO()
        with mock.patch.object(llm, "llm_stats", return_value={}), \
                contextlib.redirect_stdout(buf):
            rc = llm._main([])
        self.assertEqual(rc, 1)
        self.assertIn("账本不可用", buf.getvalue())

    def test_main_tolerates_dead_letter_count_failure(self):
        stats = {"days": 1, "calls": 0, "tokens": 0, "failures": 0,
                 "avg_latency_ms": 0, "by_model": []}
        buf = io.StringIO()
        with mock.patch.object(llm, "llm_stats", return_value=stats), \
                mock.patch("store.dead_letter_count", side_effect=RuntimeError("no table")), \
                contextlib.redirect_stdout(buf):
            rc = llm._main(["--days", "1"])
        self.assertEqual(rc, 0)
        self.assertNotIn("死信", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
