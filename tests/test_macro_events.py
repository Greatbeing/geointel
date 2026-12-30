"""事件型判断结算：解析 / 权威来源门槛 / 数值阈值 / 与 journal 的整合。"""
import os
import sys
import tempfile
import unittest
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import macro_events as me  # noqa: E402
import macro_journal as mj  # noqa: E402

ITEMS = [
    {"title": "日本央行加息25个基点至31年高位", "link": "https://www.reuters.com/a",
     "summary": "BOJ raised rates", "published": "2026-12-18"},
    {"title": "日银宣布加息25个基点", "link": "https://blog.example.com/b",
     "summary": "", "published": "2026-12-18"},
]


class SpecTest(unittest.TestCase):
    def test_parse_plain_and_threshold(self):
        self.assertEqual(me.parse_event_spec("event:BOJ_HIKE@2027-01-20"),
                         {"key": "BOJ_HIKE", "threshold": None, "due": "2027-01-20"})
        self.assertEqual(me.parse_event_spec("event:US_CPI_CORE_ABOVE>=3.0@2027-01-20"),
                         {"key": "US_CPI_CORE_ABOVE", "threshold": 3.0, "due": "2027-01-20"})

    def test_parse_rejects_unknown_event_and_bad_form(self):
        self.assertIsNone(me.parse_event_spec("event:NOPE@2027-01-20"))
        self.assertIsNone(me.parse_event_spec("event:BOJ_HIKE"))
        self.assertIsNone(me.parse_event_spec("USDJPY <= 158 @2027-01-20"))

    def test_is_event_spec(self):
        self.assertTrue(me.is_event_spec("event:BOJ_HIKE@2027-01-20"))
        self.assertFalse(me.is_event_spec("USDJPY <= 158 @2027-01-20"))


class AuthorityTest(unittest.TestCase):
    def test_authoritative_hosts(self):
        self.assertTrue(me.is_authoritative("https://www.reuters.com/x"))
        self.assertTrue(me.is_authoritative("https://www.boj.or.jp/en/"))
        self.assertTrue(me.is_authoritative("https://fred.stlouisfed.org/series/DFF"))
        self.assertFalse(me.is_authoritative("https://blog.example.com/x"))
        self.assertFalse(me.is_authoritative(""))

    def test_www_is_stripped(self):
        self.assertTrue(me.is_authoritative("https://www.ft.com/content/x"))


class ResolveTest(unittest.TestCase):
    def test_resolves_when_authoritative_hit(self):
        r = me.resolve("event:BOJ_HIKE@2026-12-20", ITEMS, today=date(2026, 12, 25))
        self.assertEqual(r["status"], "resolved")
        self.assertTrue(r["occurred"])
        self.assertIn("日本央行加息", r["evidence"])
        self.assertIn("reuters.com", r["reason"])

    def test_unresolvable_when_only_non_authoritative(self):
        only_blog = [ITEMS[1]]
        r = me.resolve("event:BOJ_HIKE@2026-12-20", only_blog, today=date(2026, 12, 25))
        self.assertEqual(r["status"], "unresolvable")
        self.assertIsNone(r["occurred"])

    def test_not_due_returns_none(self):
        self.assertIsNone(me.resolve("event:BOJ_HIKE@2027-01-20", ITEMS,
                                     today=date(2026, 12, 25)))

    def test_absent_event_resolves_false_after_grace(self):
        r = me.resolve("event:FED_CUT@2026-12-01", ITEMS, today=date(2026, 12, 20))
        self.assertEqual(r["status"], "resolved")
        self.assertFalse(r["occurred"])

    def test_absent_event_waits_within_grace(self):
        self.assertIsNone(me.resolve("event:FED_CUT@2026-12-18", ITEMS,
                                     today=date(2026, 12, 20)))

    def test_numeric_threshold_filters(self):
        items = [{"title": "美国核心CPI同比上涨2.4%", "link": "https://www.reuters.com/a",
                  "published": "2027-01-15"}]
        # 过了 7 天宽限期才判「未发生」；宽限内返回 None（数据可能还没发全）
        lo = me.resolve("event:US_CPI_CORE_ABOVE>=3.0@2027-01-15", items,
                        today=date(2027, 1, 30))
        self.assertFalse(lo["occurred"])
        hi = me.resolve("event:US_CPI_CORE_ABOVE>=2.0@2027-01-15", items,
                        today=date(2027, 1, 30))
        self.assertTrue(hi["occurred"])
        self.assertIsNone(me.resolve("event:US_CPI_CORE_ABOVE>=3.0@2027-01-15", items,
                                     today=date(2027, 1, 20)))

    def test_english_keywords_work(self):
        items = [{"title": "Bank of Japan to hike rates next week",
                  "link": "https://www.ft.com/x", "published": "2026-12-18"}]
        r = me.resolve("event:BOJ_HIKE@2026-12-20", items, today=date(2026, 12, 25))
        self.assertTrue(r["occurred"])


