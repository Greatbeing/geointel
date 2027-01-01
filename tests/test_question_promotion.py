"""P1-C：候选题从信号台账晋升（配额 / 一信号一题 / slug 去重 / 回写台账 / state 重建 / 旧路径兜底）。"""
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import decide  # noqa: E402
import question_pool  # noqa: E402
import signals  # noqa: E402

TODAY = datetime.now(timezone.utc).date()
RULE_DATE = (TODAY + timedelta(days=60)).isoformat()


def _sid(n):
    return "%08x" % n


def _rule(series="DGS10", op=">=", value=5.0, date=None):
    return {"series": series, "op": op, "value": value, "date": date or RULE_DATE}


def _sig(sid, pillar, days=7, **kw):
    row = {
        "id": sid,
        "title": "信号标题 " + sid,
        "pillar": pillar,
        "phenomenon": "现象 " + sid,
        "why": "原因 " + sid,
        "watch": "观察 " + sid,
        "watch_rule": None,
        "evidence": [{"link": "https://e.com/" + sid, "title": "证据 " + sid,
                      "source": "ft", "published": "2026-12-20T10:00:00Z"}],
        "first_seen": "2026-12-20",
        "last_seen": "2026-12-27",
        "days_seen": days,
        "status": "open",
        "question_slug": None,
        "closed_reason": None,
    }
    row.update(kw)
    return row


def _q(slug, pillar, **kw):
    q = {
        "question": "已有题目 %s：未来 90 天该判据是否成立并触发阈值，如何演化" % slug,
        "slug": slug,
        "days": 30,
        "horizon": 90,
        "items": 120,
        "pillar": pillar,
    }
    q.update(kw)
    return q


def _seed_questions():
    """与线上一致的 8 主线分布：fiscal_sovereign 4，credit/monetary/commodities/trade_geo 2，其余 1。"""
    return [
        _q("fx-1", "fx"),
        _q("rates-1", "rates"),
        _q("gi-1", "growth_inflation"),
        _q("comm-1", "commodities"), _q("comm-2", "commodities"),
        _q("credit-1", "credit"), _q("credit-2", "credit"),
        _q("mon-1", "monetary"), _q("mon-2", "monetary"),
        _q("trade-1", "trade_geo"), _q("trade-2", "trade_geo"),
        _q("fis-1", "fiscal_sovereign"), _q("fis-2", "fiscal_sovereign"),
        _q("fis-3", "fiscal_sovereign"), _q("fis-4", "fiscal_sovereign"),
    ]


def _fake_chat_from_prompt(prompts, overrides=None):
    """按 prompt 里的候选信号行生成合规 JSON，并走一遍 replenish 传入的 check。"""

    def fake_chat(prompt, system=None, check=None, max_tokens=0):
        prompts.append(prompt)
        pairs = re.findall(r"signal_id=([0-9a-f]{8}) \| pillar=(\w+)", prompt)
        items = []
        for sid, pillar in pairs:
            item = {
                "question": "未来 90 天，信号 %s 对应的市场判据是否触发并改变主线判断，如何演化" % sid,
                "slug": "promo-" + sid,
                "days": 30,
                "horizon": 90,
                "items": 120,
                "pillar": pillar,
                "signal_id": sid,
                "watch_rule": _rule(),
            }
            if overrides and sid in overrides:
                item.update(overrides[sid])
            items.append(item)
        data = {"questions": items}
        if check is not None:
            ok, reason = check(data)
            if not ok:
                raise AssertionError("check rejected: %s" % reason)
        return data

    return fake_chat


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.qpath = os.path.join(self.root, "questions.json")
        self.out_dir = os.path.join(self.root, "out", "decisions")
        self.ledger_path = os.path.join(self.root, "out", "signals", "ledger.json")

    def _write_questions(self, qs):
        with open(self.qpath, "w", encoding="utf-8") as f:
            json.dump({"questions": qs}, f, ensure_ascii=False)

    def _read_questions(self):
        with open(self.qpath, encoding="utf-8") as f:
            return json.load(f)["questions"]

    def _write_ledger(self, rows):
        os.makedirs(os.path.dirname(self.ledger_path), exist_ok=True)
        with open(self.ledger_path, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "signals": rows}, f, ensure_ascii=False)


