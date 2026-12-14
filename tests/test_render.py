"""渲染层测试：Markdown 安全 / 页面构建 / 站点构建 / 增量 / 死链门禁。"""

from __future__ import annotations

import json
from pathlib import Path

from geointel.core.config import Settings
from geointel.core.store import Store
from geointel.render.builder import SiteBuilder, check_links, load_memos
from geointel.render.markdown import render as md
from geointel.render.pages import (
    about_page,
    calendar_page,
    forecasts_page,
    home,
    lenses_page,
    memo_page,
    memos_index,
    pillars_page,
    section_summary,
)
from geointel.render.templates import CSS, render_nav, render_page


class TestMarkdown:
    def test_headings(self):
        assert "<h2>Title</h2>" in md("## Title")

    def test_paragraph(self):
        assert md("hello").strip() == "<p>hello</p>"

    def test_bold_italic(self):
        out = md("**bold** and *italic*")
        assert "<strong>bold</strong>" in out and "<em>italic</em>" in out

    def test_list(self):
        out = md("- a\n- b")
        assert out.count("<li>") == 2

    def test_ordered_list(self):
        assert "<li>x</li>" in md("1. x")

    def test_blockquote(self):
        assert "<blockquote>" in md("> quoted")

    def test_code_block(self):
        out = md("```python\nprint(1)\n```")
        assert "<pre><code" in out and "print(1)" in out

    def test_inline_code(self):
        assert "<code>x</code>" in md("use `x` here")

    def test_table(self):
        out = md("| a | b |\n|---|---|\n| 1 | 2 |")
        assert "<table>" in out and "<td>1</td>" in out

    def test_hr(self):
        assert "<hr>" in md("---")

    def test_xss_script_escaped(self):
        out = md("<script>alert(1)</script>")
        assert "<script>" not in out and "&lt;script&gt;" in out

    def test_xss_img_onerror_escaped(self):
        out = md('<img src=x onerror="alert(1)">')
        assert 'onerror="alert' not in out

    def test_javascript_link_dropped(self):
        out = md("[click](javascript:alert(1))")
        assert "javascript:" not in out and "click" in out

    def test_safe_link_kept(self):
        out = md("[site](https://example.com)")
        assert 'href="https://example.com"' in out

    def test_relative_link_kept(self):
        assert 'href="/about.html"' in md("[a](/about.html)")

    def test_unclosed_list_closed(self):
        assert md("- a").count("</ul>") == 1

    def test_empty_input(self):
        assert md("") == ""


class TestTemplates:
    def test_page_has_csp_and_nav(self):
        html = render_page("T", "D", "<p>x</p>", current="index.html")
        assert "Content-Security-Policy" in html
        assert 'aria-current="page"' in html
        assert 'lang="zh-Hans"' in html

    def test_css_no_external_urls(self):
        assert "http://" not in CSS and "https://" not in CSS
        assert "@media print" in CSS and "prefers-color-scheme" in CSS

    def test_nav_all_items(self):
        nav = render_nav("memos.html")
        assert all(x in nav for x in ("index.html", "memos.html", "region.html", "search.html"))
        # 运维页按 v1 的版式放进页脚，不再占顶栏
        assert "forecasts.html" not in nav and "kb.html" not in nav

    def test_title_escaped(self):
        assert "<script>" not in render_page("<script>", "d", "")


