"""10+3 区域板块规则测试：v1 的踩坑规则逐条钉住。"""

from __future__ import annotations

import json

from geointel.analysis.region import (
    CORE_MACRO_TERMS,
    JUNK_TERMS,
    WEAK_MACRO_TERMS,
    LensConfig,
    amro_material,
    country_code_for_item,
    diversify,
    hit,
    is_acceptable,
    load_lens,
    region_group,
    strip_publisher,
)
from geointel.core.models import Item


def _item(  # noqa: PLR0917
    title: str = "",
    source: str = "src",
    region: str = "",
    category: str = "macro_policy",
    summary: str = "",
    published: str = "2026-12-10T00:00:00Z",
) -> Item:
    return Item(
        id=title[:12] or "x",
        source=source,
        title=title,
        region=region,
        category=category,
        summary=summary,
        published=published,
    )


class TestHit:
    def test_ascii_word_boundary(self):
        # 裸子串会把 BIS 命中到 Guinea-Bissau
        assert hit("Guinea-Bissau economy", ["bis"]) is False
        assert hit("BIS quarterly review", ["bis"]) is True

    def test_data_not_database(self):
        assert hit("database migration", ["data"]) is False
        assert hit("data release", ["data"]) is True

    def test_plural_allowed(self):
        assert hit("export controls tightened", ["export control"]) is True

    def test_cjk_substring(self):
        assert hit("东盟财长会议", ["东盟"]) is True

    def test_empty_terms(self):
        assert hit("anything", []) is False


class TestStripPublisher:
    def test_strips_short_publisher(self):
        assert (
            strip_publisher("Inflation rises - Monetary Authority of Singapore")
            == "Inflation rises"
        )

    def test_keeps_long_tail(self):
        title = "A very long headline that continues - and has many more words afterwards than six"
        assert strip_publisher(title) == title

    def test_no_separator(self):
        assert strip_publisher("Simple headline") == "Simple headline"

    def test_empty(self):
        assert strip_publisher("") == ""


class TestAcceptable:
    def test_rejects_short_title(self):
        assert is_acceptable(_item(title="Too short")) is False

    def test_rejects_junk_pages(self):
        for junk in (
            "Reserves Template - data.bnm.gov.my",
            "Annual Report - Bank of Thailand",
            "Please subscribe to our newsletter today",
        ):
            assert is_acceptable(_item(title=junk)) is False, junk

    def test_rejects_courtesy_visits(self):
        for t in (
            "Central bank received a delegation from Growth Lab",
            "Governor paid a visit to the ministry headquarters",
        ):
            assert is_acceptable(_item(title=t)) is False, t

    def test_accepts_real_headline(self):
        assert is_acceptable(_item(title="Bank Indonesia cuts policy rate by 25bp")) is True

    def test_rejects_dash_prefix(self):
        assert is_acceptable(_item(title="- leading dash headline here")) is False


class TestRegionGroup:
    def test_official_region_code_wins(self):
        # 「Bank of Thailand」标题里没有国名，靠 region 代码分组
        it = _item(title="Bank of Thailand holds rate", region="th")
        assert region_group(it) == "th"
        assert country_code_for_item(it) == "th"

    def test_title_match(self):
        assert region_group(_item(title="Vietnam FDI approvals rise")) == "vietnam"

    def test_hong_kong_specific_before_china(self):
        it = _item(title="Hong Kong SAR, China budget deficit widens")
        assert country_code_for_item(it) == "hk"

    def test_unknown_group(self):
        assert region_group(_item(title="Peru hikes rates sharply")) == "other"
        assert country_code_for_item(_item(title="Peru hikes rates sharply")) == ""