class EligibleSignalsTest(unittest.TestCase):
    def test_only_open_mature_with_evidence_and_unused(self):
        two_ev = [{"link": "https://e.com/a", "title": "A", "source": "ft",
                   "published": "2026-12-20T10:00:00Z"},
                  {"link": "https://e.com/b", "title": "B", "source": "boj",
                   "published": "2026-12-21T10:00:00Z"}]
        rows = [
            _sig(_sid(1), "rates", days=5),
            _sig(_sid(2), "rates", days=1),                 # 1 天 + 1 条证据：两道门都不过
            _sig(_sid(3), "rates", days=9, status="promoted"),
            _sig(_sid(4), "rates", days=9, status="closed"),
            _sig(_sid(5), "rates", days=9, status="dormant"),
            _sig(_sid(6), "rates", days=9, evidence=[]),
            _sig(_sid(7), "offtopic", days=9),
            _sig(_sid(8), "rates", days=5),
            _sig(_sid(9), "rates", days="7"),
            _sig(_sid(10), "rates", days=1, evidence=two_ev),  # 1 天但 2 条证据：闸门①放行
        ]
        got = [r["id"] for r in question_pool.eligible_signals(
            {"signals": rows}, used_signal_ids=[_sid(8)])]
        self.assertEqual(got, [_sid(1), _sid(9), _sid(10)])
        self.assertEqual(question_pool.PROMOTE_MIN_DAYS, 2)
        self.assertEqual(question_pool.PROMOTE_MIN_EVIDENCE, 2)


