import json
import os
import sys
import tempfile
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import review_draft as rd  # noqa: E402

MEMO = {"question": "Q?", "review_date": "2026-11-20",
        "scenarios": [{"name": "升级", "prob": 60}, {"name": "维持", "prob": 40}],
        "triggers": [{"id": "t1", "keywords": ["export control", "BIS"]}]}
ITEMS = [{"id": "a", "title": "BIS adds entities", "link": "https://x/a", "summary": "s",
          "published": "2026-11-18T00:00:00Z", "source": "Reuters"},
         {"id": "b", "title": "export control talk", "link": "https://x/b", "summary": "s",
          "published": "2026-11-19T00:00:00Z", "source": "FT"}]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.dec = os.path.join(d, "dec")
        os.makedirs(self.dec)
        self.stem = "2026-11-01-chips"
        with open(os.path.join(self.dec, self.stem + ".md"), "w", encoding="utf-8") as f:
            f.write("# memo\n")
        with open(os.path.join(self.dec, self.stem + ".json"), "w", encoding="utf-8") as f:
            json.dump(MEMO, f, ensure_ascii=False)
        self.scores = os.path.join(d, "scores.jsonl")
        rows = [{"memo": self.stem, "review_date": "2026-11-20", "question": "Q?", "outcome": None},
                {"memo": "2026-11-02-later", "review_date": "2027-01-01", "outcome": None},
                {"memo": "2026-10-01-done", "review_date": "2026-11-01", "outcome": {"occurred": "x"}}]
        with open(self.scores, "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
        self.out = os.path.join(d, "reviews")

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, chat, items=ITEMS, **kw):
        return rd.run(today=date(2026, 11, 24), out_dir=self.out, scores_path=self.scores,
                      decisions_dir=self.dec, search=lambda q, limit, days: items, chat=chat, **kw)


