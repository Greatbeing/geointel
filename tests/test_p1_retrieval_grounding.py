"""P1 测试：区域汇率矩阵 / 检索质量 / 备忘录接地与上期对照。全部离线。"""
import json
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import decide  # noqa: E402
import market_collect as mc  # noqa: E402
import score  # noqa: E402
import store  # noqa: E402


CANNED_RANGE = json.dumps({
    "base": "USD", "start_date": "2026-12-01", "end_date": "2026-12-09",
    "rates": {
        "2026-12-01": {"IDR": 16000, "THB": 32.5, "MYR": 4.7, "PHP": 58.0,
                       "SGD": 1.28, "KRW": 1420, "XXX": 9},
        "2026-12-08": {"IDR": 16200, "THB": 32.9, "MYR": 4.75, "PHP": 58.4,
                       "SGD": 1.30, "KRW": 1450},
        "bad-date": {"IDR": 1},
        "2026-12-02": {"IDR": "not-a-number"},
    }})


class TempDB(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = store.DB
        store.DB = os.path.join(self.tmp.name, "intel.db")

    def tearDown(self):
        store.DB = self._old
        self.tmp.cleanup()


class RegionalFxTest(TempDB):
    def test_parse_frankfurter_range_ok(self):
        got = mc.parse_frankfurter_range(CANNED_RANGE)
        self.assertEqual(got["2026-12-01"]["IDR"], 16000.0)
        self.assertNotIn("bad-date", got)
        self.assertNotIn("2026-12-02", got)  # 坏值整行丢弃

    def test_parse_frankfurter_range_tolerates_junk(self):
        for bad in ("not json", "[]", "{}", '{"rates": []}', '{"rates": {"2026-01-01": 5}}'):
            self.assertEqual(mc.parse_frankfurter_range(bad), {})

    def test_collect_regional_uses_injected_fetch(self):
        rows, failed = mc.collect_regional(fetch=lambda s, e, syms: CANNED_RANGE)
        self.assertEqual(failed, [])
        series = {r["series"] for r in rows}
        self.assertEqual(series, {"USDIDR", "USDTHB", "USDMYR", "USDPHP", "USDSGD", "USDKRW"})
        self.assertTrue(all(r["source"] == "Frankfurter" for r in rows))

    def test_collect_regional_reports_failure_without_raising(self):
        def boom(s, e, syms):
            raise RuntimeError("network down")
        rows, failed = mc.collect_regional(fetch=boom)
        self.assertEqual(rows, [])
        self.assertEqual(len(failed), 1)

    def _seed(self):
        today = date.today()

        def d(days_ago):
            return (today - timedelta(days=days_ago)).isoformat()
        rows = [
            {"series": "USDIDR", "date": d(95), "value": 15000.0, "source": "Frankfurter"},
            {"series": "USDIDR", "date": d(31), "value": 15500.0, "source": "Frankfurter"},
            {"series": "USDIDR", "date": d(8), "value": 15800.0, "source": "Frankfurter"},
            {"series": "USDIDR", "date": d(1), "value": 16000.0, "source": "Frankfurter"},
        ]
        store.upsert_market(rows)

    def test_fx_changes_computes_windows(self):
        self._seed()
        ch = mc.fx_changes("USDIDR")
        self.assertAlmostEqual(ch["7d"], (16000 / 15800 - 1) * 100, places=2)
        self.assertAlmostEqual(ch["30d"], (16000 / 15500 - 1) * 100, places=2)
        self.assertAlmostEqual(ch["90d"], (16000 / 15000 - 1) * 100, places=2)

    def test_fx_changes_none_when_history_short(self):
        self.assertEqual(mc.fx_changes("USDIDR"), {"7d": None, "30d": None, "90d": None})

    def test_regional_panel_marks_stale_rows(self):
        old = (date.today() - timedelta(days=60)).isoformat()
        store.upsert_market([{"series": "USDIDR", "date": old, "value": 15000.0,
                               "source": "Frankfurter"}])
        self.assertIn("（旧）", mc.regional_panel())

    def test_regional_panel_empty(self):
        self.assertEqual(mc.regional_panel(), "区域汇率暂无更新。")


class RetrievalTest(TempDB):
    def _seed(self):
        now = store.iso(store.now_utc())
        store.upsert_many([
            {"id": "rel-1", "source": "adb-news", "region": "asia", "category": "ifi",
             "title": "ADB climate finance safeguards review",
             "link": "https://example.org/1",
             "summary": "Asian Development Bank procurement ESF guidelines for green finance.",
             "published": now, "weight": 1.3},
            {"id": "noise-tech", "source": "hn", "region": "global", "category": "tech",
             "title": "New Rust compiler optimization",
             "link": "https://example.org/2",
             "summary": "Software engineering post about binaries.",
             "published": now, "weight": 2.0},
        ])

    def test_weighted_terms_marks_literals_and_lexicon(self):
        wt = {t.lower(): (w, s) for t, w, s in store.weighted_terms("未来 90 天美联储加息与 USDCNY 汇率")}
        self.assertEqual(wt["usdcny"], (3.0, "literal"))
        self.assertTrue(any(src == "lexicon" for _w, src in wt.values()))

    def test_rerank_prefers_title_hits(self):
        terms = store.weighted_terms("美联储 加息")
        rows = [
            {"id": "a", "title": "something else", "summary": "Federal Reserve mentioned once"},
            {"id": "b", "title": "Fed rate hike decision", "summary": ""},
        ]
        self.assertEqual(store.rerank(rows, terms)[0]["id"], "b")

    def test_search_finds_relevant_and_skips_tech_noise(self):
        self._seed()
        res = store.search("亚行 气候融资 采购 环社框架", limit=5, days=30)
        self.assertEqual(res[0]["id"], "rel-1")
        self.assertNotIn("noise-tech", [r["id"] for r in res])

    def test_fallback_requires_shared_term_and_marks(self):
        self._seed()
        res = store.search("完全不相关的中文查询词组 zzzqqq", limit=5, days=30)
        self.assertTrue(all(r.get("fallback") is False for r in res))

    def test_no_truncation_beyond_24_terms(self):
        # 查询词扩出 >24 个词时，只命中第 25 个之后的词也必须能找回来
        now = store.iso(store.now_utc())
        store.upsert_many([
            {"id": "late", "source": "x", "region": "global", "category": "finance",
             "title": "Zebraquantum flux capacitor weekly", "link": "https://example.org/z",
             "summary": "zebraquantum", "published": now, "weight": 1.0}])
        q = " ".join("term%02d" % i for i in range(30)) + " zebraquantum"
        res = store.search(q, limit=5, days=30)
        self.assertIn("late", [r["id"] for r in res])


BODY = """```json
{"scenarios": [{"name": "A", "prob": 45}, {"name": "B", "prob": 35}, {"name": "C", "prob": 20}],
 "triggers": [{"id": "t1", "type": "value", "threshold": 5.25, "series": "DGS10",
               "op": ">=", "window": 3, "description": "美债10年 >= 5.25%",
               "action": "上调情景概率"}],
 "confidence": "medium", "review_date": "2027-03-10"}
```

# 问题

## 1. 问题与边界
最晚决策点：2027-01-15。

## 2. 已知事实
1. 亚投行签署 16 亿美元气候贷款 ——（AIIB，2026-11-12）[17]
2. 前期费用约 200 万美元，违约率从 1.2% 升至 3.5% ——（某报告，2026-11-01）[3]

## 9. 历史周期代价对照
2022 年激进加息周期中，离岸人民币发行量逆势增 40%。
"""


class GroundingTest(unittest.TestCase):
    def test_flags_unsourced_numbers(self):
        data = json.loads(BODY.split("```json")[1].split("```")[0])
        mats = "[17] (AIIB · 2026-11-12) AIIB 签署 16 亿美元气候贷款 https://example.org/a"
        g = score.check_grounding(data, BODY, materials_text=mats,
                                  market_values={"DGS10": 5.01})
        self.assertIn(200.0, g["unsupported_numbers"])
        self.assertIn(3.5, g["unsupported_numbers"])
        self.assertNotIn(16.0, g["unsupported_numbers"])
        self.assertNotIn(45.0, g["unsupported_numbers"])  # 情景概率不算无出处

    def test_ignores_dates_citations_and_small_numbers(self):
        data = {"scenarios": [], "triggers": []}
        body = "# Q\n\n## 2. 已知事实\n1. 2027-03-10 前完成 [12] 项准备，3 个情景。[4]\n"
        g = score.check_grounding(data, body, materials_text="")
        self.assertEqual(g["unsupported_numbers"], [])

    def test_never_raises_on_garbage(self):
        for args in ((None, None), ([], 5), ({}, ""), ("x", None)):
            g = score.check_grounding(*args)
            self.assertIn("unsupported_numbers", g)


class DeltaTest(unittest.TestCase):
    def test_previous_memo_picks_latest_older(self):
        with tempfile.TemporaryDirectory() as d:
            for day in ("2026-12-01", "2026-12-08", "2026-12-09"):
                with open(os.path.join(d, "%s-q1.json" % day), "w", encoding="utf-8") as f:
                    json.dump({"scenarios": [{"name": "A", "prob": 40}]}, f)
            fname, data = decide.previous_memo(d, "q1", "2026-12-09")
            self.assertEqual(fname, "2026-12-08-q1.json")
            self.assertEqual(data["scenarios"][0]["prob"], 40)
            self.assertEqual(decide.previous_memo(d, "q1", "2026-12-01"), (None, None))

    def test_delta_block_first_version_and_with_prev(self):
        first = decide.delta_block(None)
        self.assertIn("首版", first)
        prev = ("2026-12-08-q1.json",
                {"scenarios": [{"name": "A", "prob": 40, }, {"name": "B", "prob": 35}]})
        block = decide.delta_block(prev)
        self.assertIn("40%", block)
        self.assertIn("较上期变化", block)

    def test_run_question_records_previous_and_grounding(self):
        from datetime import datetime, timezone
        with tempfile.TemporaryDirectory() as d:
            items = [{"source": "adb-news", "published": "2026-12-05T00:00:00Z",
                      "title": "ADB climate loan", "summary": "16 billion climate finance",
                      "link": "https://example.org/a"}]
            with mock.patch.object(decide.store, "search", return_value=items), \
                    mock.patch.object(decide.llm, "_chat_messages", return_value=BODY), \
                    mock.patch.object(decide.store, "latest_market", return_value={}), \
                    mock.patch.object(decide.scoring, "record_structural", return_value={}):
                slug, ok, _detail = decide.run_question(
                    {"question": "测试问题", "slug": "q1"},
                    d, datetime(2026, 12, 8, tzinfo=timezone.utc))
                self.assertTrue(ok)
                slug, ok, detail = decide.run_question(
                    {"question": "测试问题", "slug": "q1"},
                    d, datetime(2026, 12, 9, tzinfo=timezone.utc))
                self.assertTrue(ok)
            with open(os.path.join(d, "2026-12-09-q1.json"), encoding="utf-8") as f:
                side = json.load(f)
            self.assertEqual(side["previous_memo"], "2026-12-08-q1.json")
            self.assertEqual(side["previous_scenarios"][0]["prob"], 45)
            self.assertIn("grounding", side)
            self.assertIn("grounding:", detail)
            self.assertIn(200.0, side["grounding"]["unsupported_numbers"])


class PresentationTest(unittest.TestCase):
    def test_digest_material_uses_display_names(self):
        import digest
        items = [{"source": "gn-fx-rates", "published": "2026-12-09T01:00:00Z",
                  "title": "Fed holds rates", "summary": "s", "link": "https://example.org/x"}]
        text = digest.material(items)
        self.assertNotIn("gn-fx-rates", text)
        self.assertIn("Global Rates", text)

    def test_structural_hist_svg(self):
        import review
        rows = [{"structural": {"score": s}} for s in (100, 100, 90, 85, 60)]
        svg = review._structural_hist_svg(rows)
        self.assertIn("<svg", svg)
        self.assertIn(">2</text>", svg)  # 100 分两份
        self.assertEqual(review._structural_hist_svg([]), "")

    def test_methodology_covers_key_rules(self):
        import render
        html_body = render.build_methodology()
        for kw in ("Brier", "证伪", "材料不足", "10+3", "局限"):
            self.assertIn(kw, html_body)


if __name__ == "__main__":
    unittest.main()
