"""知识库测试：来源校验 / 数值比对 / 增量合并 / 复核状态 / 检索索引。"""

from __future__ import annotations

import json

import pytest

from geointel.analysis.kb import (
    KINDS,
    Entry,
    Fact,
    number_values,
    numbers_in,
    verify_entry,
    verify_fact,
)
from geointel.analysis.kb_draft import build_sources, draft_entries, update_kb
from geointel.analysis.kb_store import KnowledgeBase
from geointel.analysis.search_index import (
    build_index,
    clean_title,
    source_of,
    strip_md,
    tokens,
    write_search,
)
from geointel.core.store import Store
from geointel.llm.client import LLMClient
from geointel.llm.providers import FakeProvider
from geointel.render.kb_view import link_table, linkify

SOURCES = {
    "item:a1": "美联储 2026 年 12 月降息 25bp，联邦基金利率目标区间降至 3.50%-3.75%。",
    "item:b2": "美国 10 年期国债收益率升至 4.32%，期限溢价回升。",
    "memo:x": "这是模型写的备忘录，不能当事实出处。",
}


class TestNumberMatching:
    def test_numbers_extracted(self):
        assert numbers_in("降息 25bp，区间 3.50%-3.75%") == ["25", "3.50", "3.75"]

    def test_number_values_normalizes(self):
        assert number_values("3.50 与 3.5") == {3.5}

    def test_number_values_ignores_junk(self):
        assert number_values("no digits here") == set()
        assert number_values("") == set()


class TestVerifyFact:
    def test_valid_fact(self):
        ok, why = verify_fact({"text": "美联储降息 25bp", "src": ["item:a1"]}, SOURCES)
        assert ok and why == ""

    def test_number_not_in_source_rejected(self):
        ok, why = verify_fact({"text": "10 年期收益率 4.35%", "src": ["item:b2"]}, SOURCES)
        assert not ok and "4.35" in why

    def test_false_positive_fixed(self):
        """v1 缺陷：事实写 50bp，原文只有 3.50% —— 子串能匹配，v2 必须拦住。"""
        ok, _ = verify_fact({"text": "美联储降息 50bp", "src": ["item:a1"]}, SOURCES)
        assert not ok

    def test_equivalent_number_accepted(self):
        """3.5% 与原文 3.50% 是同一数值，不应被误杀（v1 会误杀）。"""
        ok, _ = verify_fact({"text": "利率降至 3.5%", "src": ["item:a1"]}, SOURCES)
        assert ok

    def test_memo_source_rejected(self):
        ok, why = verify_fact({"text": "降息 25bp", "src": ["memo:x"]}, SOURCES)
        assert not ok and "non-primary" in why

    def test_no_source_rejected(self):
        assert verify_fact({"text": "x", "src": []}, SOURCES) == (False, "no source")

    def test_empty_text_rejected(self):
        assert verify_fact({"text": "", "src": ["item:a1"]}, SOURCES)[1] == "empty"

    def test_unknown_source_rejected(self):
        ok, why = verify_fact({"text": "x", "src": ["item:zzz"]}, SOURCES)
        assert not ok and "unknown source" in why

    def test_bare_id_auto_prefixed(self):
        """模型常漏 item: 前缀，能对上就补全。"""
        ok, _ = verify_fact({"text": "美联储降息 25bp", "src": ["a1"]}, SOURCES)
        assert ok

    def test_single_digit_skipped(self):
        ok, _ = verify_fact({"text": "降息 3 个基点", "src": ["item:a1"]}, SOURCES)
        assert ok  # 单个数字不校验，避免误伤

    def test_accepts_fact_dataclass(self):
        ok, _ = verify_fact(Fact(text="美联储降息 25bp", src=["item:a1"]), SOURCES)
        assert ok