class QuotaTest(_Base):
    def test_sparse_pillars_first_cap_and_skip_full_pillar(self):
        self._write_questions(_seed_questions())
        self._write_ledger([
            _sig(_sid(1), "rates", days=9),
            _sig(_sid(2), "fx", days=8),
            _sig(_sid(3), "fx", days=6),
            _sig(_sid(4), "growth_inflation", days=7),
            _sig(_sid(5), "monetary", days=10),
            _sig(_sid(6), "commodities", days=5),
            _sig(_sid(7), "credit", days=12),
            _sig(_sid(8), "trade_geo", days=11),
            _sig(_sid(9), "fiscal_sovereign", days=30),  # 该主线已 4 题 ≥3，不晋升
        ])
        prompts = []
        added = question_pool.replenish(
            self.qpath, n=5, out_dir=self.out_dir,
            chat=_fake_chat_from_prompt(prompts))
        # 每次 replenish 最多晋升 PROMOTE_MAX_PER_ROUND=3 题（n=5 也截到 3）
        self.assertEqual(question_pool.PROMOTE_MAX_PER_ROUND, 3)
        self.assertEqual(len(added), 3)
        self.assertEqual(len(prompts), 1)
        # 配额顺序：先补活跃题最少的主线 rates(1→2) fx(1→2) gi(1→2)
        self.assertEqual({q["signal_id"] for q in added},
                         {_sid(1), _sid(2), _sid(4)})
        self.assertNotIn("signal_id=" + _sid(9), prompts[0])
        for q in added:
            self.assertNotEqual(q["pillar"], "fiscal_sovereign")
        counts = question_pool._active_counts(self._read_questions())
        self.assertEqual(counts["fx"], 2)
        self.assertEqual(counts["rates"], 2)
        self.assertEqual(counts["growth_inflation"], 2)
        self.assertEqual(counts["monetary"], 2)
        for pillar in ("fx", "rates", "growth_inflation", "commodities",
                       "credit", "monetary", "trade_geo", "fiscal_sovereign"):
            self.assertGreaterEqual(counts[pillar], 1)
        for pillar, count in counts.items():
            if pillar != "fiscal_sovereign":  # 种子题原有 4 题不删，只保证不再晋升
                self.assertLessEqual(count, 3, pillar)

    def test_zero_question_pillar_gets_priority(self):
        self._write_questions([_q("rates-1", "rates"), _q("rates-2", "rates")])
        self._write_ledger([
            _sig(_sid(1), "rates", days=20),
            _sig(_sid(2), "fx", days=5),
        ])
        prompts = []
        added = question_pool.replenish(
            self.qpath, n=1, out_dir=self.out_dir,
            chat=_fake_chat_from_prompt(prompts))
        self.assertEqual([q["signal_id"] for q in added], [_sid(2)])
        self.assertEqual(added[0]["pillar"], "fx")

    def test_pillar_reaching_cap_stops_after_one_slot(self):
        self._write_questions([_q("mon-1", "monetary"), _q("mon-2", "monetary")])
        self._write_ledger([
            _sig(_sid(1), "monetary", days=9),
            _sig(_sid(2), "monetary", days=8),
        ])
        prompts = []
        added = question_pool.replenish(
            self.qpath, n=5, out_dir=self.out_dir,
            chat=_fake_chat_from_prompt(prompts))
        self.assertEqual([q["signal_id"] for q in added], [_sid(1)])
        ledger = signals.load_ledger(self.ledger_path)
        by_id = {r["id"]: r for r in ledger["signals"]}
        self.assertEqual(by_id[_sid(1)]["status"], "promoted")
        self.assertEqual(by_id[_sid(2)]["status"], "open")

    def test_all_candidates_capped_returns_empty_without_llm_call(self):
        self._write_questions([_q("mon-1", "monetary"),
                               _q("mon-2", "monetary"),
                               _q("mon-3", "monetary")])
        self._write_ledger([_sig(_sid(1), "monetary", days=9)])

        def fail_chat(*a, **k):
            raise AssertionError("不应调用 LLM")

        added = question_pool.replenish(
            self.qpath, n=1, out_dir=self.out_dir, chat=fail_chat)
        self.assertEqual(added, [])
        self.assertEqual(len(self._read_questions()), 3)
        ledger = signals.load_ledger(self.ledger_path)
        self.assertEqual(ledger["signals"][0]["status"], "open")