class DraftTest(Base):
    def test_only_due_unreviewed(self):
        res = self._run(lambda *a, **k: '{"occurred":"升级","confidence":"high","reason":"r","evidence":[1]}')
        self.assertEqual([r["memo"] for r in res], [self.stem])
        self.assertEqual(res[0]["verdict"]["occurred"], "升级")
        with open(res[0]["path"], encoding="utf-8") as f:
            text = f.read()
        self.assertIn('--occurred "升级"', text)
        self.assertIn("https://x/a", text)
        self.assertIn("未计分", text)

    def test_scores_untouched(self):
        with open(self.scores, encoding="utf-8") as f:
            before = f.read()
        self._run(lambda *a, **k: '{"occurred":"升级","confidence":"high","reason":"r","evidence":[1]}')
        with open(self.scores, encoding="utf-8") as f:
            self.assertEqual(f.read(), before)

    def test_no_evidence_becomes_unclear(self):
        res = self._run(lambda *a, **k: '{"occurred":"升级","confidence":"high","reason":"r","evidence":[]}')
        self.assertEqual(res[0]["verdict"]["occurred"], "unclear")

    def test_string_or_inline_evidence_accepted(self):
        res = self._run(lambda *a, **k: '{"occurred":"维持","confidence":"medium","reason":"r","evidence":["[2]"]}')
        self.assertEqual(res[0]["verdict"]["evidence"], [2])
        self.assertEqual(res[0]["verdict"]["occurred"], "维持")

    def test_evidence_from_reason_text(self):
        res = self._run(lambda *a, **k: '{"occurred":"升级","confidence":"medium","reason":"见[1][2]","evidence":[]}', force=True)
        self.assertEqual(res[0]["verdict"]["evidence"], [1, 2])
        self.assertEqual(res[0]["verdict"]["occurred"], "升级")

    def test_unknown_scenario_becomes_unclear(self):
        res = self._run(lambda *a, **k: '{"occurred":"别的","confidence":"low","reason":"r","evidence":[1]}')
        self.assertEqual(res[0]["verdict"]["occurred"], "unclear")

    def test_retry_once_on_unparseable(self):
        calls = []
        def flaky(prompt, **k):
            calls.append(prompt)
            return "抱歉" if len(calls) == 1 else '{"occurred":"升级","confidence":"low","reason":"r","evidence":[1]}'
        res = self._run(flaky)
        self.assertEqual(len(calls), 2)
        self.assertIn("只输出一个 JSON", calls[1])
        self.assertEqual(res[0]["verdict"]["occurred"], "升级")

    def test_gives_up_after_two(self):
        calls = []
        res = self._run(lambda p, **k: calls.append(p) or "nope")
        self.assertEqual(len(calls), 2)
        self.assertEqual(res[0]["error"], "LLM 输出无法解析")

    def test_llm_down_still_writes_draft(self):
        def boom(*a, **k):
            raise TimeoutError("gw")
        res = self._run(boom)
        self.assertIsNone(res[0]["verdict"])
        self.assertTrue(os.path.exists(res[0]["path"]))
        self.assertIn("LLM 不可用", rd.format_message(res))

    def test_no_items_no_llm_call(self):
        def never(*a, **k):
            raise AssertionError("should not call")
        res = self._run(never, items=[])
        self.assertEqual(res[0]["verdict"]["occurred"], "unclear")

    def test_existing_draft_skipped_and_not_resent(self):
        ok = lambda *a, **k: '{"occurred":"none","confidence":"medium","reason":"r","evidence":[2]}'
        first = self._run(ok)
        self.assertTrue(rd.format_message(first))
        second = self._run(ok)
        self.assertTrue(second[0]["skipped"])
        self.assertEqual(rd.format_message(second), "")

    def test_ahead_includes_upcoming(self):
        res = rd.run(today=date(2026, 12, 30), ahead=3, out_dir=self.out, scores_path=self.scores,
                     decisions_dir=self.dec, search=lambda q, limit, days: [], chat=None)
        self.assertIn(self.stem, [r["memo"] for r in res])

    def test_rehearsal_marked_in_draft_and_result(self):
        ok = lambda *a, **k: '{"occurred":"升级","confidence":"high","reason":"r","evidence":[1]}'
        res = rd.run(today=date(2026, 11, 10), ahead=15, out_dir=self.out, scores_path=self.scores,
                     decisions_dir=self.dec, search=lambda q, limit, days: ITEMS, chat=ok)
        row = next(r for r in res if r["memo"] == self.stem)
        self.assertFalse(row["due"])
        with open(row["path"], encoding="utf-8") as f:
            text = f.read()
        self.assertIn("提前演练", text)
        due_res = rd.run(today=date(2026, 11, 24), out_dir=self.out, scores_path=self.scores,
                         decisions_dir=self.dec, search=lambda q, limit, days: ITEMS, chat=ok,
                         force=True)
        row2 = next(r for r in due_res if r["memo"] == self.stem)
        self.assertTrue(row2["due"])