class TestDiversify:
    def test_rotation_limits_per_group(self):
        rows = [_item(title=f"China growth story number {i}") for i in range(5)]
        rows += [_item(title=f"Japan inflation report number {i}") for i in range(3)]
        out = diversify(rows, per_group=2)
        assert len(out) == 4  # 每组最多 2 条

    def test_rotation_interleaves(self):
        rows = [_item(title=f"China growth {i}") for i in range(2)]
        rows += [_item(title=f"Japan inflation {i}") for i in range(2)]
        groups = [region_group(i) for i in diversify(rows, per_group=2)]
        assert groups[0] != groups[1]  # 交替，而不是先列完中国

    def test_empty(self):
        assert diversify([]) == []


class TestAmroMaterial:
    def test_amro_category_passes_without_research_terms(self):
        # AMRO 本身是研究机构，产出即是研究品，不过滤
        it = _item(title="AMRO staff note on regional surveillance", category="amro")
        out = amro_material([it], [])
        assert len(out.published) == 1

    def test_asean3_needs_institution_terms(self):
        yes = _item(title="ASEAN secretariat publishes outlook report", category="asean3")
        no = _item(title="ASEAN secretariat hosts courtesy dinner event", category="asean3")
        out = amro_material([yes, no], [])
        assert len(out.published) == 1 and "outlook" in out.published[0].title.lower()

    def test_regional_needs_region_and_macro(self):
        ok = _item(title="Indonesia inflation accelerates to 4.1%")
        only_region = _item(title="Indonesia wins football championship")
        out = amro_material([ok, only_region], [])
        assert len(out.regional) == 1 and "inflation" in out.regional[0].title

    def test_weak_macro_term_only_for_official(self):
        # 非官方源命中弱词（tax）不够
        blog = _item(title="Tax changes in Indonesia explained", source="blog")
        official = _item(
            title="Indonesia tax revenue target raised", source="kemenkeu", region="id"
        )
        out = amro_material([blog, official], [])
        assert len(out.regional) == 1
        assert out.regional[0].source == "kemenkeu"

    def test_global_only_source_excluded(self):
        it = _item(title="Indonesia inflation surges sharply", source="gn-reuters-macro")
        assert amro_material([it], []).regional == []

    def test_publisher_stripped_for_matching(self):
        # 标题带社名（含 monetary），剥离后只剩礼节新闻 → 不应通过
        it = _item(
            title="Delegation meets officials - Monetary Authority of Singapore", region="sg"
        )
        assert amro_material([it], []).regional == []

    def test_country_coverage_counts_and_latest(self):
        a = _item(
            title="Thailand inflation rises again", region="th", published="2026-12-01T00:00:00Z"
        )
        b = _item(
            title="Thailand budget deficit widens", region="th", published="2026-12-09T00:00:00Z"
        )
        out = amro_material([a, b], [])
        assert out.country_coverage["th"]["count"] == 2
        assert out.country_coverage["th"]["latest"] == "2026-12-09T00:00:00Z"
        assert out.country_coverage["vn"]["count"] == 0

    def test_decision_matching(self):
        decisions = [{"question": "东盟财政赤字是否扩大？"}, {"question": "美国通胀路径如何？"}]
        out = amro_material([], decisions)
        assert len(out.decisions) == 1

    def test_limits_echoed(self):
        out = amro_material([], [], published_limit=3, regional_limit=5, decision_limit=2)
        assert out.limits == {"published": 3, "regional": 5, "decisions": 2}

    def test_counts_match_lists(self):
        it = _item(title="AMRO publishes regional outlook", category="amro")
        out = amro_material([it], [{"question": "东盟问题"}])
        assert out.counts == (1, 0, 1)

    def test_regional_sorted_by_date_desc(self):
        old = _item(title="Malaysia growth slows", published="2026-11-01T00:00:00Z")
        new = _item(title="Malaysia inflation rises", published="2026-12-09T00:00:00Z")
        out = amro_material([old, new], [])
        assert out.regional[0].published > out.regional[1].published


