"""决策备忘录题目池：每题做满 2 版退役 + 池空自动补题。"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import decide  # noqa: E402
import question_pool  # noqa: E402

QS = {"questions": [
    {"question": "旧问题 A：美元兑人民币是否破 7.0，未来 90 天如何演化", "slug": "q-a",
     "days": 30, "horizon": 90, "items": 40, "pillar": "fx"},
    {"question": "旧问题 B：美国高收益利差是否走阔到 4pp 以上", "slug": "q-b",
     "days": 30, "horizon": 90, "items": 40, "pillar": "credit"},
]}


class MemoCountsTest(unittest.TestCase):
    def test_counts_by_slug(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("2026-12-01-q-a.json", "2026-12-02-q-a.json",
                         "2026-12-20-q-b.json", "notes.txt"):
                open(os.path.join(d, name), "w").close()
            self.assertEqual(decide.memo_counts(d), {"q-a": 2, "q-b": 1})


class RotateRetireTest(unittest.TestCase):
    def _run(self, files, qs=QS, replenish=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        here = tmp.name
        d = os.path.join(here, "out", "decisions")
        os.makedirs(d)
        for n in files:
            open(os.path.join(d, n), "w").close()
        path = os.path.join(here, "questions.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(qs, f, ensure_ascii=False)
        picked = {}
        old_here = decide.HERE

        def fake_run(q, out_dir, now):
            picked["slug"] = q["slug"]
            return q["slug"], True, "ok"

        decide.HERE = here
        try:
            with mock.patch.object(decide, "run_question", fake_run), \
                    mock.patch.object(decide.render, "build", lambda: None):
                if replenish is not None:
                    with mock.patch.object(question_pool, "replenish", replenish):
                        decide.run_rotate(path)
                else:
                    decide.run_rotate(path)
        finally:
            decide.HERE = old_here
        return picked.get("slug")

    def test_retired_question_is_skipped(self):
        # q-a 做过 2 次（退役），q-b 只做过 1 次 → 必须选 q-b，即使 q-a 更旧
        got = self._run(["2026-12-01-q-a.json", "2026-12-02-q-a.json",
                         "2026-12-20-q-b.json"])
        self.assertEqual(got, "q-b")

    def test_pool_exhausted_triggers_replenish(self):
        calls = {}

        def fake_replenish(path, n=5, out_dir=None):
            calls["n"] = n
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            data["questions"].append({"question": "新问题：美联储是否 1 月降息 25bp",
                                      "slug": "q-new", "days": 30, "horizon": 90,
                                      "items": 40})
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            return data["questions"][-1:]

        got = self._run(["2026-12-01-q-a.json", "2026-12-02-q-a.json",
                         "2026-12-01-q-b.json", "2026-12-02-q-b.json"],
                        replenish=fake_replenish)
        self.assertIn("n", calls)
        self.assertEqual(got, "q-new")

    def test_replenish_failure_falls_back(self):
        def boom(*a, **k):
            raise RuntimeError("llm down")

        got = self._run(["2026-12-01-q-a.json", "2026-12-02-q-a.json",
                         "2026-12-01-q-b.json", "2026-12-02-q-b.json"],
                        replenish=boom)
        # 补题失败也不能断更：退回最久没更新的题
        self.assertIn(got, ("q-a", "q-b"))


class ReplenishTest(unittest.TestCase):
    def _base(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "questions.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(QS, f, ensure_ascii=False)
        return path

    def test_replenish_validates_and_appends(self):
        path = self._base()
        seen = {}

        def fake_chat(prompt, system=None, check=None, max_tokens=0):
            bad = {"questions": [{"question": "重复 slug 的问题：美元兑人民币是否破 7.0，未来 90 天如何演化", "slug": "q-a"}]}
            ok, reason = check(bad)
            seen["bad"] = (ok, reason)
            good = {"questions": [{"question": "新问题：布伦特原油未来 90 天是否跌破 60 美元",
                                   "slug": "oil-60", "days": 30, "horizon": 90,
                                   "items": 40, "pillar": "commodities"}]}
            ok, reason = check(good)
            seen["good"] = (ok, reason)
            return good

        # replenish 内部 import store —— 直接 patch store.window
        import store as store_mod
        with mock.patch.object(store_mod, "window", lambda *a, **k: []):
            # 显式给一个不存在的台账，避免读到本机 out/signals/ledger.json 走晋升路径
            added = question_pool.replenish(
                path, n=1, chat=fake_chat,
                ledger_path=os.path.join(os.path.dirname(path), "ledger-missing.json"))
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0]["slug"], "oil-60")
        self.assertFalse(seen["bad"][0])
        self.assertIn("重复", seen["bad"][1])
        self.assertTrue(seen["good"][0])
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(len(data["questions"]), 3)
        self.assertEqual(data["questions"][-1]["slug"], "oil-60")


if __name__ == "__main__":
    unittest.main()