class SidecarTest(Base):
    """草稿旁边的机读 JSON：站面据此显示建议，不用解析 markdown。"""

    GOOD = '{"occurred":"升级","confidence":"high","reason":"BIS 加清单","evidence":[1,2]}'

    def _sidecar(self, stem):
        path = os.path.join(self.out, stem + ".json")
        self.assertTrue(os.path.exists(path), "缺少 sidecar：%s" % path)
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def test_writes_sidecar_with_resolved_evidence(self):
        self._run(lambda *a, **k: self.GOOD)
        d = self._sidecar(self.stem)
        self.assertEqual(d["suggested"], "升级")
        self.assertEqual(d["confidence"], "high")
        self.assertTrue(d["due"])
        self.assertEqual(d["materials"], 2)
        # 编号要解析成可点开的条目，而不是把裸数字丢给前端。
        # 顺序跟草稿里的材料表一致：gather() 按发布时间倒序（新的在前）。
        self.assertEqual([e["n"] for e in d["evidence"]], [1, 2])
        self.assertEqual([e["link"] for e in d["evidence"]],
                         ["https://x/b", "https://x/a"])
        self.assertEqual([e["source"] for e in d["evidence"]], ["FT", "Reuters"])

    def test_unclear_verdict_is_kept_as_is(self):
        self._run(lambda *a, **k: '{"occurred":"unclear","confidence":"low","reason":"r","evidence":[]}')
        d = self._sidecar(self.stem)
        self.assertEqual(d["suggested"], "unclear")
        self.assertEqual(d["evidence"], [])

    def test_out_of_range_evidence_number_is_dropped(self):
        self._run(lambda *a, **k: '{"occurred":"升级","confidence":"low","reason":"r","evidence":[1,99]}')
        self.assertEqual([e["n"] for e in self._sidecar(self.stem)["evidence"]], [1])

    def test_limit_caps_llm_calls(self):
        # 第二份备忘 2027-01-01 到期：把 today 推后让两份都到期
        res = rd.run(today=date(2027, 2, 1), out_dir=self.out, scores_path=self.scores,
                     decisions_dir=self.dec, search=lambda q, limit, days: ITEMS,
                     chat=lambda *a, **k: self.GOOD, limit=1)
        self.assertEqual(len(res), 1)

    def test_skipped_draft_is_not_rewritten(self):
        self._run(lambda *a, **k: self.GOOD)
        before = os.path.getmtime(os.path.join(self.out, self.stem + ".json"))
        res = self._run(lambda *a, **k: '{"occurred":"维持","confidence":"low","reason":"x","evidence":[]}')
        self.assertTrue(res[0].get("skipped"))
        self.assertEqual(self._sidecar(self.stem)["suggested"], "升级")
        self.assertEqual(os.path.getmtime(os.path.join(self.out, self.stem + ".json")), before)


class WindowCoverageTest(unittest.TestCase):
    """「证据不足」和「数据还没到」必须分开。

    实测踩到：把 today 设成 2027-02-01 去演练，材料只到 2026-12-15，
    模型一律答 unclear——那是正确回答，但人看到 unclear 会误以为没有证据。
    """

    ITEMS = [{"published": "2026-12-10T00:00:00Z"}, {"published": "2026-11-02T00:00:00Z"}]

    def test_window_covers_review_date(self):
        c = rd.window_coverage(self.ITEMS, "2026-12-14")
        self.assertEqual((c["latest_material"], c["gap_days"], c["complete"]),
                         ("2026-12-10", 4, True))

    def test_window_incomplete_when_data_stops_early(self):
        c = rd.window_coverage(self.ITEMS, "2027-01-09")
        self.assertEqual(c["gap_days"], 30)
        self.assertFalse(c["complete"])

    def test_no_materials_is_incomplete(self):
        self.assertFalse(rd.window_coverage([], "2026-12-14")["complete"])

    def test_unparseable_review_date_does_not_alarm(self):
        # 复核日不可解析时不能因为算不出差距就报「数据没到」
        self.assertTrue(rd.window_coverage(self.ITEMS, None)["complete"])

    def test_sidecar_carries_window(self):
        with tempfile.TemporaryDirectory() as d:
            dec = os.path.join(d, "dec"); os.makedirs(dec)
            stem = "2026-11-01-x"
            for ext in (".md", ".json"):
                with open(os.path.join(dec, stem + ext), "w", encoding="utf-8") as f:
                    f.write("# m\n" if ext == ".md" else json.dumps(MEMO, ensure_ascii=False))
            scores = os.path.join(d, "s.jsonl")
            with open(scores, "w", encoding="utf-8") as f:
                f.write(json.dumps({"memo": stem, "review_date": "2026-11-20", "outcome": None}) + "\n")
            out = os.path.join(d, "rev")
            rd.run(today=date(2026, 11, 24), out_dir=out, scores_path=scores, decisions_dir=dec,
                   search=lambda q, limit, days: ITEMS,
                   chat=lambda *a, **k: '{"occurred":"升级","confidence":"low","reason":"r","evidence":[1]}')
            with open(os.path.join(out, stem + ".json"), encoding="utf-8") as f:
                d2 = json.load(f)
        # 材料只到 11-19，复核日 11-20：相差 1 天，窗口算完整
        self.assertTrue(d2["window"]["complete"])
        self.assertEqual(d2["window"]["latest_material"], "2026-11-19")


if __name__ == "__main__":
    unittest.main()
