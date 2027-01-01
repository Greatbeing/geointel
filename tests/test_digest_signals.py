"""digest 独立第二次 LLM 调用抽 signals（决策①③：正文 TEMPLATE 不动 / 失败隔离 / 台账续报关闭 / 回填）。"""
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import claims  # noqa: E402
import digest  # noqa: E402
import jsonio  # noqa: E402
import llm  # noqa: E402
import signals  # noqa: E402

HEADINGS = ["## 今日要点", "## 区域动态", "## 技术与产业", "## 金融与政策", "## 值得跟踪的信号"]

# 改造前 TEMPLATE 的 5 节正文（一字不动的回归锚点）
ORIGINAL_SECTIONS = """## 今日要点
5 条，每条一句话，句末用（来源）标注。

## 区域动态
按 亚太 / 欧洲 / 中东 / 非洲 / 美洲 分组，有材料的组写 2–4 条；没有材料的组写「材料不足」。

## 技术与产业
3–6 条，聚焦半导体、AI、能源、供应链等有实际进展的事件。

## 金融与政策
3–6 条，聚焦央行、监管、贸易政策、资本流动。

## 值得跟踪的信号
3 条。每条写：现象 → 为什么值得跟踪 → 下一步看什么可观测指标（具体到能查的数据或事件）。"""

SECTIONS = (
    "## 今日要点\n"
    "- 要点一（Reuters，2026-12-18）。\n\n"
    "## 区域动态\n"
    "**亚太**\n- 动态一。\n\n"
    "## 技术与产业\n"
    "- 产业一。\n\n"
    "## 金融与政策\n"
    "- 政策一。\n\n"
    "## 值得跟踪的信号\n"
    "- 信号一：现象 → 为什么值得跟踪 → 下一步看什么。\n"
)

SIGNAL_PAYLOAD = {
    "signals": [
        {
            "title": "日本央行加息路径",
            "pillar": "monetary",
            "phenomenon": "日本央行上调政策利率",
            "why": "影响日元与全球利率",
            "watch": "看下一期工资谈判与 CPI",
            "evidence": [1, 2],
            "watch_rule": {"series": "DGS10", "op": ">=", "value": 5.0,
                           "date": "2027-01-31"},
        },
        {
            "title": "航运袭击常态化",
            "pillar": "trade_geo",
            "phenomenon": "多起船只遇袭",
            "why": "保险费率与运价",
            "watch": "看红海通行量",
            "evidence": [3],
            "watch_rule": {"series": "NOT_A_SERIES", "op": ">=", "value": 1,
                           "date": "2027-01-31"},
        },
    ]
}


def _ledger_row(sid, title, pillar, last_seen, watch, status="open", **kw):
    row = {
        "id": sid, "title": title, "pillar": pillar,
        "phenomenon": "旧现象", "why": "旧理由", "watch": watch,
        "watch_rule": None,
        "evidence": [{"link": "https://e.com/old", "title": "old", "source": "ft",
                      "published": "2026-12-18T10:00:00Z"}],
        "first_seen": last_seen, "last_seen": last_seen, "days_seen": 1,
        "status": status, "question_slug": None, "closed_reason": None,
    }
    row.update(kw)
    return row


def _items(n=3):
    return [
        {
            "id": f"id-{i}",
            "title": f"Item {i}",
            "source": "ft" if i % 2 else "boj",
            "link": f"https://e.com/{i}",
            "published": "2026-12-18T10:00:00Z",
            "category": "macro_policy",
            "summary": f"summary {i}",
            "weight": 1.0,
        }
        for i in range(1, n + 1)
    ]


class DigestSignalsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out_dir = os.path.join(self.tmp.name, "out", "digest")
        self.ledger_path = os.path.join(self.tmp.name, "out", "signals", "ledger.json")
        self.main_prompt = ""
        self.extract_calls = []

    def tearDown(self):
        self.tmp.cleanup()

    def _fake_chat_json(self, payload=None, exc=None):
        def fake(prompt, system=None, check=None, **kw):
            self.extract_calls.append({"prompt": prompt, "system": system, "kw": kw})
            if exc is not None:
                raise exc
            data = payload
            if check is not None:
                ok, reason = check(data)
                if not ok:
                    raise llm.StructuredOutputError("check rejected: %s" % reason)
            return data
        return fake

    def _run(self, body, payload=None, exc=None, raw=None):
        raw = raw if raw is not None else _items()
        warns = []
        argv = ["digest.py", "--out-dir", self.out_dir]
        buf = io.StringIO()
        fake_json = self._fake_chat_json(payload=payload, exc=exc)
        with mock.patch.object(digest.store, "recent", return_value=raw), \
                mock.patch.object(digest.store, "stats",
                                  return_value={"total": len(raw), "last_24h": len(raw)}), \
                mock.patch.object(digest.llm, "chat", return_value=body) as chat_mock, \
                mock.patch.object(llm, "chat_json", side_effect=fake_json), \
                mock.patch.object(digest.market_collect, "ensure_fresh"), \
                mock.patch.object(digest.market_collect, "dashboard_strip", return_value=""), \
                mock.patch.object(digest.render, "build"), \
                mock.patch.object(digest, "latest_run_health", return_value=None), \
                mock.patch.object(claims, "extract_items", return_value=(0, [])), \
                mock.patch.object(digest.log, "warn",
                                  side_effect=lambda msg, **kw: warns.append(msg)), \
                mock.patch.object(sys, "argv", argv), \
                contextlib.redirect_stdout(buf):
            rc = digest.main()
        self.assertEqual(chat_mock.call_count, 1)
        self.main_prompt = chat_mock.call_args[0][0]
        names = sorted(os.listdir(self.out_dir))
        md_files = [n for n in names if n.endswith(".md")]
        json_files = [n for n in names if n.endswith(".json")]
        self.assertEqual(len(md_files), 1)
        self.assertEqual(len(json_files), 1)
        day = md_files[0][:-3]
        with open(os.path.join(self.out_dir, md_files[0]), encoding="utf-8") as f:
            md_text = f.read()
        with open(os.path.join(self.out_dir, json_files[0]), encoding="utf-8") as f:
            meta = json.load(f)
        return rc, day, md_text, meta, warns

    def _headings(self, md_text):
        return [ln for ln in md_text.splitlines() if ln.startswith("## ")]

    def test_main_template_unchanged_without_signals_or_ledger_instructions(self):
        self.assertIn(ORIGINAL_SECTIONS, digest.TEMPLATE)
        self.assertEqual(
            [ln for ln in digest.TEMPLATE.splitlines() if ln.startswith("## ")], HEADINGS)
        formatted = digest.build_prompt(24, _items())
        for needle in ("signals", "ledger_id", "近 14 天台账", "```json", "watch_rule"):
            self.assertNotIn(needle, formatted)

    def test_independent_second_call_lands_in_meta_and_ledger(self):
        rc, day, md_text, meta, warns = self._run(SECTIONS, payload=SIGNAL_PAYLOAD)
        self.assertEqual(rc, 0)
        self.assertEqual(warns, [])
        # 正文 md 就是模型原文（无 JSON 块、5 个 ## 标题与改造前一致）
        self.assertEqual(self._headings(md_text), HEADINGS)
        self.assertNotIn("```", md_text)
        self.assertIn("信号一：现象", md_text)
        # 正文 prompt 不含台账/信号指令；抽取是独立的第二次调用（短超时、单次不重试）
        self.assertNotIn("signals", self.main_prompt)
        self.assertNotIn("近 14 天台账", self.main_prompt)
        self.assertEqual(len(self.extract_calls), 1)
        call = self.extract_calls[0]
        self.assertEqual(call["kw"]["timeout"], signals.EXTRACT_TIMEOUT)
        self.assertLessEqual(call["kw"]["timeout"], 180)
        self.assertEqual(call["kw"]["max_tokens"], signals.EXTRACT_MAX_TOKENS)
        self.assertEqual(call["kw"]["repair_attempts"], 0)
        self.assertEqual(call["kw"]["kind"], "digest.signals")
        eprompt = call["prompt"]
        self.assertIn("[1] (ft · 2026-12-18) Item 1 | https://e.com/1", eprompt)
        self.assertIn("今日简报「值得跟踪的信号」原文", eprompt)
        self.assertIn("信号一：现象", eprompt)
        self.assertIn("近 14 天台账信号（status=open）：无", eprompt)
        # meta.items 补了 id；meta.signals 是归一化结果
        self.assertEqual(meta["items"][0]["id"], "id-1")
        sigs = meta["signals"]
        self.assertEqual(len(sigs), 2)
        first, second = sigs
        self.assertEqual(first["id"], signals.signal_id("monetary", "日本央行加息路径"))
        self.assertEqual(first["pillar"], "monetary")
        self.assertEqual([e["link"] for e in first["evidence"]],
                         ["https://e.com/1", "https://e.com/2"])
        self.assertEqual(first["evidence"][0]["source"], "ft")
        self.assertEqual(first["evidence"][0]["published"], "2026-12-18T10:00:00Z")
        self.assertEqual(first["evidence"][0]["item_id"], "id-1")
        self.assertEqual(first["watch_rule"], {"series": "DGS10", "op": ">=",
                                               "value": 5.0, "date": "2027-01-31"})
        # 非白名单 series 只丢该 rule，信号本身保留
        self.assertEqual(second["id"], signals.signal_id("trade_geo", "航运袭击常态化"))
        self.assertIsNone(second["watch_rule"])
        self.assertEqual([e["link"] for e in second["evidence"]], ["https://e.com/3"])
        # 台账同日合并：新条目 first_seen=last_seen=day, days_seen=1
        ledger = jsonio.load_json(self.ledger_path)
        self.assertEqual([r["id"] for r in ledger["signals"]],
                         [first["id"], second["id"]])
        row = ledger["signals"][0]
        self.assertEqual(row["first_seen"], day)
        self.assertEqual(row["last_seen"], day)
        self.assertEqual(row["days_seen"], 1)
        self.assertEqual(row["status"], "open")

    def test_extract_failure_degrades_but_still_writes_md(self):
        rc, day, md_text, meta, warns = self._run(
            SECTIONS, exc=RuntimeError("gateway budget exhausted"))
        self.assertEqual(rc, 0)
        self.assertEqual(meta["signals"], [])
        self.assertEqual(self._headings(md_text), HEADINGS)
        self.assertIn("今日要点", md_text)
        self.assertIn("digest.signals_failed", warns)
        self.assertEqual(len(self.extract_calls), 1)
        # 抽取失败不写台账
        self.assertFalse(os.path.exists(self.ledger_path))

    def test_empty_payload_rejected_by_check_and_degrades(self):
        rc, _day, md_text, meta, warns = self._run(SECTIONS, payload={"signals": []})
        self.assertEqual(rc, 0)
        self.assertEqual(meta["signals"], [])
        self.assertEqual(self._headings(md_text), HEADINGS)
        self.assertIn("digest.signals_failed", warns)

    def test_all_invalid_signals_degrade_to_empty_with_warn(self):
        payload = {"signals": [
            {"title": "x", "pillar": "offtopic", "watch": "w", "evidence": [1]},
            {"title": "y", "pillar": "rates", "watch": "", "evidence": [1]},
        ]}
        rc, _day, _md, meta, warns = self._run(SECTIONS, payload=payload)
        self.assertEqual(rc, 0)
        self.assertEqual(meta["signals"], [])
        self.assertIn("signals.invalid", warns)
        self.assertIn("digest.signals_empty", warns)

    def test_ledger_injected_into_extract_prompt_and_continue_close_merged(self):
        today = datetime.now(timezone.utc).date()

        def d(n):
            return (today - timedelta(days=n)).isoformat()

        recent_id = signals.signal_id("monetary", "日本央行加息路径")
        closing_id = signals.signal_id("trade_geo", "航运袭击常态化")
        old_id = signals.signal_id("rates", "过期信号")
        closed_id = signals.signal_id("fx", "已关闭信号")
        rows = [
            _ledger_row(recent_id, "日本央行加息路径", "monetary", d(2),
                        "看工资谈判", days_seen=2),
            _ledger_row(closing_id, "航运袭击常态化", "trade_geo", d(1),
                        "看红海通行量", days_seen=3),
            _ledger_row(old_id, "过期信号", "rates", d(20), "过期观察"),
            _ledger_row(closed_id, "已关闭信号", "fx", d(1), "已关观察",
                        status="closed", closed_reason="旧"),
        ]
        signals.save_ledger(self.ledger_path, {"version": 1, "signals": rows})
        payload = {"signals": [
            {"action": "continue", "ledger_id": recent_id,
             "title": "日本央行加息路径", "pillar": "monetary",
             "phenomenon": "新现象", "why": "新理由", "watch": "看下次会议",
             "evidence": [1]},
            {"action": "close", "ledger_id": closing_id,
             "title": "航运袭击常态化", "pillar": "trade_geo",
             "why": "袭击频率回落", "evidence": [2]},
            {"action": "close", "ledger_id": "nope", "title": "x",
             "pillar": "rates", "why": "r", "evidence": [1]},
            {"action": "new", "title": "全新的信号", "pillar": "fx",
             "phenomenon": "新", "why": "新", "watch": "看汇率", "evidence": [3]},
        ]}
        rc, day, md_text, meta, warns = self._run(SECTIONS, payload=payload)
        self.assertEqual(rc, 0)
        self.assertEqual(self._headings(md_text), HEADINGS)
        # 正文 prompt 不含台账；台账注入的是独立抽取调用的 prompt
        self.assertNotIn("近 14 天台账信号", self.main_prompt)
        self.assertNotIn(recent_id, self.main_prompt)
        prompt = self.extract_calls[0]["prompt"]
        self.assertIn("近 14 天台账信号", prompt)
        self.assertIn(f"- {recent_id} | 日本央行加息路径 | 看工资谈判", prompt)
        self.assertIn(f"- {closing_id} | 航运袭击常态化 | 看红海通行量", prompt)
        self.assertNotIn(old_id, prompt)
        self.assertNotIn(closed_id, prompt)
        self.assertIn("action=continue", prompt)
        self.assertIn("action=close", prompt)
        # meta.signals：3 条合格（未知 id 的 close 被拒）
        sigs = meta["signals"]
        self.assertEqual(len(sigs), 3)
        by_id = {s["id"]: s for s in sigs}
        self.assertEqual(by_id[recent_id]["action"], "continue")
        self.assertEqual(by_id[recent_id]["ledger_id"], recent_id)
        self.assertEqual(by_id[closing_id]["action"], "close")
        self.assertEqual(by_id[closing_id]["closed_reason"], "袭击频率回落")
        new_id = signals.signal_id("fx", "全新的信号")
        self.assertEqual(by_id[new_id]["action"], "new")
        self.assertIn("signals.close_rejected", warns)
        # 台账：续报刷新 last_seen/days_seen + 合并 evidence；关闭落 closed；旧行不动
        ledger = signals.load_ledger(self.ledger_path)
        got = {r["id"]: r for r in ledger["signals"]}
        self.assertEqual(got[recent_id]["last_seen"], day)
        self.assertEqual(got[recent_id]["days_seen"], 3)
        self.assertEqual(got[recent_id]["phenomenon"], "新现象")
        self.assertEqual(got[recent_id]["watch"], "看下次会议")
        self.assertEqual([e["link"] for e in got[recent_id]["evidence"]],
                         ["https://e.com/old", "https://e.com/1"])
        self.assertEqual(got[closing_id]["status"], "closed")
        self.assertEqual(got[closing_id]["closed_reason"], "袭击频率回落")
        self.assertEqual(got[old_id]["status"], "open")
        self.assertEqual(got[old_id]["last_seen"], d(20))
        self.assertEqual(got[new_id]["first_seen"], day)
        self.assertEqual(got[new_id]["status"], "open")

    def test_extract_prompt_ledger_capped_at_12_recent_open(self):
        today = datetime.now(timezone.utc).date()

        def d(n):
            return (today - timedelta(days=n)).isoformat()

        rows = []
        for i in range(12):
            title = f"近期信号{i:02d}"
            rows.append(_ledger_row(signals.signal_id("rates", title),
                                    title, "rates", d(1), f"w{i}"))
        for i in range(2):
            title = f"较旧信号{i:02d}"
            rows.append(_ledger_row(signals.signal_id("rates", title),
                                    title, "rates", d(5), f"old{i}"))
        signals.save_ledger(self.ledger_path, {"version": 1, "signals": rows})
        rc, _day, _md, _meta, _warns = self._run(SECTIONS, payload=SIGNAL_PAYLOAD)
        self.assertEqual(rc, 0)
        prompt = self.extract_calls[0]["prompt"]
        section = prompt.split("近 14 天台账信号（status=open", 1)[1]
        for row in rows[:12]:
            self.assertIn(row["id"], section)
        for row in rows[12:]:
            self.assertNotIn(row["id"], section)

    def test_malformed_action_in_extraction_falls_back_to_new(self):
        payload = {"signals": [
            {"action": "explode", "ledger_id": "aaaa1111", "title": "新信号X",
             "pillar": "rates", "phenomenon": "p", "why": "y", "watch": "w",
             "evidence": [1]},
        ]}
        rc, _day, _md, meta, warns = self._run(SECTIONS, payload=payload)
        self.assertEqual(rc, 0)
        self.assertEqual(len(meta["signals"]), 1)
        sig = meta["signals"][0]
        self.assertEqual(sig["action"], "new")
        self.assertIsNone(sig["ledger_id"])
        self.assertEqual(sig["id"], signals.signal_id("rates", "新信号X"))
        self.assertIn("signals.invalid_action", warns)
        ledger = signals.load_ledger(self.ledger_path)
        self.assertEqual([r["id"] for r in ledger["signals"]], [sig["id"]])
        self.assertEqual(ledger["signals"][0]["status"], "open")


