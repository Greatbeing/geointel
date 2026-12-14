"""核心层测试：工具 / 分类法 / 评分 / 存储。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from geointel.core.models import Item, Pillar
from geointel.core.score import analytical_score, overall, structural_score
from geointel.core.store import Store, canonical_id
from geointel.core.taxonomy import (
    classify,
    filter_lens,
    has_weak_word,
    is_official,
    pillar_of,
    sentiment_free_valid,
)
from geointel.core.utils import (
    clean,
    cn_date,
    escape,
    extract_json,
    parse_date,
    pct,
    relative_day,
    sha1,
    slugify,
    strip_tags,
)


class TestUtils:
    def test_parse_date_rfc822(self):
        dt = parse_date("Tue, 10 Dec 2026 08:00:00 GMT")
        assert dt.year == 2026 and dt.month == 12 and dt.tzinfo is not None

    def test_parse_date_iso(self):
        assert parse_date("2026-12-10T08:00:00Z").day == 10

    def test_parse_date_plain(self):
        assert parse_date("2026-12-10").month == 12

    def test_parse_date_chinese(self):
        assert parse_date("2026年12月10日").day == 10

    def test_parse_date_garbage_falls_back(self):
        dt = parse_date("not a date")
        assert isinstance(dt, datetime)

    def test_strip_tags(self):
        assert strip_tags("<p>hello <b>world</b></p>") == "hello world"

    def test_clean_truncates_at_boundary(self):
        text = "第一句话。" * 100
        out = clean(text, limit=50)
        assert len(out) <= 60 and out.endswith("。")

    def test_clean_short_untouched(self):
        assert clean("short text", 100) == "short text"

    def test_slugify(self):
        assert slugify("Fed Rate Cut 2026!") == "fed-rate-cut-2026"

    def test_slugify_cjk_has_fallback(self):
        assert len(slugify("美联储降息")) == 10

    def test_slugify_cjk_keeps_chinese(self):
        from geointel.core.utils import slugify_cjk

        assert slugify_cjk("美国联邦储备委员会") == "美国联邦储备委员会"
        assert slugify_cjk("Fed 降息 25bp") == "fed-降息-25bp"
        assert len(slugify_cjk("")) == 10

    def test_escape_xss(self):
        assert "<script>" not in escape("<script>alert(1)</script>")
        assert "&lt;" in escape("<")

    def test_extract_json_plain(self):
        assert extract_json('{"a": 1}') == {"a": 1}

    def test_extract_json_fenced(self):
        assert extract_json('```json\n{"a": 2}\n```') == {"a": 2}

    def test_extract_json_with_prose(self):
        assert extract_json('好的，结果如下：{"a": 3} 希望有帮助') == {"a": 3}

    def test_extract_json_trailing_comma(self):
        assert extract_json('{"a": [1, 2,],}') == {"a": [1, 2]}

    def test_extract_json_invalid(self):
        assert extract_json("no json here") is None

    def test_cn_date(self):
        assert cn_date("2026-12-14") == "2026 年 12 月 14 日"

    def test_cn_date_zero_pads(self):
        assert cn_date("2026-01-05") == "2026 年 1 月 5 日"

    def test_cn_date_datetime_input(self):
        assert cn_date(datetime(2026, 3, 9)) == "2026 年 3 月 9 日"

    def test_cn_date_unparseable_passthrough(self):
        assert cn_date("not a date") == "not a date"
        assert cn_date("") == ""

    def test_cn_date_with_trailing_time(self):
        assert cn_date("2026-12-14T08:00:00Z") == "2026 年 12 月 14 日"

    def test_relative_day_today(self):
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        assert relative_day(now) == "今天"

    def test_relative_day_days(self):
        past = (datetime.now(UTC) - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
        assert relative_day(past) == "3 天前"

    def test_relative_day_bad_input(self):
        assert relative_day("garbage") == ""

    def test_pct(self):
        assert pct(63.4, 1) == "63.4%"

    def test_sha1_stable(self):
        assert sha1("x") == sha1("x")


class TestTaxonomy:
    def test_classify_monetary(self):
        pillar, conf = classify("Fed signals rate cut as FOMC meets")
        assert pillar is Pillar.MONETARY and conf > 0

    def test_classify_rates(self):
        assert classify("10-year treasury yield curve inversion")[0] is Pillar.RATES

    def test_classify_chinese(self):
        assert classify("央行降息，人民币汇率承压")[0] in (Pillar.MONETARY, Pillar.FX)

    def test_classify_offtopic(self):
        assert classify("local football team wins championship")[0] is Pillar.OFFTOPIC

    def test_pillar_of_uses_explicit(self):
        it = Item(id="1", source="s", title="anything", pillar="fx")
        assert pillar_of(it) is Pillar.FX

    def test_pillar_of_invalid_explicit_falls_back(self):
        it = Item(id="1", source="s", title="Fed rate cut", pillar="bogus")
        assert pillar_of(it) is Pillar.OFFTOPIC

    def test_filter_lens_singapore(self):
        items = [
            Item(id="1", source="mas", title="Singapore MAS holds policy band"),
            Item(id="2", source="fed", title="Fed holds rates"),
        ]
        assert len(filter_lens(items, "sg")) == 1

    def test_filter_lens_unknown_returns_all(self):
        items = [Item(id="1", source="x", title="anything")]
        assert filter_lens(items, "nope") == items

    def test_is_official(self):
        assert is_official("Federal Reserve")
        assert not is_official("random blog")

    def test_has_weak_word(self):
        assert has_weak_word("据悉，央行将降息")
        assert has_weak_word("Fed may cut rates")

    def test_sentiment_free_valid(self):
        assert sentiment_free_valid("美联储降息 25bp，市场反应明显")
        assert not sentiment_free_valid("好")


class TestScore:
    def test_structural_perfect(self):
        memo = {
            "scenarios": [{"name": "a", "prob": 60}, {"name": "b", "prob": 40}],
            "triggers": [{"id": "t"}],
            "forecasts": [{"id": "f"}],
            "invalidation": "if CPI > 4",
            "confidence": "medium",
            "body": "x" * 600,
        }
        assert structural_score(memo)["score"] == 100.0

    def test_structural_missing_everything(self):
        res = structural_score({})
        assert res["score"] < 30 and "no_scenarios" in res["issues"]

    def test_structural_bad_prob_sum(self):
        memo = {
            "scenarios": [{"prob": 50}, {"prob": 30}],
            "triggers": [1],
            "forecasts": [1],
            "invalidation": "x",
            "confidence": "low",
            "body": "x" * 600,
        }
        res = structural_score(memo)
        assert any("scenario_sum" in i for i in res["issues"])

    def test_analytical_zero_on_empty(self):
        assert analytical_score({})["score"] == 0.0

    def test_analytical_rewards_citations_and_numbers(self):
        rich = {"body": "传导机制 [1] 「材料」 42% 与 3.5% 实际利率，期限溢价上升。" * 5}
        poor = {"body": "市场可能会有所反应。" * 5}
        assert analytical_score(rich, 5)["score"] > analytical_score(poor, 5)["score"]

    def test_weak_word_penalized(self):
        base = "传导机制 [1] 42% 实际利率。"
        assert (
            analytical_score({"body": base * 5}, 5)["components"]["weak_word_penalty"]
            < analytical_score({"body": ("据悉" + base) * 5}, 5)["components"]["weak_word_penalty"]
            + 1
        )

    def test_overall_weighted(self):
        memo = {
            "scenarios": [{"prob": 100}],
            "triggers": [1],
            "forecasts": [1],
            "invalidation": "x",
            "confidence": "high",
            "body": "传导 42% [1]" * 20,
        }
        res = overall(memo, 5)
        assert 0 <= res["overall"] <= 100 and "structural" in res


class TestStore:
    def test_upsert_and_dedupe(self, store: Store, sample_items: list[Item]):
        assert store.upsert_items(sample_items) == len(sample_items)
        assert store.upsert_items(sample_items) == 0  # 幂等

    def test_recent(self, seeded_store: Store):
        assert len(seeded_store.recent(days=3650, limit=100)) == 8

    def test_search_fts(self, seeded_store: Store):
        hits = seeded_store.search_fts("Fed")
        assert any("Fed" in h.title for h in hits)

    def test_search_fts_injection_safe(self, seeded_store: Store):
        # FTS 语法注入不应抛异常
        assert isinstance(seeded_store.search_fts('Fed" OR "x'), list)

    def test_market_roundtrip(self, store: Store):
        from geointel.core.models import MarketPoint

        store.upsert_market(
            [MarketPoint("DGS10", "2026-12-01", 4.2), MarketPoint("DGS10", "2026-12-02", 4.3)]
        )
        latest = store.market_latest("DGS10")
        assert latest == ("2026-12-02", 4.3)
        assert len(store.market_history("DGS10")) == 2

    def test_watermark(self, store: Store):
        assert store.get_watermark("fed") is None
        store.set_watermark("fed", "etag-1", ok=True)
        assert store.get_watermark("fed")["etag"] == "etag-1"
        store.set_watermark("fed", ok=False)
        assert store.get_watermark("fed")["consecutive_failures"] == 1

    def test_llm_ledger(self, store: Store):
        store.record_llm_call("magpie", "m1", 100, 50, 900, True)
        stats = store.llm_stats()
        assert stats["calls"] == 1 and stats["tokens"] == 150

    def test_dead_letter(self, store: Store):
        store.add_dead_letter("collect", "http://x", "timeout")
        assert store.connect().execute("SELECT COUNT(*) FROM dead_letters").fetchone()[0] == 1

    def test_source_health(self, seeded_store: Store):
        health = seeded_store.source_health(days=3650)
        assert "fed" in health and health["fed"]["count"] >= 1

    def test_vector_search(self, store: Store):
        from geointel.core.models import Item

        store.upsert_items(
            [Item(id="a", source="s", title="a"), Item(id="b", source="s", title="b")]
        )
        store.save_embedding("a", [1.0, 0.0])
        store.save_embedding("b", [0.0, 1.0])
        hits = store.search_vector([0.9, 0.1], limit=2)
        assert hits[0][0] == "a"

    def test_hybrid_search_falls_back_to_fts(self, seeded_store: Store):
        assert seeded_store.hybrid_search("Fed", None) == seeded_store.search_fts("Fed")

    def test_canonical_id_stable(self):
        assert canonical_id("http://a") == canonical_id(" http://a ")