class TestPages:
    def test_home_lists_items(self, sample_items):
        html = home("2026-12-14", sample_items, [])
        # 页面标题由模板 masthead 渲染，页面函数只出正文
        assert "Fed signals" in html
        assert "<h1" not in html

    def test_home_shows_relative_time(self, sample_items):
        html = home("2026-12-14", sample_items, [])
        # 演示材料发布于 2026-12-10..14，相对「今天」应为天数或今天
        assert ("天前" in html) or ("今天" in html)

    def test_home_empty_state(self):
        assert "宁缺毋滥" in home("2026-12-14", [], [])

    def test_home_with_memos(self, sample_items):
        html = home(
            "2026-12-14",
            sample_items,
            [
                {
                    "slug": "fed-path",
                    "question": "Fed 路径?",
                    "confidence": "high",
                    "memo_date": "2026-12-01",
                }
            ],
        )
        assert "memo-fed-path.html" in html

    def test_item_source_escaped(self, sample_items):
        evil = sample_items[0]
        evil.source = "<script>x</script>"
        assert "<script>" not in home("d", [evil], [])

    def test_memos_index_empty(self):
        assert "还没有备忘" in memos_index([])

    def test_memos_index_rows(self):
        html = memos_index(
            [
                {
                    "slug": "s",
                    "question": "q",
                    "confidence": "low",
                    "memo_date": "2026-12-01",
                    "review_date": "2027-03-01",
                    "pillar": "fx",
                }
            ]
        )
        # 页面出现中文主线名「汇率」，而不是内部 slug "fx"
        assert "memo-s.html" in html
        assert "汇率" in html
        assert ">fx<" not in html

    def test_memo_page_sections(self):
        memo = {
            "question": "Q",
            "memo_date": "2026-12-01",
            "review_date": "2027-03-01",
            "confidence": "medium",
            "scenarios": [{"name": "hard landing", "prob": 35}],
            "triggers": [{"id": "t1", "description": "CPI 上行"}],
            "forecasts": [{"question": "10Y > 4", "prob": 60}],
            "invalidation": "CPI < 2",
        }
        html = memo_page(memo, "<p>body</p>", [])
        for token in (
            "情景与概率",
            "hard landing",
            "35%",
            "触发条件",
            "可结算子预测",
            "论证",
            "失效条件",
        ):
            assert token in html

    def test_forecasts_page_with_stats(self):
        html = forecasts_page(
            [{"slug": "m", "question": "q", "total": 4, "settled": 3}],
            {"brier": 0.18, "total": 10, "settled": 7, "unresolved": 3},
            [{"bin": "60-70%", "n": 5, "predicted": 0.65, "observed": 0.6}],
        )
        assert "Brier" in html and "18.0%" in html and "可靠性曲线" in html

    def test_forecasts_page_no_data(self):
        assert "无法结算" in forecasts_page([], {}, [])

    def test_pillars_page_all_eight(self):
        html = pillars_page()
        # 版式从 v1 移植：每根主线一段 h2 + 一张口径表（caliber），不是卡片网格
        assert html.count('<ul class="caliber">') == 8

    def test_pillars_page_shows_mechanism(self):
        html = pillars_page()
        assert "机制" in html and "指标" in html and "误区" in html

    def test_pillars_page_handles_missing_data(self, monkeypatch):
        import geointel.core.frameworks as fw

        def boom(*a, **k):
            raise RuntimeError("no config")

        monkeypatch.setattr(fw, "load_frameworks", boom)
        assert "框架数据未加载" in pillars_page()

    def test_lenses_page(self, sample_items):
        html = lenses_page(sample_items)
        assert "新加坡" in html  # 中文透镜名
        assert "MAS keeps policy band" in html  # Singapore 材料命中

    def test_lenses_page_empty(self):
        assert "没有命中" in lenses_page([])

    def test_calendar_page(self):
        html = calendar_page([{"date": "2026-12-18", "title": "BOJ", "region": "jp"}])
        assert "BOJ" in html

    def test_calendar_empty(self):
        assert "暂无" in calendar_page([])

    def test_about_page(self):
        html = about_page("2.0.0", {"items": 10, "memos": 2, "settled": 5})
        assert "四条原则" in html and "2.0.0" in html and "10" in html

    def test_section_summary_groups(self, sample_items):
        html = section_summary(sample_items)
        assert "货币政策" in html or "大宗商品" in html