class OneSignalOneQuestionTest(_Base):
    def test_signal_already_used_by_question_is_not_promoted_again(self):
        self._write_questions([_q("fx-1", "fx", signal_id=_sid(1))])
        self._write_ledger([
            _sig(_sid(1), "fx", days=9),
            _sig(_sid(2), "fx", days=7),
        ])
        added = question_pool.replenish(
            self.qpath, n=1, out_dir=self.out_dir,
            chat=_fake_chat_from_prompt([]))
        self.assertEqual([q["signal_id"] for q in added], [_sid(2)])

    def test_second_replenish_skips_signal_promoted_last_time(self):
        self._write_questions([_q("fx-1", "fx")])
        self._write_ledger([
            _sig(_sid(1), "fx", days=9),
            _sig(_sid(2), "fx", days=7),
        ])
        first = question_pool.replenish(
            self.qpath, n=1, out_dir=self.out_dir,
            chat=_fake_chat_from_prompt([]))
        self.assertEqual([q["signal_id"] for q in first], [_sid(1)])
        second = question_pool.replenish(
            self.qpath, n=1, out_dir=self.out_dir,
            chat=_fake_chat_from_prompt([]))
        self.assertEqual([q["signal_id"] for q in second], [_sid(2)])

    def test_validate_rejects_duplicate_signal_and_bad_rule(self):
        chosen = {_sid(1): _sig(_sid(1), "rates", days=9)}
        item = {
            "question": "未来 90 天利率信号对应的阈值是否触发并影响曲线形态走向",
            "slug": "promo-a", "days": 30, "horizon": 90, "items": 120,
            "pillar": "rates", "signal_id": _sid(1), "watch_rule": _rule(),
        }
        ok, reason = question_pool._validate_batch(
            [item], set(), set(), chosen_by_id=chosen, today=TODAY)
        self.assertTrue(ok, reason)

        dup = dict(item, slug="promo-b",
                   question="未来 90 天另一个问法：该利率信号是否触发了阈值条件并扩散到信用市场")
        ok, reason = question_pool._validate_batch(
            [item, dup], set(), set(), chosen_by_id=chosen, today=TODAY)
        self.assertFalse(ok)
        self.assertIn("一信号只能晋升一题", reason)

        cases = [
            (dict(item, signal_id=""), "signal_id"),
            (dict(item, signal_id=_sid(99)), "不在本轮候选"),
            (dict(item, pillar="fx"), "pillar"),
            (dict(item, watch_rule=None), "watch_rule"),
            (dict(item, watch_rule=_rule(series="NOT_A_SERIES")), "watch_rule"),
            (dict(item, watch_rule=_rule(date=(TODAY + timedelta(days=200)).isoformat())), "date"),
            (dict(item, watch_rule=_rule(date=(TODAY - timedelta(days=1)).isoformat())), "date"),
            (dict(item, watch_rule=_rule(op=">")), "watch_rule"),
            (dict(item, watch_rule=_rule(op="<")), "watch_rule"),
            (dict(item, watch_rule=_rule(op="==")), "watch_rule"),
        ]
        for bad, needle in cases:
            ok, reason = question_pool._validate_batch(
                [bad], set(), set(), chosen_by_id=chosen, today=TODAY)
            self.assertFalse(ok, needle)
            self.assertIn(needle, reason)
        # 仅 >= 与 <= 允许（与 P1-B 收紧后的 signals._RULE_OPS 一致）
        for op in (">=", "<="):
            ok, reason = question_pool._validate_batch(
                [dict(item, watch_rule=_rule(op=op))], set(), set(),
                chosen_by_id=chosen, today=TODAY)
            self.assertTrue(ok, reason)

    def test_promotion_prompt_lists_only_ge_le_ops(self):
        self._write_questions([_q("rates-1", "rates")])
        self._write_ledger([_sig(_sid(1), "rates", days=9)])
        prompts = []
        added = question_pool.replenish(
            self.qpath, n=1, out_dir=self.out_dir,
            chat=_fake_chat_from_prompt(prompts))
        self.assertEqual(len(added), 1)
        prompt = prompts[0]
        self.assertEqual(question_pool._PROMOTE_OPS, (">=", "<="))
        self.assertIn('"op":">="|"<="', prompt)
        self.assertNotIn('|">"', prompt)
        self.assertNotIn('|"<"', prompt)
        self.assertNotIn('"=="', prompt)


class SlugDedupTest(unittest.TestCase):
    BASE = {
        "question": "未来 90 天新增判据是否成立并改变某资产价格路径与政策反应",
        "slug": "new-a", "days": 30, "horizon": 90, "items": 120, "pillar": "rates",
    }

    def test_existing_slug_and_question_rejected(self):
        ok, reason = question_pool._validate_batch(
            [self.BASE], {"new-a"}, set(), chosen_by_id=None, today=TODAY)
        self.assertFalse(ok)
        self.assertIn("slug 重复", reason)
        ok, reason = question_pool._validate_batch(
            [self.BASE], set(), {question_pool._question_key(self.BASE["question"])},
            chosen_by_id=None, today=TODAY)
        self.assertFalse(ok)
        self.assertIn("问题与已有题目重复", reason)

    def test_duplicate_slug_and_question_within_batch_rejected(self):
        same_slug = dict(self.BASE, question="另一条足够长的决策问题：美元与利差是否继续同步变化")
        ok, reason = question_pool._validate_batch(
            [self.BASE, same_slug], set(), set(), chosen_by_id=None, today=TODAY)
        self.assertFalse(ok)
        self.assertIn("slug 重复", reason)

        same_q = dict(self.BASE, slug="new-b")
        ok, reason = question_pool._validate_batch(
            [self.BASE, same_q], set(), set(), chosen_by_id=None, today=TODAY)
        self.assertFalse(ok)
        self.assertIn("问题重复", reason)