class JournalEventIntegrationTest(unittest.TestCase):
    TABLE = """## 本期论点

| 编号 | 判断 | 概率 | 期限 | 证伪阈值 | 结算命题 | 证据 |
|---|---|---|---|---|---|---|
| J1 | 日本央行下次会议加息 | 70% | 1个季度 | 会议声明删除正常化措辞 | event:BOJ_HIKE@2027-03-20 | [E8] |
| J2 | 美元指数不破 126.5 | 60% | 1个月 | 升破 126.5 | DTWEXBGS <= 126.5 @2027-01-20 | [M11] |
"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.weekly = os.path.join(self.tmp.name, "w")
        os.makedirs(self.weekly)
        with open(os.path.join(self.weekly, "2026-12-20.md"), "w", encoding="utf-8") as f:
            f.write(self.TABLE)
        self.journal = os.path.join(self.tmp.name, "j.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_parse_settle_accepts_event(self):
        s = mj.parse_settle("event:BOJ_HIKE@2027-03-20")
        self.assertEqual(s["op"], "event")
        self.assertEqual(s["event"], "BOJ_HIKE")
        self.assertEqual(s["due"], "2027-03-20")

    def test_build_entries_carries_event_key(self):
        es = mj.build_entries(self.weekly)
        self.assertEqual(es[0]["op"], "event")
        self.assertEqual(es[0]["event"], "BOJ_HIKE")
        self.assertEqual(es[0]["status"], "open")

    def test_sync_settles_event_via_news(self):
        import macro_events
        orig_window = macro_events.window_items
        macro_events.window_items = lambda store_mod, due, **k: ITEMS
        try:
            hist = {"DTWEXBGS": [("2027-01-20", 125.0)]}
            r = mj.sync(self.weekly, self.journal, today=date(2027, 3, 25),
                        history_fn=lambda s: hist.get(s, []))
        finally:
            macro_events.window_items = orig_window
        rows = {x["id"]: x for x in mj.load_journal(self.journal)}
        self.assertEqual(rows["J1"]["status"], "resolved")
        self.assertTrue(rows["J1"]["occurred"])
        self.assertAlmostEqual(rows["J1"]["brier"], round((0.7 - 1) ** 2, 4))
        self.assertEqual(rows["J2"]["status"], "resolved")
        self.assertGreaterEqual(r["settled"], 1)


class FalsePositiveTest(unittest.TestCase):
    """真实踩到的假阳性：`Fed` 子串命中 Federal / Fed's，把无关新闻当加息证据。"""

    def test_ascii_keyword_needs_word_boundary(self):
        self.assertFalse(me._kw_in("federal reserve board announces capital rule", "fed"))
        self.assertFalse(me._kw_in("fed's rate-projection chart", "fed"))
        self.assertTrue(me._kw_in("the fed cut rates", "fed"))
        self.assertTrue(me._kw_in("fed cuts rates again", "fed"))

    def test_chinese_keyword_is_substring(self):
        self.assertTrue(me._kw_in("日本央行加息25个基点", "加息"))

    def test_fed_event_not_triggered_by_federal_reserve_board(self):
        items = [{"title": "Federal Reserve Board announces additional capital requirement",
                  "link": "https://www.federalreserve.gov/x", "published": "2026-12-18"}]
        r = me.resolve("event:FED_CUT@2026-12-18", items, today=date(2027, 1, 10))
        self.assertFalse(r["occurred"])


class HistoricalWindowTest(unittest.TestCase):
    """真实踩到的缺陷：window() 只能从今天往回数，历史事件窗口查不到条目。"""

    def test_window_items_uses_between_when_available(self):
        calls = {}

        class FakeStore:
            def between(self, lo, hi, limit=1500):
                calls["range"] = (lo, hi)
                return [{"title": "日本央行加息25个基点", "link": "https://www.reuters.com/a",
                         "published": "2026-12-18"}]

            def window(self, *a, **k):
                raise AssertionError("有 between 时不应退回 window()")

        rows = me.window_items(FakeStore(), "2026-12-20")
        self.assertEqual(len(rows), 1)
        self.assertEqual(calls["range"], ("2026-11-29", "2026-12-27"))

    def test_window_excludes_items_before_report_date(self):
        """回归：报告日 2026-12-20 的 BOJ_HIKE@2026-12-27 不能被报告前新闻判命中。"""
        calls = {}

        class FakeStore:
            def between(self, lo, hi, limit=1500):
                calls["range"] = (lo, hi)
                rows = [
                    {"title": "Bank of Japan raises rates",
                     "link": "https://www.boj.or.jp/x", "published": "2026-12-10"},
                    {"title": "Other news", "link": "https://www.reuters.com/y",
                     "published": "2026-12-22"},
                ]
                return [r for r in rows if lo <= r["published"][:10] <= hi]

        rows = me.window_items(FakeStore(), "2026-12-27", not_before="2026-12-20")
        self.assertEqual(calls["range"], ("2026-12-20", "2027-01-03"))
        self.assertEqual([r["title"] for r in rows], ["Other news"])
        r = me.resolve("event:BOJ_HIKE@2026-12-27", rows, today=date(2027, 1, 5))
        self.assertEqual(r["status"], "resolved")
        self.assertFalse(r["occurred"])

    def test_window_items_falls_back_to_window(self):
        class LegacyStore:
            def window(self, days, limit=1500):
                return [{"title": "x", "link": "https://www.reuters.com/a",
                         "published": "2026-12-18"},
                        {"title": "old", "link": "https://www.reuters.com/b",
                         "published": "2020-01-01"}]

        rows = me.window_items(LegacyStore(), "2026-12-20")
        self.assertEqual([r["title"] for r in rows], ["x"])