class SignalsSectionTest(unittest.TestCase):
    def test_extracts_section_until_separator_or_next_heading(self):
        md = "---\ndate: x\n---\n\n## 今日要点\n- a\n\n## 值得跟踪的信号\n- 信号一\n- 信号二\n\n---\n源状态：1/1 正常\n"
        self.assertEqual(signals.signals_section(md), "- 信号一\n- 信号二")
        md2 = "## 值得跟踪的信号\n- 信号一\n\n## 其他\n- b\n"
        self.assertEqual(signals.signals_section(md2), "- 信号一")
        self.assertEqual(signals.signals_section("## 今日要点\n- a\n"), "")

    def test_extract_check_limits_and_shape(self):
        ok, _ = signals._extract_check(SIGNAL_PAYLOAD)
        self.assertTrue(ok)
        bad, reason = signals._extract_check({"signals": []})
        self.assertFalse(bad)
        self.assertIn("非空", reason)
        many = {"signals": [dict(SIGNAL_PAYLOAD["signals"][0])] * 6}
        bad, reason = signals._extract_check(many)
        self.assertFalse(bad)
        self.assertIn("最多", reason)
        bad, reason = signals._extract_check({"signals": [{"title": "t", "evidence": []}]})
        self.assertFalse(bad)
        self.assertIn("evidence", reason)


class BackfillTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.digest_dir = os.path.join(self.tmp.name, "out", "digest")
        self.ledger_path = os.path.join(self.tmp.name, "out", "signals", "ledger.json")
        os.makedirs(self.digest_dir)
        for day, link in (("2026-12-18", "https://e.com/a"),
                          ("2026-12-19", "https://e.com/b")):
            meta = {"date": day, "items": [
                {"title": "旧条目", "source": "ft", "link": link,
                 "published": day + "T10:00:00Z", "category": "macro_policy"},
            ]}
            jsonio.dump_json(os.path.join(self.digest_dir, day + ".json"), meta, indent=1)
            with open(os.path.join(self.digest_dir, day + ".md"), "w", encoding="utf-8") as f:
                f.write("## 今日要点\n- x\n\n## 值得跟踪的信号\n- 旧信号：现象\n")

    def _fake_chat(self, prompts, fail_days=()):
        def fake(prompt, system=None, check=None, **kw):
            prompts.append(prompt)
            if "2026-12-18" in fail_days and "· 2026-12-18)" in prompt:
                raise RuntimeError("boom")
            data = {"signals": [{
                "title": "旧信号", "pillar": "rates", "phenomenon": "p",
                "why": "y", "watch": "w", "evidence": [1],
            }]}
            if check is not None:
                ok, reason = check(data)
                if not ok:
                    raise AssertionError(reason)
            return data
        return fake

    def test_backfill_accumulates_days_and_is_idempotent(self):
        prompts = []
        res = signals.backfill_digest(self.digest_dir, self.ledger_path,
                                      chat=self._fake_chat(prompts))
        self.assertEqual(res, {"done": 2, "skipped": 0, "failed": 0})
        self.assertEqual(len(prompts), 2)
        self.assertIn("今日简报「值得跟踪的信号」原文", prompts[0])
        meta = jsonio.load_json(os.path.join(self.digest_dir, "2026-12-19.json"))
        self.assertEqual(meta["signals"][0]["id"], signals.signal_id("rates", "旧信号"))
        self.assertEqual(meta["signals"][0]["evidence"][0]["link"], "https://e.com/b")
        ledger = signals.load_ledger(self.ledger_path)
        self.assertEqual(len(ledger["signals"]), 1)
        row = ledger["signals"][0]
        self.assertEqual(row["first_seen"], "2026-12-18")
        self.assertEqual(row["last_seen"], "2026-12-19")
        self.assertEqual(row["days_seen"], 2)
        self.assertEqual([e["link"] for e in row["evidence"]],
                         ["https://e.com/a", "https://e.com/b"])
        # 再跑一次默认跳过已有 signals 的日期
        res2 = signals.backfill_digest(self.digest_dir, self.ledger_path,
                                       chat=self._fake_chat([]))
        self.assertEqual(res2, {"done": 0, "skipped": 2, "failed": 0})
        # force 重抽
        res3 = signals.backfill_digest(self.digest_dir, self.ledger_path, force=True,
                                       chat=self._fake_chat([]))
        self.assertEqual(res3["done"], 2)
        ledger2 = signals.load_ledger(self.ledger_path)
        self.assertEqual(ledger2["signals"][0]["days_seen"], 2)

    def test_single_day_failure_continues(self):
        prompts = []
        res = signals.backfill_digest(self.digest_dir, self.ledger_path,
                                      chat=self._fake_chat(prompts, fail_days=("2026-12-18",)))
        self.assertEqual(res, {"done": 1, "skipped": 0, "failed": 1})
        meta = jsonio.load_json(os.path.join(self.digest_dir, "2026-12-18.json"))
        self.assertNotIn("signals", meta)
        meta2 = jsonio.load_json(os.path.join(self.digest_dir, "2026-12-19.json"))
        self.assertEqual(len(meta2["signals"]), 1)
        ledger = signals.load_ledger(self.ledger_path)
        self.assertEqual(ledger["signals"][0]["first_seen"], "2026-12-19")

    def test_cli_backfill_limit(self):
        prompts = []
        with mock.patch.object(llm, "chat_json", side_effect=self._fake_chat(prompts)):
            rc = signals.main(["--backfill", "--digest-dir", self.digest_dir,
                               "--ledger", self.ledger_path, "--limit", "1"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(prompts), 1)
        self.assertIn("· 2026-12-19)", prompts[0])
        ledger = signals.load_ledger(self.ledger_path)
        self.assertEqual(ledger["signals"][0]["first_seen"], "2026-12-19")


class SignalNormalizeTest(unittest.TestCase):
    def test_signal_id_same_input_twice_and_normalized(self):
        a = signals.signal_id("rates", "Fed cuts rates")
        b = signals.signal_id("rates", "Fed cuts rates")
        self.assertEqual(a, b)
        self.assertEqual(len(a), 8)
        int(a, 16)
        # 空白/大小写/标点差异归一化后同 id；pillar 不同则不同 id
        self.assertEqual(a, signals.signal_id("rates", "  FED  cuts-rates! "))
        self.assertNotEqual(a, signals.signal_id("monetary", "Fed cuts rates"))
        expected = hashlib.sha1(("ratesfed cuts rates").encode("utf-8")).hexdigest()[:8]
        self.assertEqual(a, expected)

    def test_normalize_twice_is_deterministic(self):
        raw = SIGNAL_PAYLOAD
        items = _items()
        first = signals.normalize_signals(raw, items)
        second = signals.normalize_signals(raw, items)
        self.assertEqual(first, second)
        self.assertEqual([s["id"] for s in first],
                         [signals.signal_id("monetary", "日本央行加息路径"),
                          signals.signal_id("trade_geo", "航运袭击常态化")])

    def test_evidence_without_link_is_filtered(self):
        items = [
            {"title": "has link", "source": "ft", "link": "https://e.com/a",
             "published": "2026-12-18T10:00:00Z"},
            {"title": "empty link", "source": "ft", "link": "",
             "published": "2026-12-18T10:00:00Z"},
            {"title": "no link", "source": "ft", "link": None,
             "published": "2026-12-18T10:00:00Z"},
        ]
        raw = {"signals": [
            {"title": "kept", "pillar": "fx", "watch": "w", "phenomenon": "p",
             "why": "y", "evidence": [1, 2, 3, 0, 99, "1"]},
            {"title": "dropped", "pillar": "fx", "watch": "w", "evidence": [2, 3]},
            {"title": "dropped2", "pillar": "fx", "watch": "w", "evidence": []},
        ]}
        with mock.patch.object(signals.log, "warn"):
            got = signals.normalize_signals(raw, items)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["title"], "kept")
        self.assertEqual([e["link"] for e in got[0]["evidence"]], ["https://e.com/a"])
        self.assertEqual(got[0]["evidence"][0]["title"], "has link")
        self.assertEqual(got[0]["evidence"][0]["item_id"], "")

    def test_validate_rules_and_watch_rule_whitelist(self):
        base = {"title": "t", "pillar": "rates", "watch": "w",
                "evidence": [{"link": "https://e.com/a"}]}
        good_rule = {"series": "DGS10", "op": ">=", "value": 5.0, "date": "2027-01-31"}
        bad_series = dict(good_rule, series="FOO")
        bad_op = dict(good_rule, op="~=")
        bad_op_eq = dict(good_rule, op="==")
        bad_op_gt = dict(good_rule, op=">")
        bad_value = dict(good_rule, value=True)
        bad_date = dict(good_rule, date="next week")
        rows = [
            dict(base, watch_rule=good_rule),
            dict(base, watch_rule=bad_series),
            dict(base, watch_rule=bad_op),
            dict(base, watch_rule=bad_op_eq),
            dict(base, watch_rule=bad_op_gt),
            dict(base, watch_rule=bad_value),
            dict(base, watch_rule=bad_date),
            dict(base, pillar="offtopic"),
            dict(base, pillar="unknown"),
            dict(base, watch="  "),
            dict(base, evidence=[{"link": ""}]),
        ]
        got = signals.validate(rows)
        self.assertEqual(len(got), 7)
        self.assertEqual(got[0]["watch_rule"], good_rule)
        for row in got[1:]:
            self.assertIsNone(row["watch_rule"])


if __name__ == "__main__":
    unittest.main()