class TestSiteBuilder:
    def _seed_memos(self, settings: Settings, count: int = 2) -> None:
        data = settings.resolved_data()
        for i in range(count):
            slug = f"memo-{i}"
            (data / f"{slug}.json").write_text(
                json.dumps(
                    {
                        "slug": f"m{i}",
                        "question": f"Question {i}?",
                        "memo_date": "2026-12-01",
                        "review_date": "2027-03-01",
                        "confidence": "medium",
                        "scenarios": [{"name": "a", "prob": 60}, {"name": "b", "prob": 40}],
                        "triggers": [{"id": "t", "description": "d"}],
                        "forecasts": [],
                        "invalidation": "x",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (data / f"{slug}.md").write_text(f"# Memo {i}\n\n正文 **加粗**。", encoding="utf-8")

    def test_build_writes_all_pages(self, settings: Settings, seeded_store: Store):
        self._seed_memos(settings)
        report = SiteBuilder(settings, seeded_store).build()
        assert report.written >= 8
        assert not report.dead_links, report.dead_links
        docs = settings.resolved_docs()
        for name in (
            "index.html",
            "memos.html",
            "forecasts.html",
            "pillars.html",
            "lenses.html",
            "calendar.html",
            "about.html",
            "feed.xml",
            "memo-m0.html",
            "memo-m1.html",
        ):
            assert (docs / name).exists(), name

    def test_incremental_skips_unchanged(self, settings: Settings, seeded_store: Store):
        builder = SiteBuilder(settings, seeded_store)
        first = builder.build()
        assert first.written > 0
        second = builder.build()
        # kb.html 例外：第一次构建时目录里还没有它（空库保护会放行写出），
        # 第二次就存在了 —— 增量比较的基准变了。它是唯一的例外。
        assert second.written <= 1
        assert second.skipped == len(second.pages) - second.written

    def test_full_rebuild_writes_everything(self, settings: Settings, seeded_store: Store):
        SiteBuilder(settings, seeded_store).build()
        report = SiteBuilder(settings, seeded_store, incremental=False).build()
        assert report.skipped == 0 and report.written >= 8

    def test_dead_link_detected(self, settings: Settings, seeded_store: Store):
        out = settings.resolved_docs()
        out.mkdir(parents=True, exist_ok=True)
        (out / "broken.html").write_text('<a href="missing.html">x</a>')
        assert any("missing.html" in d for d in check_links(out))

    def test_check_links_ignores_external(self, tmp_path: Path):
        (tmp_path / "a.html").write_text('<a href="https://x.com/y">e</a><a href="#top">t</a>')
        assert check_links(tmp_path) == []

    def test_load_memos_reads_md_body(self, settings: Settings):
        self._seed_memos(settings, 1)
        memos = load_memos(settings.resolved_data())
        assert memos[0]["body"].startswith("# Memo 0")

    def test_load_memos_skips_invalid_json(self, settings: Settings):
        (settings.resolved_data() / "memo-bad.json").write_text("{not json")
        assert load_memos(settings.resolved_data()) == []

    def test_feed_is_valid_rss(self, settings: Settings, seeded_store: Store):
        SiteBuilder(settings, seeded_store).build()
        feed = (settings.resolved_docs() / "feed.xml").read_text()
        assert feed.startswith("<?xml") and "<rss" in feed and "<item>" in feed

    def test_rss_escapes_xml(self, settings: Settings, seeded_store: Store):
        from geointel.core.models import Item

        seeded_store.upsert_items(
            [
                Item(
                    id="z",
                    source="s",
                    title="A & B <tag>",
                    link="https://e.com/z",
                    published="2026-12-10",
                )
            ]
        )
        SiteBuilder(settings, seeded_store).build()
        feed = (settings.resolved_docs() / "feed.xml").read_text()
        assert "A &amp; B &lt;tag&gt;" in feed

    def test_kb_pages_rendered(self, settings: Settings, seeded_store: Store):
        from geointel.analysis.kb import Entry, Fact
        from geointel.analysis.kb_store import KnowledgeBase

        KnowledgeBase(seeded_store).save(
            Entry(
                slug="美联储", kind="org", title="美联储", facts=[Fact("降息 25bp", ["item:abc"])]
            )
        )
        report = SiteBuilder(settings, seeded_store).build()
        docs = settings.resolved_docs()
        # 详情页在子目录里，和线上同构：kb/<slug>.html
        assert (docs / "kb.html").exists() and (docs / "kb" / "美联储.html").exists()
        assert not report.dead_links, report.dead_links
        assert "美联储" in (docs / "kb.html").read_text()

    def test_search_index_written(self, settings: Settings, seeded_store: Store):
        report = SiteBuilder(settings, seeded_store).build()
        docs = settings.resolved_docs()
        assert (docs / "search.html").exists() and (docs / "search.json").exists()
        assert report.search["entries"] >= 8

    def test_nav_includes_kb_and_search(self, settings: Settings, seeded_store: Store):
        SiteBuilder(settings, seeded_store).build()
        index = (settings.resolved_docs() / "index.html").read_text()
        assert "kb.html" in index and "search.html" in index

    def test_manifest_written(self, settings: Settings, seeded_store: Store):
        SiteBuilder(settings, seeded_store).build()
        manifest = json.loads((settings.resolved_docs() / "render_manifest.json").read_text())
        assert "index.html" in manifest and len(manifest["index.html"]) == 40

    def test_build_report_dict(self, settings: Settings, seeded_store: Store):
        report = SiteBuilder(settings, seeded_store).build()
        d = report.to_dict()
        assert {"pages", "written", "skipped", "dead_links", "duration_ms"} <= set(d)


class TestRegionPage:
    """10+3 页面：三个分区、空态、导航入口。"""

    def _material(self):
        from geointel.analysis.region import amro_material
        from geointel.core.models import Item

        items = [
            Item(
                id="a1",
                source="AMRO",
                title="AMRO Regional Economic Outlook 2027",
                region="asean3",
                category="amro",
                summary="growth steady",
                published="2026-12-10T00:00:00Z",
            ),
            Item(
                id="a2",
                source="BSP",
                title="Philippines inflation accelerates to 4.1%",
                region="ph",
                category="macro_policy",
                summary="food prices",
                published="2026-12-09T00:00:00Z",
            ),
        ]
        return amro_material(items, [{"slug": "x", "question": "东盟财政赤字会否扩大？"}])

    def test_three_sections_render(self):
        from geointel.render.region_pages import region_page

        html = region_page(self._material())
        assert "机构研究" in html and "区域宏观信号" in html
        assert "相关判断" in html and "覆盖情况" in html
        assert "AMRO Regional Economic Outlook" in html

    def test_empty_state(self):
        from geointel.analysis.region import RegionalMaterial
        from geointel.render.region_pages import region_page

        html = region_page(RegionalMaterial())
        assert "没有命中" in html

    def test_nav_has_region_entry(self):
        from geointel.render.templates import NAV_ITEMS

        assert ("region.html", "区域宏观研究") in NAV_ITEMS


class TestDisplayTranslation:
    """显示层译文：有译文显示中文，原题进 title 属性（翻译不吞原文）。"""

    def _item(self, **kw):
        from geointel.core.models import Item

        base = {
            "id": "i1",
            "source": "AMRO",
            "title": "AMRO sees 4.3% growth in 2027",
            "region": "asean3",
            "category": "amro",
            "summary": "s",
            "published": "2026-12-10T00:00:00Z",
            "link": "https://example.com/x",
        }
        base.update(kw)
        return Item(**base)

    def test_translated_title_shown_with_original_in_hover(self):
        from geointel.render.item_list import item_list

        tr = {"AMRO sees 4.3% growth in 2027": "AMRO 预计 2027 年增长 4.3%"}
        html = item_list([self._item()], tr=tr)
        assert "AMRO 预计 2027 年增长 4.3%" in html
        assert 'title="AMRO sees 4.3% growth in 2027"' in html
        assert "example.com" in html  # 原链接不被翻译影响

    def test_untranslated_title_stays_original(self):
        from geointel.render.item_list import item_list

        html = item_list([self._item()], tr={})
        assert "AMRO sees 4.3% growth in 2027" in html
        # 没有译文就不加 hover 属性，避免出现重复的 title
        assert 'title="AMRO sees' not in html

    def test_no_tr_argument_behaves_as_before(self):
        from geointel.render.item_list import item_list

        assert "AMRO sees 4.3%" in item_list([self._item()])

    def test_translation_is_escaped(self):
        from geointel.render.item_list import item_list

        tr = {"AMRO sees 4.3% growth in 2027": "<script>alert(1)</script>"}
        html = item_list([self._item()], tr=tr)
        assert "<script>" not in html
        assert "&lt;script&gt;" in html

    def test_builder_survives_translate_failure(self, tmp_path):
        from geointel.render.enrich import load_translations

        class Boom:
            def complete(self, *a, **k):
                raise RuntimeError("provider down")

        assert load_translations([self._item()], Boom(), tmp_path / "t.json", tmp_path) == {}

    def test_builder_offline_uses_cache_only(self, tmp_path):
        from geointel.analysis.i18n import save_cache
        from geointel.render.enrich import load_translations

        path = tmp_path / "t.json"
        save_cache({"AMRO sees 4.3% growth in 2027": "AMRO 预计增长 4.3%"}, path)
        out = load_translations([self._item()], None, path, tmp_path)
        assert out["AMRO sees 4.3% growth in 2027"] == "AMRO 预计增长 4.3%"


class TestBuilderPassesTranslations:
    """回归：builder 必须把译文传给每一处列表渲染，漏一处就退化。"""

    def test_home_and_region_both_receive_tr(self, tmp_path, monkeypatch):
        import geointel.render.builder as b

        seen: dict[str, object] = {}

        def fake_home(*a, **kw):
            seen["home"] = kw.get("tr")
            return "<p>home</p>"

        def fake_region(*a, **kw):
            seen["region"] = kw.get("tr")
            return "<p>region</p>"

        monkeypatch.setattr(b.pages, "home", fake_home)
        monkeypatch.setattr(b.region_pages, "region_page", fake_region)
        monkeypatch.setattr(b, "load_translations", lambda *a, **k: {"X": "某译"})
        out = tmp_path / "site"
        out.mkdir()
        from geointel.core.config import Settings

        b.SiteBuilder(settings=Settings()).build(out)
        assert seen["home"] == {"X": "某译"}
        assert seen["region"] == {"X": "某译"}


class TestReviewPage:
    """复盘页：战绩卡、已对账、待对账、自检四个分区，以及"不充战绩"的空态。"""

    def _rows(self, outcomes=None):
        from geointel.analysis.review import build_rows

        memos = [
            {
                "slug": "a",
                "question": "会不会再降一次？",
                "memo_date": "2026-09-01",
                "review_date": "2026-12-01",
                "scenarios": [{"name": "是", "prob": 55}, {"name": "否", "prob": 45}],
            },
            {
                "slug": "b",
                "question": "赤字会不会恶化？",
                "memo_date": "2026-12-14",
                "review_date": "2027-03-14",
                "scenarios": [{"name": "会", "prob": 50}, {"name": "不会", "prob": 50}],
            },
        ]
        return build_rows(memos, outcomes or {})

    def test_empty_state_honest(self):
        from geointel.render.review_pages import review_page

        html = review_page([])
        assert "还没有备忘需要复盘" in html

    def test_no_formal_review_no_fake_record(self):
        from geointel.render.review_pages import review_page

        html = review_page(self._rows())
        # 一份都没对账：不能出现"0 次失败"式的假战绩
        # 版式是 v1 的「判断账本」数据条：竖排标签 + 大数字 + 小字脚注
        assert 'class="lv-strip"' in html
        assert "不拿「0 次失败」充战绩" in html
        # 竖排标签按字拆开输出，避免依赖字体的竖排度量
        for ch in "判断账本":
            assert f"<i>{ch}</i>" in html

    def test_reviewed_section_with_bad_score(self):
        from geointel.render.review_pages import review_page

        html = review_page(
            self._rows(
                {
                    "a": {
                        "occurred": "否",
                        "top_hit": False,
                        "brier": 0.4,
                        "calibration": 70.0,
                        "reason": "证据 [1]",
                    }
                }
            )
        )
        assert "已对账" in html
        assert "主情景未中" in html  # 难看的结论照实显示
        assert "0.4" in html
        assert "证据 [1]" in html

    def test_early_registration_flagged(self):
        from geointel.render.review_pages import review_page

        html = review_page(
            self._rows({"a": {"occurred": "是", "top_hit": True, "brier": 0.1, "early": True}})
        )
        assert "提前登记" in html

    def test_pending_section(self):
        from geointel.render.review_pages import review_page

        html = review_page(self._rows())
        assert "待对账" in html
        assert "赤字会不会恶化" in html

    def test_bad_probability_sum_flagged(self):
        from geointel.analysis.review import build_rows
        from geointel.render.review_pages import review_page

        rows = build_rows(
            [
                {
                    "slug": "x",
                    "question": "加不满",
                    "memo_date": "2026-12-01",
                    "review_date": "2027-01-01",
                    "scenarios": [{"name": "a", "prob": 50}, {"name": "b", "prob": 30}],
                }
            ],
            {},
        )
        html = review_page(rows)
        assert "备忘自检" in html and "合计 80%" in html

    def test_question_is_escaped(self):
        from geointel.analysis.review import build_rows
        from geointel.render.review_pages import review_page

        rows = build_rows(
            [
                {
                    "slug": "x",
                    "question": "<script>x</script>",
                    "memo_date": "2026-12-01",
                    "review_date": "2027-01-01",
                    "scenarios": [],
                }
            ],
            {},
        )
        html = review_page(rows)
        assert "<script>x</script>" not in html
        assert "&lt;script&gt;" in html

    def test_nav_has_review_entry(self):
        from geointel.render.templates import NAV_ITEMS

        assert ("review.html", "战绩") in NAV_ITEMS