class LedgerWritebackTest(_Base):
    def test_promotion_writes_ledger_and_question_lineage(self):
        self._write_questions([_q("rates-1", "rates")])
        self._write_ledger([
            _sig(_sid(1), "rates", days=7, first_seen="2026-12-20",
                 last_seen="2026-12-27",
                 evidence=[
                     {"link": "https://e.com/a", "title": "A", "source": "ft",
                      "published": "2026-12-20T10:00:00Z"},
                     {"link": "https://e.com/b", "title": "B", "source": "boj",
                      "published": "2026-12-21T10:00:00Z"},
                 ]),
            _sig(_sid(2), "fx", days=1),  # 1 天 + 1 条证据：不够格，保持 open
        ])
        added = question_pool.replenish(
            self.qpath, n=1, out_dir=self.out_dir,
            chat=_fake_chat_from_prompt([]))
        self.assertEqual(len(added), 1)
        q = added[0]
        self.assertEqual(q["source"], "digest-signal")
        self.assertEqual(q["signal_id"], _sid(1))
        self.assertEqual(q["pillar"], "rates")
        self.assertEqual(q["watch_rule"], _rule())
        self.assertRegex(q["created_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        lin = q["lineage"]
        self.assertEqual(lin["signal_id"], _sid(1))
        self.assertEqual(lin["first_seen"], "2026-12-20")
        self.assertEqual(lin["last_seen"], "2026-12-27")
        self.assertEqual(lin["days_seen"], 7)
        self.assertEqual(lin["promoted_at"], q["created_at"])
        self.assertEqual([e["link"] for e in lin["evidence"]],
                         ["https://e.com/a", "https://e.com/b"])
        # questions.json 已落盘
        self.assertEqual(self._read_questions()[-1], q)
        # 台账回写 promoted + question_slug；不够格的保持 open 不动
        ledger = signals.load_ledger(self.ledger_path)
        by_id = {r["id"]: r for r in ledger["signals"]}
        self.assertEqual(by_id[_sid(1)]["status"], "promoted")
        self.assertEqual(by_id[_sid(1)]["question_slug"], q["slug"])
        self.assertEqual(by_id[_sid(2)]["status"], "open")
        self.assertIsNone(by_id[_sid(2)]["question_slug"])
        self.assertEqual(ledger["version"], 1)
        # 可追溯：question → signal_id → 台账行 → evidence link 回到原文
        trace = by_id[q["signal_id"]]
        self.assertEqual(trace["evidence"][0]["link"], lin["evidence"][0]["link"])


class FallbackPathTest(_Base):
    def _fallback_chat(self, prompts):
        def fake_chat(prompt, system=None, check=None, max_tokens=0):
            prompts.append(prompt)
            good = {"questions": [{
                "question": "未来 90 天美元指数是否跌破 95 并触发非美货币与利率联动",
                "slug": "dxy-95", "days": 30, "horizon": 90, "items": 120,
                "pillar": "fx",
            }]}
            ok, reason = check(good)
            self.assertTrue(ok, reason)
            return good

        return fake_chat

    def test_no_eligible_signals_falls_back_to_raw_titles(self):
        self._write_questions([_q("rates-1", "rates")])
        self._write_ledger([
            _sig(_sid(1), "rates", days=1),                    # 1 天 + 1 条证据：未过闸门①
            _sig(_sid(2), "rates", days=10, status="promoted"),
            _sig(_sid(3), "rates", days=10, status="closed"),
        ])
        before = signals.load_ledger(self.ledger_path)
        prompts = []
        import store as store_mod
        raw = [{"title": "美联储官员暗示 3 月降息，美元指数回落"},
               {"title": "红海航运保费飙升"}]
        win_calls = []

        def fake_window(*a, **k):
            win_calls.append((a, k))
            return raw

        with mock.patch.object(store_mod, "window", fake_window):
            added = question_pool.replenish(
                self.qpath, n=1, out_dir=self.out_dir,
                chat=self._fallback_chat(prompts))
        self.assertTrue(win_calls)
        self.assertEqual(len(added), 1)
        self.assertIn("美联储官员暗示 3 月降息", prompts[0])
        self.assertIn("最近两周的材料标题", prompts[0])
        q = added[0]
        self.assertEqual(q["source"], "llm-replenish")
        self.assertIsNone(q["signal_id"])
        self.assertIsNone(q["lineage"])
        self.assertTrue(q["created_at"])
        self.assertEqual(signals.load_ledger(self.ledger_path), before)

    def test_corrupt_ledger_falls_back_to_raw_titles(self):
        self._write_questions([_q("rates-1", "rates")])
        os.makedirs(os.path.dirname(self.ledger_path), exist_ok=True)
        with open(self.ledger_path, "w", encoding="utf-8") as f:
            f.write("{broken")
        prompts = []
        import store as store_mod
        with mock.patch.object(store_mod, "window", lambda *a, **k: [{"title": "原油库存下降"}]):
            added = question_pool.replenish(
                self.qpath, n=1, out_dir=self.out_dir,
                chat=self._fallback_chat(prompts))
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0]["source"], "llm-replenish")
        self.assertIn("原油库存下降", prompts[0])


