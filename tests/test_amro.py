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
        groups = [render._region_group(i) for i in m["regional"]]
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
        out = render._diversify(rows, per_group=2)
        self.assertEqual(len([r for r in out if "China" in r["title"]]), 2)
        self.assertTrue(any("Indonesia" in r["title"] for r in out))

    def test_diversify_round_robin_order(self):
        rows = [item("finance", "China A", summary="fiscal"),
                item("finance", "China B", summary="fiscal"),
                item("finance", "Vietnam A", summary="fiscal")]
        self.assertEqual([r["title"] for r in render._diversify(rows, per_group=2)],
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


if __name__ == "__main__":
    unittest.main()