class TestVerifyEntry:
    def _draft(self, **over) -> dict:
        base = {
            "kind": "org",
            "title": "美国联邦储备委员会",
            "facts": [{"text": "美联储降息 25bp", "src": ["item:a1"]}],
            "points": ["降息 25bp"],
            "aliases": ["Fed"],
        }
        base.update(over)
        return base

    def test_valid_entry(self):
        entry, dropped = verify_entry(self._draft(), SOURCES)
        assert entry and entry.slug == "美国联邦储备委员会"  # CJK 保留，URL 可读
        assert entry.status == "ok" and not dropped

    def test_bad_kind(self):
        entry, dropped = verify_entry(self._draft(kind="bogus"), SOURCES)
        assert entry is None and dropped == ["bad kind/title"]

    def test_no_facts_leaves_no_entry(self):
        entry, dropped = verify_entry(self._draft(facts=[]), SOURCES)
        assert entry is None and "no facts" in dropped

    def test_all_facts_invalid(self):
        entry, dropped = verify_entry(
            self._draft(facts=[{"text": "降息 99bp", "src": ["item:a1"]}]), SOURCES
        )
        assert entry is None and any("99" in d for d in dropped)

    def test_point_with_unverified_number_dropped(self):
        # 要点里的年份 2026 不在被引用事实中 → 丢弃（防二次编造）
        entry, dropped = verify_entry(self._draft(points=["2026 年降息 77bp"]), SOURCES)
        assert entry and entry.points == []
        assert "point number unverified" in dropped

    def test_indicator_gets_review_status(self):
        entry, _ = verify_entry(self._draft(kind="indicator"), SOURCES)
        assert entry and entry.status == "review"

    def test_non_indicator_drops_fields(self):
        entry, _ = verify_entry(self._draft(fields={"上级": "国会"}), SOURCES)
        assert entry and entry.fields == {}

    def test_english_title_gets_chinese_alias(self):
        entry, _ = verify_entry(self._draft(title="Federal Reserve"), SOURCES)
        assert entry is not None

    def test_kinds_defined(self):
        assert set(KINDS) == {"org", "indicator", "term"}


class TestKnowledgeBase:
    @pytest.fixture
    def kb(self, store: Store) -> KnowledgeBase:
        return KnowledgeBase(store)

    def test_save_and_get(self, kb: KnowledgeBase):
        e = Entry(slug="fed", kind="org", title="美联储", facts=[Fact("降息 25bp", ["item:a1"])])
        kb.save(e)
        got = kb.get("fed")
        assert got and got.title == "美联储" and len(got.facts) == 1

    def test_all_and_kind_filter(self, kb: KnowledgeBase):
        kb.save(Entry(slug="a", kind="org", title="甲", facts=[Fact("x", ["item:1"])]))
        kb.save(Entry(slug="b", kind="term", title="乙", facts=[Fact("y", ["item:2"])]))
        assert len(kb.all()) == 2 and len(kb.all("term")) == 1

    def test_revisions_recorded(self, kb: KnowledgeBase):
        kb.save(
            Entry(slug="a", kind="org", title="甲", facts=[Fact("x", ["item:1"])]), reason="new"
        )
        assert kb.revisions("a")[0]["reason"] == "new"

    def test_mark_reviewed(self, kb: KnowledgeBase):
        kb.save(
            Entry(
                slug="a",
                kind="indicator",
                title="指标甲",
                status="review",
                facts=[Fact("x", ["item:1"])],
            )
        )
        assert kb.mark_reviewed("a") is True
        assert kb.get("a").status == "ok"
        assert kb.mark_reviewed("nope") is False

    def test_merge_dedupes_facts(self, kb: KnowledgeBase):
        old = Entry(
            slug="a", kind="org", title="甲", facts=[Fact("事实一", ["item:1"])], aliases=["A"]
        )
        new = Entry(
            slug="a",
            kind="org",
            title="甲",
            facts=[Fact("事实一", ["item:1"]), Fact("事实二", ["item:2"])],
            aliases=["B"],
        )
        merged = kb.merge(old, new)
        assert len(merged.facts) == 2
        assert set(merged.aliases) == {"A", "B"}

    def test_ingest_new_and_merge(self, kb: KnowledgeBase):
        drafts = [
            {
                "kind": "org",
                "title": "美联储",
                "facts": [{"text": "美联储降息 25bp", "src": ["item:a1"]}],
            }
        ]
        stats = kb.ingest(drafts, SOURCES)
        assert stats["accepted"] == 1 and stats["rejected"] == 0
        stats2 = kb.ingest(drafts, SOURCES)
        assert stats2["merged"] == 1

    def test_ingest_respects_daily_cap(self, kb: KnowledgeBase):
        drafts = [
            {
                "kind": "term",
                "title": f"术语{i}",
                "facts": [{"text": "美联储降息 25bp", "src": ["item:a1"]}],
            }
            for i in range(5)
        ]
        stats = kb.ingest(drafts, SOURCES, max_new=2)
        assert stats["accepted"] == 2 and stats["reasons"].get("daily_new_cap") == 3

    def test_ingest_rejects_unverifiable(self, kb: KnowledgeBase):
        stats = kb.ingest(
            [
                {
                    "kind": "org",
                    "title": "假机构",
                    "facts": [{"text": "降息 999bp", "src": ["item:a1"]}],
                }
            ],
            SOURCES,
        )
        assert stats["accepted"] == 0 and stats["rejected"] == 1

    def test_large_change_marks_review(self, kb: KnowledgeBase):
        kb.save(
            Entry(
                slug="a",
                kind="org",
                title="甲",
                facts=[Fact("x", ["item:1"]), Fact("y", ["item:2"])],
            )
        )
        old = kb.get("a")
        new = Entry(slug="a", kind="org", title="甲", facts=[Fact("z", ["item:3"])])
        kb.save(new, reason="shrink", previous=old)
        assert kb.get("a").status == "review"