class TestChineseTitles:
    """v1 的宏观词表全是英文，中文标题的条目永远进不了区域一节（漏配，非设计）。"""

    def test_chinese_macro_title_enters_regional(self):
        it = _item(title="央行加大逆回购投放，人民币中间价连续三日下调", region="cn")
        out = amro_material([it], [])
        assert len(out.regional) == 1
        assert out.country_coverage["cn"]["count"] == 1

    def test_chinese_non_macro_title_still_rejected(self):
        it = _item(title="东盟运动会开幕，多国代表团参加", region="th")
        assert amro_material([it], []).regional == []

    def test_english_terms_unaffected(self):
        assert (
            len(amro_material([_item(title="Japan inflation hits fresh high")], []).regional) == 1
        )


class TestConfig:
    def test_repo_config_loads(self):
        cfg = load_lens()
        assert cfg.lens_id == "asean3"
        assert len(cfg.core_macro_terms) >= len(CORE_MACRO_TERMS)
        assert "通胀" in cfg.core_macro_terms
        assert len(cfg.junk_terms) == len(JUNK_TERMS)
        assert len(cfg.weak_macro_terms) == len(WEAK_MACRO_TERMS)

    def test_missing_file_falls_back(self):
        cfg = load_lens("/nonexistent/lens.json")
        assert cfg.country_names_zh and cfg.core_macro_terms

    def test_corrupt_file_falls_back(self, tmp_path):
        p = tmp_path / "bad.json"
        p.write_text("{not json")
        assert load_lens(p).lens_id == "asean3"

    def test_partial_config_overrides(self, tmp_path):
        p = tmp_path / "lens.json"
        p.write_text(json.dumps({"id": "x", "constants": {"CORE_MACRO_TERMS": ["zzz"]}}))
        cfg = load_lens(p)
        assert cfg.core_macro_terms == ("zzz",)
        assert cfg.junk_terms == JUNK_TERMS  # 未覆盖的用默认

    def test_custom_config_used_by_filter(self, tmp_path):
        cfg = LensConfig(
            core_macro_terms=("specialword",),
            country_codes={},
            country_names_zh={"id": "印尼"},
            region_group_to_code={"indonesia": "id"},
        )
        it = _item(title="Indonesia specialword happens now")
        assert len(amro_material([it], [], cfg=cfg).regional) == 1
        it2 = _item(title="Indonesia inflation happens now")
        assert amro_material([it2], [], cfg=cfg).regional == []


class TestLensContract:
    """透镜的数据契约：每个透镜都必须有 label_zh 和 keywords。

    这个测试的存在理由：类型标注曾写成 dict[str, dict[str, list[str]]]，
    而实际数据里 label_zh 是字符串、supply-chain 干脆没这个键。mypy 报了
    12 个 dict-item 错误，但被 CI 的 `|| true` 丢掉了。渲染层用 .get() 兜住，
    所以线上没炸——错误就这样活了很久。

    契约用测试固化，比类型标注更可靠：标注只在那个人跑 mypy 且不忽略时才生效。
    """

    def test_every_lens_declares_label_and_keywords(self):
        from geointel.core.taxonomy import LENSES

        for lens, spec in LENSES.items():
            assert "label_zh" in spec, f"透镜 {lens} 没有 label_zh，渲染层只能退回显示 slug"
            assert spec["label_zh"], f"透镜 {lens} 的 label_zh 是空的"
            assert isinstance(spec["label_zh"], str), f"透镜 {lens} 的 label_zh 必须是字符串"
            assert spec.get("keywords"), f"透镜 {lens} 没有关键词，永远匹配不到东西"

    def test_lens_labels_are_unique(self):
        """两个透镜同名，页面上会分不清哪个是哪个。"""
        from geointel.core.taxonomy import LENSES

        labels = [s["label_zh"] for s in LENSES.values()]
        assert len(labels) == len(set(labels)), "透镜中文名重复"

    def test_all_three_cross_cutting_lenses_exist(self):
        from geointel.core.taxonomy import LENSES

        assert set(LENSES) >= {"supply-chain", "china-spillover", "us-rates"}