class RotationStateRebuildTest(unittest.TestCase):
    def test_rebuilds_rows_from_questions_json_even_when_qs_snapshot_stale(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "questions.json")
            disk = {"questions": [_q("a", "fx"), _q("b", "rates"), _q("c", "monetary")]}
            with open(path, "w", encoding="utf-8") as f:
                json.dump(disk, f, ensure_ascii=False)
            # 旧 state 还留着已删除的旧题，调用方 qs 也是补题前的 1 题旧快照
            with open(path + ".state.json", "w", encoding="utf-8") as f:
                json.dump([{"slug": "gone", "question": "旧题", "latest_memo": ""}], f)
            stale = disk["questions"][:1]
            latest = {"a": "2026-12-10", "c": "2026-12-20"}
            decide.write_rotation_state(path, d, stale, latest, today_slug="c", detail="ok")
            with open(path + ".state.json", encoding="utf-8") as f:
                rows = json.load(f)
            self.assertEqual([r["slug"] for r in rows], ["a", "b", "c"])
            self.assertEqual(rows[0]["latest_memo"], "2026-12-10")
            self.assertEqual(rows[1]["latest_memo"], "")
            self.assertEqual(rows[2]["latest_memo"], "2026-12-20")
            self.assertFalse(rows[0]["generated_today"])
            self.assertEqual(rows[0]["detail"], "")
            self.assertTrue(rows[2]["generated_today"])
            self.assertEqual(rows[2]["detail"], "ok")

    def test_missing_questions_file_falls_back_to_passed_qs(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "missing.json")
            decide.write_rotation_state(path, d, [_q("x", "fx")], {})
            with open(path + ".state.json", encoding="utf-8") as f:
                rows = json.load(f)
            self.assertEqual([r["slug"] for r in rows], ["x"])


class RepoQuestionsSchemaTest(unittest.TestCase):
    def test_sources_marked_and_handwritten_seeds_untouched(self):
        import questions
        with open(os.path.join(ROOT, "questions.json"), encoding="utf-8") as f:
            qs = json.load(f)["questions"]
        by_slug = {q["slug"]: q for q in qs}
        self.assertEqual(len(questions.QUESTIONS), 10)
        for q in questions.QUESTIONS:
            self.assertEqual(q.get("source"), "handwritten", q["slug"])
            self.assertEqual(by_slug[q["slug"]].get("source"), "handwritten")
        for q in qs:
            self.assertIn(q.get("source"),
                          ("handwritten", "digest-signal", "llm-replenish"), q["slug"])
        self.assertEqual(len({q["pillar"] for q in qs}), 8)


if __name__ == "__main__":
    unittest.main()