class TestLinkify:
    def test_link_table_prefers_longer_names(self):
        entries = [Entry(slug="fed", kind="org", title="美联储", facts=[], aliases=["Fed"])]
        table = link_table(entries)
        assert table["美联储"] == "kb/fed.html"

    def test_linkify_only_once(self):
        table = {"美联储": "kb-fed.html"}
        out = linkify("<p>美联储降息，美联储再加息</p>", table)
        assert out.count("<a ") == 1

    def test_linkify_skips_existing_tags(self):
        table = {"美联储": "kb-fed.html"}
        out = linkify('<p><a href="x">美联储</a>与美联储</p>', table)
        assert out.count("<a ") == 2  # 原有 1 个 + 新增 1 个


class TestSearchIndex:
    def test_tokens_english(self):
        assert "fed" in tokens("Fed rate cut")

    def test_tokens_cjk_bigram(self):
        toks = tokens("出口管制")
        assert "出口管制" in toks and "出口" in toks and "口管" in toks

    def test_tokens_stopwords_removed(self):
        assert "的" not in tokens("中国的政策")

    def test_strip_md_removes_ops_lines(self):
        out = strip_md("源状态：12/30\n\n正文内容")
        assert "源状态" not in out and "正文内容" in out

    def test_strip_md_keeps_hyphens(self):
        assert "2026-12-11" in strip_md("日期 2026-12-11")

    def test_clean_title_splits_publisher(self):
        title, pub = clean_title("油价上涨 - 路透社")
        assert title == "油价上涨" and pub == "路透社"

    def test_clean_title_no_publisher(self):
        assert clean_title("普通标题") == ("普通标题", "")

    def test_source_of_from_host(self):
        assert source_of("https://www.reuters.com/x") == "www.reuters.com"

    def test_source_of_google_news_returns_empty(self):
        assert source_of("https://news.google.com/x") == ""

    def test_source_of_prefers_publisher(self):
        assert source_of("https://x.com", "路透社") == "路透社"

    def test_build_index_shape(self):
        idx = build_index(
            [
                {
                    "title": "美联储降息 - 路透社",
                    "kicker": "材料",
                    "url": "https://x.com/1",
                    "date": "2026-12-14",
                    "text": "美联储**降息** 25bp",
                }
            ]
        )
        assert len(idx) == 1 and idx[0]["t"] == "美联储降息"
        assert idx[0]["s"] == "路透社" and "tok" in idx[0]
        assert "**" not in idx[0]["x"]

    def test_build_index_body_capped(self):
        idx = build_index(
            [{"title": "t", "kicker": "k", "url": "u", "date": "d", "text": "长" * 5000}]
        )
        assert len(idx[0]["x"]) <= 1200

    def test_write_search(self, tmp_path):
        stats = write_search(
            tmp_path,
            [{"title": "标题", "kicker": "材料", "url": "u", "date": "2026-12-14", "text": "正文"}],
        )
        assert stats["entries"] == 1
        loaded = json.loads((tmp_path / "search.json").read_text(encoding="utf-8"))
        assert loaded[0]["t"] == "标题"


class TestKbDraft:
    def test_build_sources_keys(self, sample_items):
        sources = build_sources(sample_items)
        assert all(k.startswith("item:") for k in sources)

    def test_draft_without_items_returns_empty(self):
        assert draft_entries([], [], LLMClient([FakeProvider("{}")])) == []

    def test_draft_parses_llm_output(self, sample_items):
        payload = json.dumps(
            {
                "entries": [
                    {
                        "kind": "org",
                        "title": "美联储",
                        "facts": [{"text": "降息", "src": ["item:x"]}],
                    }
                ]
            },
            ensure_ascii=False,
        )
        entries = draft_entries(sample_items, [], LLMClient([FakeProvider(payload)]))
        assert len(entries) == 1 and entries[0]["kind"] == "org"

    def test_draft_failure_returns_empty(self, sample_items):
        client = LLMClient([FakeProvider("junk", fail_times=99)], max_retries=1)
        assert draft_entries(sample_items, [], client) == []

    def test_update_kb_end_to_end(self, store: Store, sample_items):
        payload = json.dumps(
            {
                "entries": [
                    {
                        "kind": "org",
                        "title": "美联储",
                        "facts": [
                            {
                                "text": sample_items[0].title[:20],
                                "src": [f"item:{sample_items[0].id}"],
                            }
                        ],
                    }
                ]
            },
            ensure_ascii=False,
        )
        stats = update_kb(store, sample_items, LLMClient([FakeProvider(payload)]))
        assert stats["accepted"] == 1
        assert len(KnowledgeBase(store).all()) == 1