class AssertionFilterTest(unittest.TestCase):
    """真实假阳性：评论/预期/诉求类标题被当成「事件已发生」。"""

    def test_speculative_titles_are_not_events(self):
        cases = [
            "COMMENTARY: Fed rate cuts in 2027 may be extremely under-priced",
            "Fed expected to raise interest rates despite Trump pressure",
            "Trump demands rate cut in reported e-mail appeal to Fed governors",
            "Trump aide emailed Fed officials urging them to cut interest rates",
            "Fed rate cut could come as soon as March",
            "市场预期日本央行可能加息",
            "分析师呼吁央行降息",
        ]
        for title in cases:
            self.assertFalse(me.is_assertion(title), title)

    def test_factual_titles_are_events(self):
        cases = [
            "Bank of Japan raises rates to 31-year high, signals more hikes",
            "US Federal Reserve raises rates by quarter percentage point",
            "日本央行加息25个基点至31年高位",
        ]
        for title in cases:
            self.assertTrue(me.is_assertion(title), title)

    def test_fed_cut_not_triggered_by_commentary(self):
        items = [{"title": "COMMENTARY: Fed rate cuts in 2027 may be extremely under-priced",
                  "link": "https://www.reuters.com/a", "published": "2026-12-16"}]
        r = me.resolve("event:FED_CUT@2026-12-20", items, today=date(2027, 1, 10))
        self.assertFalse(r["occurred"])

    def test_fed_cut_triggered_by_real_cut(self):
        items = [{"title": "Fed cuts interest rates by a quarter point",
                  "link": "https://www.reuters.com/a", "published": "2026-12-18"}]
        r = me.resolve("event:FED_CUT@2026-12-20", items, today=date(2027, 1, 10))
        self.assertTrue(r["occurred"])


class RealFalsePositiveTest(unittest.TestCase):
    """真实新闻里踩到的假阳性，逐条钉住（都来自 2026-12 的实际条目）。"""

    def _one(self, title, link="https://www.reuters.com/a"):
        return [{"title": title, "link": link, "published": "2026-12-18"}]

    def test_fed_cut_not_triggered_by_rate_rise_story(self):
        # 摘要里出现 cuts，标题说的是 rise
        items = self._one("Fed defies Trump with interest rate rise and hawkish projections")
        r = me.resolve("event:FED_CUT@2026-12-20", items, today=date(2027, 1, 10))
        self.assertFalse(r["occurred"])

    def test_pboc_cut_not_triggered_by_fx_reference_rate(self):
        items = self._one("PBOC lowers USD/CNY reference rate to 6.7060")
        r = me.resolve("event:PBOC_CUT@2026-12-20", items, today=date(2027, 1, 10))
        self.assertFalse(r["occurred"])

    def test_tariff_event_not_triggered_by_unrelated_china_tariff_story(self):
        items = self._one("Pakistan seeks Africa-style zero-tariff with China")
        r = me.resolve("event:US_TARIFF_CN@2026-12-20", items, today=date(2027, 1, 10))
        self.assertFalse(r["occurred"])

    def test_boj_hike_triggered_by_real_headline(self):
        items = self._one("BOJ raises rates to 1.5%, most hikes in a single year since 1989",
                          link="https://asia.nikkei.com/x")
        r = me.resolve("event:BOJ_HIKE@2026-12-20", items, today=date(2027, 1, 10))
        self.assertTrue(r["occurred"])


class NumericEventNoLLMFallbackTest(unittest.TestCase):
    """L5：数值阈值事件不能交给 LLM 复核 —— 实测 2.4% 被判成「≥3.0% 已发生」。"""

    def test_numeric_threshold_never_calls_llm(self):
        called = []

        def fake_chat(*a, **k):
            called.append(1)
            return '{"occurred": true, "why": "模型判错了"}'

        items = [{"title": "美国核心CPI同比上涨2.4%", "link": "https://www.reuters.com/a",
                  "published": "2027-01-15"}]
        r = me.resolve("event:US_CPI_CORE_ABOVE>=3.0@2027-01-15", items,
                       today=date(2027, 1, 30), chat=fake_chat)
        self.assertFalse(r["occurred"])
        self.assertEqual(called, [], "数值事件不应触发 LLM 兜底")
        self.assertIn("数值阈值不成立", r["reason"])


if __name__ == "__main__":
    unittest.main()
