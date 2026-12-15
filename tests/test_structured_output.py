"""结构化输出修复重试（复用 PR #68 complete_json 的思路）。

覆盖：
- 第一次不合规、把错误回灌后修好 → 只多一次调用，不从头重问
- 多轮仍不合规 → 抛 StructuredOutputError，并写死信留证原始输出
- 完全取不到 JSON → 修复提示里明确要求只输出 JSON
- check=None → 只要求能解析成 JSON
- return_raw → 同时拿到模型原文（decide 要用它算接地分）
- 离线闸门：GEOINTEL_LLM_OFFLINE=1 时 _post 立刻报错，不会真连网关
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import llm  # noqa: E402
import store  # noqa: E402

GOOD = '```json\n{"scenarios": [1, 2], "triggers": [1]}\n```\n\n# 正文\n'
BAD_SHAPE = '```json\n{"scenarios": [1]}\n```\n\n# 正文\n'
NO_JSON = "我觉得这个问题的答案很复杂，不给 JSON。"


def ok_check(data):
    if isinstance(data, dict) and len(data.get("scenarios") or []) >= 2 \
            and data.get("triggers"):
        return True, ""
    return False, "需要至少 2 个情景和至少 1 个触发条件"


class ChatJsonRepairTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {
            "GEOINTEL_LOG_LEVEL": "off",
            "GEOINTEL_LLM_LEDGER": "off",
        }, clear=False)
        env.start()
        self.addCleanup(env.stop)
        db = mock.patch.object(store, "DB", os.path.join(self.tmp.name, "dl.db"))
        db.start()
        self.addCleanup(db.stop)
        llm.reset_circuit()
        self.addCleanup(llm.reset_circuit)

    def _patch_replies(self, *replies):
        """按顺序返回 replies；返回假函数本身（含 .calls），便于断言调用与消息。

        注意不能用 mock.patch 当上下文管理器取返回值——那拿到的是 MagicMock，
        属性会被自动造出来，断言会「过」在假对象上。
        """
        seq = list(replies)

        def fake(messages, model=None, timeout=None, max_tokens=None):
            fake.calls.append(messages)
            return seq.pop(0) if len(seq) > 1 else seq[0]

        fake.calls = []
        patcher = mock.patch.object(llm, "_chat_messages", new=fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        return fake

    def _dead_letters(self):
        con = store.connect()
        try:
            return con.execute(
                "SELECT kind,payload,reason FROM dead_letters ORDER BY id").fetchall()
        finally:
            con.close()

    def test_repairs_on_second_attempt(self):
        fake = self._patch_replies(BAD_SHAPE, GOOD)
        data = llm.chat_json("q", system="s", check=ok_check,
                             repair_attempts=2, kind="decide.meta")
        self.assertEqual(data["scenarios"], [1, 2])
        self.assertEqual(len(fake.calls), 2)
        # 第二次调用必须带上「上一稿 + 校验原因」，而不是重发原 prompt
        msgs = fake.calls[-1]
        self.assertEqual([m["role"] for m in msgs], ["system", "user", "assistant", "user"])
        self.assertIn("情景", msgs[-1]["content"])
        self.assertIn("JSON", msgs[-1]["content"])
        self.assertEqual(self._dead_letters(), [])

    def test_gives_up_and_writes_dead_letter(self):
        fake = self._patch_replies(BAD_SHAPE)
        with self.assertRaises(llm.StructuredOutputError) as ctx:
            llm.chat_json("q", check=ok_check, repair_attempts=2, kind="decide.meta")
        self.assertEqual(len(fake.calls), 3)          # 首次 + 2 次修复
        self.assertIn("2 个情景", str(ctx.exception))
        rows = self._dead_letters()
        self.assertEqual(len(rows), 1)
        kind, payload, reason = rows[0]
        self.assertEqual(kind, "decide.meta")
        self.assertIn("scenarios", payload)            # 原始输出留证
        self.assertIn("情景", reason)

    def test_no_json_asks_for_json_only(self):
        fake = self._patch_replies(NO_JSON, GOOD)
        data = llm.chat_json("q", repair_attempts=1)
        self.assertEqual(data["scenarios"], [1, 2])
        self.assertIn("JSON", fake.calls[-1][-1]["content"])

    def test_without_check_only_requires_parseable_json(self):
        loose = '{"anything": 1}'
        fake = self._patch_replies(loose)
        data = llm.chat_json("q")
        self.assertEqual(data, {"anything": 1})
        self.assertEqual(len(fake.calls), 1)

    def test_return_raw_gives_model_text(self):
        self._patch_replies(GOOD)
        data, raw = llm.chat_json("q", return_raw=True)
        self.assertEqual(data["scenarios"], [1, 2])
        self.assertIn("# 正文", raw)

    def test_extract_handles_multiple_objects(self):
        # 旧的贪婪正则在出现两个对象时会整体失败
        self.assertEqual(llm.extract_json_block('{"a": 1} 然后 {"b": 2}'), {"a": 1})
        self.assertEqual(llm.extract_json_block('[1, 2]'), [1, 2])
        self.assertEqual(llm.extract_json_block('{"t": "a{b}c"}'), {"t": "a{b}c"})
        self.assertIsNone(llm.extract_json_block("没有 JSON"))

    def test_extract_tolerates_trailing_comma(self):
        # 模型常写 {"a": 1,}；尾逗号容错不能让真正非法的输入也被「救活」
        self.assertEqual(llm.extract_json_block('{"a": 1,}'), {"a": 1})
        self.assertEqual(llm.extract_json_block("[1, 2, ]"), [1, 2])
        self.assertEqual(llm.extract_json_block('{"a": [1,]}'), {"a": [1]})
        self.assertIsNone(llm.extract_json_block("{oops}"))


class OfflineGuardTest(unittest.TestCase):
    def test_offline_blocks_http_immediately(self):
        with mock.patch.dict(os.environ, {"GEOINTEL_LLM_OFFLINE": "1"}, clear=False):
            with self.assertRaises(RuntimeError) as ctx:
                llm._post("http://example.invalid/v1/chat/completions", {}, {}, 5)
        self.assertIn("offline", str(ctx.exception).lower())

    def test_offline_accepts_falsy_values(self):
        for value in ("0", "off", "false", "", "no"):
            with mock.patch.dict(os.environ, {"GEOINTEL_LLM_OFFLINE": value}, clear=False):
                self.assertFalse(llm._offline(), value)


if __name__ == "__main__":
    unittest.main()