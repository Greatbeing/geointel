"""AMRO 宏观研究板块：口径与分节。

板块的价值全在「挑什么」：AMRO 自己的材料全收，区域信号必须同时命中
成员/机制词与财政宏观词，否则成员国名会把体育、社会新闻也捞进来。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import render  # noqa: E402
from render.digest import _dedupe_alert_links, _drop_false_value_chunks, _only_active_chunks  # noqa: E402
from render.macro import _diversify, _hit, _region_group  # noqa: E402


def item(category, title, summary="", published="2026-12-08T00:00:00Z",
         source="src", link="https://example.org/x", region=""):
    return {"category": category, "title": title, "summary": summary,
            "published": published, "source": source, "link": link, "region": region}


class AmroMaterialTest(unittest.TestCase):
    def setUp(self):
        self.items = [
            item("amro", "AMRO's 2026 Annual Consultation Report on the Philippines",
                 published="2026-12-09T02:30:00Z", source="amro-main"),
            item("amro", "AMRO-CARF Joint Conference",
                 published="2026-12-04T02:00:00Z", source="amro-main"),
            # 区域信号：成员国 + 财政词 → 收
            item("finance", "Indonesia widens fiscal deficit as revenue slows",
                 summary="budget gap", published="2026-12-08T00:00:00Z"),
            # 成员国出现但没有财政/宏观词 → 不收
            item("world", "Japan wins regional baseball championship",
                 summary="sports", published="2026-12-08T00:00:00Z"),
            # 财政词出现但不在区域内 → 不收
            item("finance", "Brazil fiscal deficit widens",
                 summary="budget", published="2026-12-08T00:00:00Z"),
        ]
        self.decisions = [
            {"question": "未来 90 天世界银行、亚行、亚投行贷款重点投向",
             "url": "/geointel/decisions/a.html", "day": "2026-12-09",
             "conf": "中", "score": 88, "extra": {"review_date": "2027-03-10"}},
            {"question": "未来 90 天台积电在亚利桑那产能爬坡的确定性",
             "url": "/geointel/decisions/b.html", "day": "2026-11-19",
             "conf": "中", "score": 80, "extra": {}},
        ]

    def test_amro_category_collected(self):
        m = render.amro_material(self.items, self.decisions)
        self.assertEqual(len(m["published"]), 2)
        self.assertEqual(m["counts"][0], 2)

    def test_published_sorted_newest_first(self):
        m = render.amro_material(self.items, self.decisions)
        self.assertIn("Annual Consultation", m["published"][0]["title"])

    def test_regional_requires_fiscal_term(self):
        m = render.amro_material(self.items, self.decisions)
        titles = [i["title"] for i in m["regional"]]
        self.assertEqual(len(titles), 1, titles)
        self.assertIn("Indonesia", titles[0])

    def test_non_region_and_sports_excluded(self):
        m = render.amro_material(self.items, self.decisions)
        blob = " ".join(i["title"] for i in m["regional"])
        self.assertNotIn("Brazil", blob)
        self.assertNotIn("baseball", blob)

    def test_decisions_matched_by_topic_not_region(self):
        m = render.amro_material(self.items, self.decisions)
        questions = [d["question"] for d in m["decisions"]]
        self.assertEqual(len(questions), 1)
        self.assertIn("世界银行", questions[0])

    def test_limits_respected(self):
        many = [item("amro", "AMRO research note number %d" % i,
                     published="2026-12-%02dT00:00:00Z" % (i % 28 + 1))
                for i in range(30)]
        m = render.amro_material(many, [], published_limit=5)
        self.assertEqual(len(m["published"]), 5)
        self.assertEqual(m["counts"][0], 5)

    def test_region_code_grouping_beats_title_text(self):
        # 「Bank of Thailand」标题里没有 Thailand 的英文全称匹配问题，但 BSP/MAS 这类
        # 缩写不含国名，只能靠 region 代码分组。
        items = [item("official", "BSP keeps policy rate unchanged", region="ph"),
                 item("official", "MAS leaves policy band unchanged as inflation eases",
                      region="sg")]
        for it in items:
            it["summary"] = ""
        m = render.amro_material(items, [])
        groups = [_region_group(i) for i in m["regional"]]
        self.assertEqual(groups, ["ph", "sg"])

    def test_official_source_macro_release_included(self):
        items = [item("official", "Statistics Indonesia: CPI rises 2.1% y/y",
                      summary="inflation", region="id")]
        m = render.amro_material(items, [])
        self.assertEqual(len(m["regional"]), 1)

    def test_institution_categories_both_count(self):
        items = [item("amro", "AMRO ACR on the Philippines"),
                 item("asean3", "ASEAN Summit chair statement on growth")]
        m = render.amro_material(items, [])
        self.assertEqual(len(m["published"]), 2)

    def test_macro_terms_beyond_fiscal(self):
        items = [item("finance", "Indonesia central bank holds policy rate",
                      summary="inflation steady"),
                 item("finance", "Vietnam exports rebound as output rises",
                      summary="trade surplus")]
        m = render.amro_material(items, [])
        self.assertEqual(len(m["regional"]), 2)

    def test_empty_inputs_do_not_raise(self):
        m = render.amro_material([], [])
        self.assertEqual(m["published"], [])
        self.assertEqual(m["regional"], [])
        self.assertEqual(m["decisions"], [])
        self.assertEqual(m["counts"], (0, 0, 0))

    def test_diversify_caps_single_economy(self):
        rows = [item("finance", "China inflation %d" % i, summary="fiscal")
                for i in range(5)]
        rows.append(item("finance", "Indonesia budget deficit widens", summary="fiscal"))
        out = _diversify(rows, per_group=2)
        self.assertEqual(len([r for r in out if "China" in r["title"]]), 2)
        self.assertTrue(any("Indonesia" in r["title"] for r in out))

    def test_diversify_round_robin_order(self):
        rows = [item("finance", "China A", summary="fiscal"),
                item("finance", "China B", summary="fiscal"),
                item("finance", "Vietnam A", summary="fiscal")]
        self.assertEqual([r["title"] for r in _diversify(rows, per_group=2)],
                         ["China A", "Vietnam A", "China B"])


class AmroSourceConfigTest(unittest.TestCase):
    def test_amro_sources_declared(self):
        import json
        with open(os.path.join(ROOT, "sources.json"), encoding="utf-8") as f:
            sources = json.load(f)["sources"]
        amro = [s for s in sources if s.get("category") == "amro"]
        self.assertGreaterEqual(len(amro), 3, "AMRO 信源至少三条")
        for s in amro:
            self.assertTrue(s["url"].startswith("https://amro-asia.org/"), s["url"])
            self.assertEqual(s["region"], "asean3")

    def test_thirteen_economies_covered(self):
        import json
        with open(os.path.join(ROOT, "sources.json"), encoding="utf-8") as f:
            sources = json.load(f)["sources"]
        codes = {s["region"] for s in sources if s.get("category") == "official"}
        want = {"id", "th", "my", "sg", "ph", "vn", "bn", "kh", "la", "mm",
                "cn", "jp", "kr"}
        self.assertTrue(want.issubset(codes), "缺少经济体：%r" % (want - codes))

    def test_source_ids_unique(self):
        import json
        with open(os.path.join(ROOT, "sources.json"), encoding="utf-8") as f:
            sources = json.load(f)["sources"]
        ids = [s["id"] for s in sources]
        self.assertEqual(len(ids), len(set(ids)), "信源 id 重复")


class StoreWindowTest(unittest.TestCase):
    """回归：板块页曾用全站时间窗，38 条 AMRO 材料只进来 6 条。"""

    def setUp(self):
        import tempfile
        import store
        self.tmp = tempfile.TemporaryDirectory()
        self._old = store.DB
        store.DB = os.path.join(self.tmp.name, "intel.db")
        self.store = store
        rows = [
            {"id": "a1", "source": "amro-main", "category": "amro",
             "title": "AMRO ACR Philippines", "published": "2026-11-01T00:00:00Z"},
            {"id": "a2", "source": "amro-main", "category": "amro",
             "title": "AMRO ACR Japan", "published": "2026-11-02T00:00:00Z"},
            {"id": "a3", "source": "amro-press", "category": "amro",
             "title": "AMRO appoints director", "published": "2026-11-03T00:00:00Z"},
        ]
        # 高频聚合源：把全站时间窗彻底挤满
        for i in range(1600):
            rows.append({"id": "w%d" % i, "source": "gn-world", "category": "world",
                         "title": "world news %d" % i,
                         "published": "2026-12-09T00:00:%02dZ" % (i % 60)})
        store.upsert_many(rows)

    def tearDown(self):
        self.store.DB = self._old
        self.tmp.cleanup()

    def test_by_category_survives_volume(self):
        got = self.store.by_category("amro", limit=120, days=180)
        self.assertEqual(len(got), 3)

    def test_global_window_would_have_missed_them(self):
        got = self.store.recent(hours=180 * 24, limit=1500)
        self.assertFalse([i for i in got if i["category"] == "amro"],
                         "全站窗口本就会截断低频源，这正是要绕开的路径")

    def test_window_filters_categories(self):
        got = self.store.window(days=180, limit=50, categories=("world",))
        self.assertTrue(got)
        self.assertTrue(all(i["category"] == "world" for i in got))


class AmroPrecisionTest(unittest.TestCase):
    """词项匹配的精度：词边界、出版方剥离、轮转后的日期顺序。"""

    def test_hit_uses_word_boundaries(self):
        self.assertFalse(_hit("Guinea-Bissau", ["BIS"]))
        self.assertTrue(_hit("BIS warns on FX", ["BIS"]))
        self.assertTrue(_hit("export controls", ["export control"]))

    def test_publisher_name_does_not_trigger_macro_terms(self):
        # Google News 标题尾部的社名含 monetary，不能把礼节新闻带进区域信号。
        it = item(
            "official",
            "MAS and NFRA Strengthen Longstanding Partnership at 14th Supervisory "
            "Roundtable - Monetary Authority of Singapore",
            region="sg")
        m = render.amro_material([it], [])
        self.assertEqual(m["regional"], [])

    def test_diversified_regional_sorted_by_date_desc(self):
        items = [
            item("official", "Indonesia inflation eases in November", region="id",
                 published="2026-11-02T00:00:00Z"),
            item("official", "Indonesia budget deficit widens", region="id",
                 published="2026-12-09T00:00:00Z"),
            item("official", "Thailand policy rate held steady", region="th",
                 published="2026-11-20T00:00:00Z"),
            item("official", "Thailand exports rebound in October", region="th",
                 published="2026-12-01T00:00:00Z"),
        ]
        m = render.amro_material(items, [])
        dates = [i["published"] for i in m["regional"]]
        self.assertEqual(len(dates), 4)
        self.assertEqual(dates, sorted(dates, reverse=True))


class KbCleanupGuardTest(unittest.TestCase):
    """回归：数据库没有知识库条目时，build() 不得清空 docs/kb。"""

    def test_kb_cleanup_skips_when_empty(self):
        import tempfile
        import store
        with tempfile.TemporaryDirectory() as d:
            site = os.path.join(d, "docs")
            out = os.path.join(d, "out")
            os.makedirs(os.path.join(site, "kb"))
            os.makedirs(os.path.join(site, "digest"))
            os.makedirs(out)
            dummy = os.path.join(site, "kb", "dummy.html")
            with open(dummy, "w", encoding="utf-8") as f:
                f.write("<html>committed kb page</html>")
            # 对照组：清理循环确实会删除无源文件的旧 digest 页，
            # 证明 build() 走到了 keep-清理，而不是整个循环被跳过。
            stale = os.path.join(site, "digest", "stale.html")
            with open(stale, "w", encoding="utf-8") as f:
                f.write("<html>stale digest</html>")
            old_site, old_out, old_db = render.SITE, render.OUT, store.DB
            render.SITE, render.OUT = site, out
            store.DB = os.path.join(d, "intel.db")  # 空库：kb_names 必为空
            try:
                render.build()
            finally:
                render.SITE, render.OUT, store.DB = old_site, old_out, old_db
            self.assertFalse(os.path.exists(stale), "digest 清理应照常执行")
            self.assertTrue(os.path.exists(dummy),
                            "kb 为空时 build() 不得删除已有词条页")


class AlertsScopeTest(unittest.TestCase):
    """告警页只展示在役问题的触发（退役演示题的旧告警留在 out/alerts 当历史）。"""

    ACTIVE = {"ifi-rates-fx-90d", "mdb-lending-policy-90d"}

    def test_keeps_chunk_of_active_slug(self):
        text = ("统计窗口：过去 24 小时\n\n"
                "## [t1] 在役问题的触发\n"
                "- 关联决策：某在役问题（2026-12-08-ifi-rates-fx-90d）\n"
                "- 命中 3 条（阈值 3）\n")
        out = _only_active_chunks(text, self.ACTIVE)
        self.assertIn("在役问题的触发", out)

    def test_drops_chunk_of_retired_slug(self):
        text = ("\n## [t2] 退役问题的旧触发\n"
                "- 关联决策：半导体出口管制（2026-11-21-chips-export-control）\n")
        out = _only_active_chunks(text, self.ACTIVE)
        self.assertNotIn("退役问题的旧触发", out)

    def test_mixed_file_keeps_only_active_chunks(self):
        text = ("\n## [t1] 旧题\n- 关联决策：旧（2026-11-21-chips-export-control）\n"
                "\n## [t2] 在役题\n- 关联决策：新（2026-12-08-mdb-lending-policy-90d）\n")
        out = _only_active_chunks(text, self.ACTIVE)
        self.assertIn("在役题", out)
        self.assertNotIn("旧题", out)

    def test_unattributable_chunk_is_kept(self):
        text = "\n## [t9] 没有关联决策行\n- 阈值：10\n"
        self.assertIn("没有关联决策行", _only_active_chunks(text, self.ACTIVE))

    def test_none_means_no_filter(self):
        text = "\n## [t1] 任何\n- 关联决策：旧（2026-11-21-chips-export-control）\n"
        self.assertEqual(_only_active_chunks(text, None), text)

    def test_empty_when_all_retired(self):
        text = "\n## [t1] A\n- 关联决策：a（2026-11-11-fed-hike-90d）\n"
        self.assertEqual(_only_active_chunks(text, self.ACTIVE).strip(), "")


class AlertTruthGateTest(unittest.TestCase):
    """告警真值门：value 型区块的标题阈值与观测值不一致时整块下线。"""

    def test_drops_value_chunk_observed_below_claimed_threshold(self):
        text = ("\n## [t1] 美元/人民币升破 7.00 关口\n"
                "- 关联决策：问题（2026-12-04-x）\n"
                "- 观测值：2026-12-04 6.67059（USDCNY >= 3，连续 1 条满足）\n"
                "- 触发后动作：动作\n")
        out = _drop_false_value_chunks(text)
        self.assertNotIn("升破 7.00", out)

    def test_drops_value_chunk_threshold_field_is_window(self):
        text = ("\n## [t2] 美债 10 年收益率突破 5.25%\n"
                "- 观测值：2026-12-03 5.08（DGS10 >= 3，连续 1 条满足）\n")
        self.assertNotIn("突破 5.25%", _drop_false_value_chunks(text))

    def test_keeps_value_chunk_that_actually_meets_threshold(self):
        text = ("\n## [t3] 美元指数突破 128\n"
                "- 观测值：2026-12-03 129.5（DTWEXBGS >= 128，连续 1 条满足）\n")
        self.assertIn("突破 128", _drop_false_value_chunks(text))

    def test_keeps_count_and_manual_chunks(self):
        text = ("\n## [t4] 出现降息言论\n- 命中 3 条（阈值 3）\n"
                "\n## [t5] 需人工读数的指标\n- 阈值：50；未绑定 market_series，需人工读数\n")
        self.assertIn("出现降息言论", _drop_false_value_chunks(text))
        self.assertIn("需人工读数", _drop_false_value_chunks(text))

    def test_clean_alert_applies_gate_and_dedupes(self):
        text = ("\n## [t1] 美元/人民币升破 7.00 关口\n"
                "- 观测值：2026-12-04 6.67（USDCNY >= 3，连续 1 条满足）\n"
                "\n## [t2] 有效计数触发\n"
                "- 2026-12-09 PBoC nudges fix higher（gn-fx-rates）https://example.org/a\n"
                "- 2026-12-09 PBoC nudges fix higher（gn-fx-rates）https://example.org/a\n")
        out = render.clean_alert(text, set())
        self.assertNotIn("升破 7.00", out)
        self.assertEqual(out.count("PBoC nudges fix higher"), 1)

    def test_dedupe_same_title_different_links(self):
        # 同题转载、Google News 跳转链接不同：归一化标题相同就只留第一条
        text = ("\n## [t6] 央行中间价信号（关键词组合命中）\n"
                "- 2026-11-30 PBoC nudges USD/CNY fix higher - VT Markets（gn-fx-rates）https://news.google.com/rss/articles/AAA\n"
                "- 2026-11-30 PBoC nudges USD/CNY fix higher - VT Markets（gn-fx-rates）https://news.google.com/rss/articles/BBB\n"
                "- 2026-11-30 PBOC Slightly Nudges Daily Yuan Fix - TradingPedia（gn-fx-rates）https://news.google.com/rss/articles/CCC\n")
        out = _dedupe_alert_links(render.clean_alert(text, set()))
        self.assertEqual(out.count("PBoC nudges USD/CNY fix higher"), 1)
        self.assertIn("Slightly Nudges", out)  # 不同标题不合并

    def test_strip_publisher_only_one_definition(self):
        # 拆包后按 render 包内所有模块统计：定义只允许有一份（现位于 render/common.py）
        render_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "render")
        src = ""
        for name in os.listdir(render_dir):
            if name.endswith(".py"):
                with open(os.path.join(render_dir, name), encoding="utf-8") as f:
                    src += f.read()
        self.assertEqual(src.count("def _strip_publisher"), 1)


class OfficialTitleGateTest(unittest.TestCase):
    """官方源只看标题判定宏观性：摘要多是机构模板话术，会把非宏观条目放进来。"""

    def test_official_summary_macro_word_does_not_open_gate(self):
        it = item("official", "MAS and NFRA Strengthen Longstanding Partnership at 14th Roundtable",
                  summary="Monetary Authority of Singapore and NFRA discussed monetary policy and inflation.",
                  region="sg")
        m = render.amro_material([it], [])
        self.assertEqual(m["regional"], [],
                         "官方源的宏观词若只出现在摘要里，不应入选")

    def test_official_title_with_macro_word_still_enters(self):
        it = item("official", "Monetary Policy Committee's Decision 5/2026", region="th")
        m = render.amro_material([it], [])
        self.assertEqual(len(m["regional"]), 1)


if __name__ == "__main__":
    unittest.main()
