"""KB 批处理工具的结构化调用：kb_enrich / kb_plain 接 llm.chat_json。

这两个模块原来「JSON 解析失败就丢弃该词条」——一次完整 LLM 调用白花，
且没有任何线索说明模型错在哪。接上 chat_json 后校验原因会回灌让模型改一次。
这里覆盖判据、归一化、失败语义（跳过而不中断整批）。
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import kb_enrich  # noqa: E402
import kb_plain  # noqa: E402

CLEAN = "它衡量的是标的变动速度本身如何变化，数值越大表示越敏感。"
CLEAN2 = "它衡量的是变动速度再变化一次的量，数值越大越敏感。"
REF = {"slug": "t-gamma", "title_zh": "伽马", "title_en": "gamma",
       "definition": "期权 delta 对标的价格的二阶导数"}


class KbEnrichCheckTest(unittest.TestCase):
    def test_check_accepts_string_field(self):
        self.assertEqual(kb_enrich._check({"caveat": "误区"}), (True, ""))
        self.assertEqual(kb_enrich._check({"formula": ""}), (True, ""))

    def test_check_rejects_non_object_and_non_string(self):
        ok, reason = kb_enrich._check(["not", "a", "dict"])
        self.assertFalse(ok)
        self.assertIn("JSON 对象", reason)
        ok, reason = kb_enrich._check({"caveat": 3, "formula": None})
        self.assertFalse(ok)
        self.assertIn("caveat", reason)

    def test_normalize_strips_and_blanks_missing(self):
        out = kb_enrich._normalize({"caveat": "  别混淆  ", "formula": 5})
        self.assertEqual(out, {"caveat": "别混淆", "formula": ""})


class KbEnrichDraftTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "drafts.jsonl")

    def _draft(self, fake, need_cav=True, need_f=False):
        ref = dict(REF, slug="t-a")
        with mock.patch.object(kb_enrich, "targets",
                               return_value=[(ref, need_cav, need_f)]):
            return kb_enrich.draft(set(), chat_json=fake, path=self.path)

    def test_writes_only_requested_fields(self):
        def fake(*_a, **_k):
            return {"caveat": " 别把 gamma 当 delta ", "formula": "x"}
        self.assertEqual(self._draft(fake, need_cav=True, need_f=False), 1)
        with io.open(self.path, encoding="utf-8") as f:
            rec = json.loads(f.read().strip())
        self.assertEqual(rec["caveat"], "别把 gamma 当 delta")
        self.assertEqual(rec["formula"], "")   # 没要求公式就不写
        self.assertEqual(rec["slug"], "t-a")

    def test_failure_skips_item_without_aborting(self):
        def fake(*_a, **_k):
            raise RuntimeError("structured output failed")
        # 跳过时 kb_enrich 会往 stderr 打一行 skip；这里收掉，免得污染 CI 输出
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self._draft(fake), 0)
        content = ""
        if os.path.exists(self.path):
            with io.open(self.path, encoding="utf-8") as f:
                content = f.read().strip()
        self.assertEqual(content, "")   # 失败的词条不落草稿，下次可重跑

    def test_passes_kind_and_check(self):
        seen = {}

        def fake(prompt, **kwargs):
            seen.update(kwargs)
            return {"caveat": "x", "formula": ""}
        self._draft(fake)
        self.assertEqual(seen["kind"], "kb.enrich")
        self.assertIs(seen["check"], kb_enrich._check)
        self.assertEqual(seen["repair_attempts"], 1)


class KbPlainVerdictTest(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {"GEOINTEL_LOG_LEVEL": "off"}, clear=False)
        env.start()
        self.addCleanup(env.stop)

    def test_check_requires_bool_ok(self):
        self.assertEqual(kb_plain._verdict_check({"ok": True}), (True, ""))
        ok, reason = kb_plain._verdict_check({"ok": "yes"})
        self.assertFalse(ok)
        self.assertIn("true 或 false", reason)
        ok, reason = kb_plain._verdict_check({"problem": "x"})
        self.assertFalse(ok)

    def test_ask_verdict_returns_pair(self):
        def fake(*_a, **_k):
            return {"ok": False, "problem": "  因果方向反了  "}
        self.assertEqual(kb_plain.ask_verdict(fake, REF, CLEAN, "m1"),
                         (False, "因果方向反了"))

    def test_ask_verdict_none_when_repair_gives_up(self):
        def fake(*_a, **_k):
            raise RuntimeError("structured output failed after 2 attempts")
        self.assertIsNone(kb_plain.ask_verdict(fake, REF, CLEAN, "m1"))

    def test_ask_verdict_passes_review_model_and_kind(self):
        seen = {}

        def fake(prompt, **kwargs):
            seen.update(kwargs)
            return {"ok": True, "problem": ""}
        kb_plain.ask_verdict(fake, REF, CLEAN, "review-model-x")
        self.assertEqual(seen["model"], "review-model-x")
        self.assertEqual(seen["kind"], "kb.plain.verdict")
        self.assertIs(seen["check"], kb_plain._verdict_check)


class KbPlainWriteOneTest(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {"GEOINTEL_LOG_LEVEL": "off"}, clear=False)
        env.start()
        self.addCleanup(env.stop)

    def _write(self, verdicts, texts=None):
        texts = list(texts or [CLEAN, CLEAN2])
        calls = {"chat": 0, "verdict": 0}

        def chat(*_a, **_k):
            calls["chat"] += 1
            return texts[min(calls["chat"] - 1, len(texts) - 1)]

        def chat_json(*_a, **_k):
            calls["verdict"] += 1
            v = verdicts[min(calls["verdict"] - 1, len(verdicts) - 1)]
            if isinstance(v, Exception):
                raise v
            return v

        return kb_plain.write_one(REF, chat, chat_json=chat_json), calls

    def test_pass_verdict_no_unverified(self):
        (text, issues), calls = self._write([{"ok": True, "problem": ""}])
        self.assertEqual(text, CLEAN)
        self.assertEqual(issues, [])
        self.assertNotIn("unverified", issues)
        self.assertEqual(calls["chat"], 1)   # 通过就不重写

    def test_reject_triggers_one_rewrite(self):
        (text, issues), calls = self._write(
            [{"ok": False, "problem": "因果方向反了"}])
        self.assertIn("inaccurate:因果方向反了", issues)
        self.assertEqual(calls["chat"], 2)   # 原写 + 重写一次
        self.assertEqual(calls["verdict"], 2)

    def test_unparsable_verdict_marks_unverified(self):
        (text, issues), _ = self._write([RuntimeError("give up")])
        self.assertEqual(text, CLEAN)
        self.assertIn("unverified", issues)

    def test_hard_rule_issue_triggers_rewrite_even_if_verdict_ok(self):
        # 模型通过审校但用了禁词：仍要重写一次（硬规则不依赖审校）
        bad = "简单来说，它衡量的是变动速度如何变化，数值越大越敏感。"
        (text, issues), calls = self._write([{"ok": True, "problem": ""}],
                                            texts=[bad, CLEAN2])
        self.assertEqual(calls["chat"], 2)
        self.assertEqual(text, CLEAN2)
        self.assertEqual(issues, [])   # 重写后已干净


if __name__ == "__main__":
    unittest.main()