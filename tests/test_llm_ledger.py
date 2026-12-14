"""LLM 调用账本与 schema 迁移（复用 PR #68 的实现）。

覆盖：
- 迁移：新库 user_version 到 2，llm_calls 建好；老库（version=0）自动升级。
- 账本：record_llm_call 落库；llm_stats 汇总 token/延迟/失败并按模型拆分。
- llm 侧：调用成功/失败都记账；账本不可用不影响调用本身。
"""
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import llm  # noqa: E402
import store  # noqa: E402


class MigrationTest(unittest.TestCase):
    def test_fresh_db_gets_schema_v2(self):
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "fresh.db")
            with mock.patch.object(store, "DB", db):
                con = store.connect()
                try:
                    ver = con.execute("PRAGMA user_version").fetchone()[0]
                    tables = {r[0] for r in con.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'")}
                finally:
                    con.close()
        self.assertEqual(ver, store.SCHEMA_VERSION)
        for t in ("llm_calls", "source_watermarks", "dead_letters"):
            self.assertIn(t, tables)

    def test_old_db_is_upgraded_in_place(self):
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "old.db")
            # 造一个真实的 v1 老库：完整 v1 schema、user_version=0（没有 v2 表）
            con = sqlite3.connect(db)
            con.executescript(store.SCHEMA)
            con.execute("PRAGMA user_version=0")
            con.execute("INSERT INTO items(id,source,title,fetched)"
                        " VALUES('a','s','旧条目','2026-12-01')")
            con.commit()
            con.close()
            with mock.patch.object(store, "DB", db):
                con = store.connect()
                try:
                    ver = con.execute("PRAGMA user_version").fetchone()[0]
                    kept = con.execute("SELECT COUNT(*) FROM items").fetchone()[0]
                    has_llm = con.execute(
                        "SELECT COUNT(*) FROM sqlite_master"
                        " WHERE type='table' AND name='llm_calls'").fetchone()[0]
                finally:
                    con.close()
        self.assertEqual(ver, store.SCHEMA_VERSION)
        self.assertEqual(kept, 1, "升级不能丢老数据")
        self.assertEqual(has_llm, 1)


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "ledger.db")
        for p in (mock.patch.object(store, "DB", self.db),
                  mock.patch.dict(os.environ, {"GEOINTEL_LLM_LEDGER": "on",
                                               "GEOINTEL_LOG_LEVEL": "off"},
                                  clear=False)):
            p.start()
            self.addCleanup(p.stop)
        llm._tokens_today = 0
        self.addCleanup(setattr, llm, "_tokens_today", 0)

    def test_record_and_stats(self):
        store.record_llm_call("local-gateway", "m1", 100, 20, 1500, True)
        store.record_llm_call("local-gateway", "m1", 200, 40, 500, False, "boom")
        store.record_llm_call("local-gateway", "m2", 50, 10, 250, True)
        stats = store.llm_stats(days=7)
        self.assertEqual(stats["calls"], 3)
        self.assertEqual(stats["tokens"], 100 + 20 + 200 + 40 + 50 + 10)
        self.assertEqual(stats["failures"], 1)
        self.assertEqual(stats["avg_latency_ms"], round((1500 + 500 + 250) / 3))
        by_model = {m["model"]: m for m in stats["by_model"]}
        self.assertEqual(by_model["m1"]["calls"], 2)
        self.assertEqual(by_model["m1"]["tokens"], 360)
        self.assertEqual(by_model["m1"]["failures"], 1)
        self.assertEqual(by_model["m2"]["calls"], 1)

    def test_stats_empty_db_is_zero_not_error(self):
        stats = store.llm_stats(days=7)
        self.assertEqual(stats["calls"], 0)
        self.assertEqual(stats["tokens"], 0)
        self.assertEqual(stats["by_model"], [])

    def test_llm_writes_ledger_on_success_and_failure(self):
        # 成功一次
        with mock.patch.object(llm, "_once",
                              return_value=("ok", "stop", 12,
                                            {"prompt_tokens": 34})):
            self.assertEqual(llm._chat_local("m-ok", [], 100, 5, budget_seconds=60), "ok")
        # 失败一次（单模型，避免轮转干扰）
        with mock.patch.object(llm, "_once", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                llm._chat_local("m-bad", [], 100, 5, budget_seconds=60)
        con = sqlite3.connect(self.db)
        try:
            rows = con.execute(
                "SELECT model,prompt_tokens,completion_tokens,ok FROM llm_calls"
                " ORDER BY id").fetchall()
        finally:
            con.close()
        self.assertEqual(rows, [("m-ok", 34, 12, 1), ("m-bad", 0, 0, 0)])
        self.assertEqual(llm._tokens_today, 34 + 12)

    def test_ledger_failure_does_not_break_call(self):
        # 账本库不可写：调用必须照常返回
        with mock.patch.object(store, "DB", os.path.join(self.tmp.name, "nope", "x.db")), \
             mock.patch.object(store, "record_llm_call", side_effect=OSError("disk full")), \
             mock.patch.object(llm, "_once", return_value=("ok", "stop", 1, {})):
            self.assertEqual(llm._chat_local("m", [], 10, 5, budget_seconds=60), "ok")

    def test_daily_token_budget_blocks_when_exceeded(self):
        with mock.patch.dict(os.environ, {"GEOINTEL_LLM_DAILY_TOKENS": "100"}):
            llm._tokens_today = 0
            self.assertTrue(llm.budget_left())
            with mock.patch.object(llm, "_once",
                                   return_value=("ok", "stop", 50, {"prompt_tokens": 60})):
                llm._chat_local("m", [], 100, 5, budget_seconds=60)  # 累计 110 > 100
            self.assertFalse(llm.budget_left())
            with self.assertRaises(RuntimeError) as ctx:
                llm._chat_local("m", [], 100, 5, budget_seconds=60)
            self.assertIn("budget exhausted", str(ctx.exception))

    def test_ledger_off_writes_nothing(self):
        with mock.patch.dict(os.environ, {"GEOINTEL_LLM_LEDGER": "off"}):
            with mock.patch.object(llm, "_once", return_value=("ok", "stop", 5, {})):
                llm._chat_local("m", [], 10, 5, budget_seconds=60)
        # 账本关闭时不会建库，这里用 store.connect() 确保表存在再查
        con = store.connect()
        try:
            n = con.execute("SELECT COUNT(*) FROM llm_calls").fetchone()[0]
        finally:
            con.close()
        self.assertEqual(n, 0)


if __name__ == "__main__":
    unittest.main()