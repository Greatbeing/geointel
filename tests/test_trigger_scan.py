"""触发器扫描的契约测试。

这些测试锁的是**判定口径**，不是具体数字。口径一变，工具给出的结论就变了，
而结论看起来永远很像真的——所以必须钉住。
"""

from __future__ import annotations

import json

from geointel.analysis.trigger_scan import (
    BACKGROUND_RATIO,
    MIN_COOCCURRENCE,
    Trigger,
    load_triggers,
    scan,
    summary,
)
from geointel.core.models import Item


def _item(i: int, title: str, summary: str = "") -> Item:
    return Item(
        id=f"i{i}",
        source="test",
        title=title,
        summary=summary,
        link=f"https://example.com/{i}",
        published="2026-12-01T00:00:00+00:00",
    )


def _trig(keywords: list[str], threshold: int = 1, kind: str = "count") -> Trigger:
    return Trigger(
        memo="m",
        id="t1",
        description="d",
        keywords=keywords,
        threshold=threshold,
        kind=kind,
    )


class TestLoadTriggers:
    def test_reads_json_fence_and_skips_broken(self, tmp_path):
        good = tmp_path / "a.md"
        good.write_text(
            "# 备忘\n\n```json\n"
            + json.dumps(
                {
                    "triggers": [
                        {"id": "t1", "description": "x", "keywords": ["foo"], "threshold": 2}
                    ]
                }
            )
            + "\n```\n",
            encoding="utf-8",
        )
        broken = tmp_path / "b.md"
        broken.write_text("```json\n{not json}\n```\n", encoding="utf-8")
        no_json = tmp_path / "c.md"
        no_json.write_text("# 只有正文\n", encoding="utf-8")

        got = load_triggers(tmp_path)
        assert len(got) == 1
        assert got[0].id == "t1"
        assert got[0].threshold == 2
        assert got[0].memo == "a"

    def test_missing_threshold_defaults_to_one(self, tmp_path):
        md = tmp_path / "a.md"
        md.write_text('```json\n{"triggers": [{"id": "t1", "keywords": ["x"]}]}\n```\n', "utf-8")
        assert load_triggers(tmp_path)[0].threshold == 1

    def test_value_type_is_not_scannable(self):
        """value 型（指数回撤 10%）必须被认成「扫不了」，
        否则它会被悄悄算进覆盖率，而已覆盖的其实是零。"""
        assert _trig(["x"], kind="value").scannable is False
        assert _trig([], kind="count").scannable is False
        assert _trig(["x"], kind="count").scannable is True


class TestMatchingDiscipline:
    def test_single_shared_word_does_not_count(self):
        """一条材料只命中了触发器里的一个词，不算命中。

        这是本模块最重要的口径：实测 chips t4 用单词匹配报出 339 条，
        其中 337 条只是文章里提到了 "China"。
        """
        trig = _trig(["rare earth", "export restrictions", "China", "retaliation"])
        items = [_item(0, "China's factory output rises"), _item(1, "US tariff threat")]
        hit = scan([trig], items)[0]
        assert hit.count == 0
        assert hit.raw_count == 1  # 原始命中确实有，但被口径挡掉了

    def test_two_distinct_substance_words_count(self):
        trig = _trig(["rare earth", "export restrictions", "China", "retaliation"])
        items = [
            _item(0, "China imposes new export restrictions on rare earth shipments to US"),
        ]
        hit = scan([trig], items)[0]
        assert hit.count == 1
        assert hit.matched_ids == {"i0"}

    def test_background_word_is_identified(self):
        """铺满语料的词要被认成背景词，并记在 background 里。

        判断依据是语料自身的词频，不是硬编码词表——换一批材料，
        「背景」的定义自己会跟着变。
        """
        trig = _trig(["China", "rare earth", "export restrictions"])
        items = [_item(i, "China macro daily") for i in range(20)] + [
            _item(99, "China restricts rare earth exports under new export restrictions")
        ]
        hit = scan([trig], items)[0]
        assert "China" in hit.background
        assert "rare earth" not in hit.background
        # 20 条只提 China 的不算，只有那条真事件算
        assert hit.count == 1

    def test_background_ratio_constant_is_not_absurd(self):
        assert 0.01 <= BACKGROUND_RATIO <= 0.5
        assert MIN_COOCCURRENCE >= 2, "降到 1 会重现 20 倍虚高"

    def test_ascii_word_boundary(self):
        """BIS 不能命中 Guinea-Bissau，data 不能命中 database。"""
        trig = _trig(["BIS", "sanctions"])
        items = [_item(0, "Guinea-Bissau database update")]
        assert scan([trig], items)[0].count == 0

    def test_cjk_substring_matches(self):
        trig = _trig(["稀土", "出口管制"])
        items = [_item(0, "中国宣布稀土出口管制新规")]
        assert scan([trig], items)[0].count == 1


class TestSynonymAdaptation:
    """同义词平铺 vs 多维合取，是两种完全不同的关键词结构。

    这一组测试锁的是「扫描器能分辨两者」，因为搞错的代价已经实测过：
    对平铺型强制双词共现，41 个触发器被误报成「从未触发」。
    """

    def test_synonym_list_fires_when_two_are_live(self):
        """同义词型：两个词各自被用过，且几乎不同时出现 → 命中任一个即算。

        真实语料就是这样：['协议','agreement','deal'] 里协议=0、
        agreement=15、deal=37，两个都活着但不共现。
        """
        trig = _trig(["agreement", "deal", "pact"])
        items = [_item(i, "Trade deal struck") for i in range(4)] + [
            _item(10 + i, "Trade agreement signed") for i in range(4)
        ]
        hit = scan([trig], items)[0]
        assert hit.count == 8, "同义词型应当命中任一即算"

    def test_single_live_word_is_treated_conservatively(self):
        """只有 1 个词有命中时是真歧义——保守判定，不触发。

        错判成同义词会重现「提到中国就算稀土管制落地」的 20 倍虚高。
        代价是这类触发器显得「从未触发」，所以由 lint 单独标出来给人看。
        """
        trig = _trig(["协议", "agreement", "deal"])
        items = [_item(i, f"Trade deal headline {i}") for i in range(6)]
        hit = scan([trig], items)[0]
        assert hit.count == 0
        assert hit.raw_count == 6

    def test_conjunct_list_still_needs_cooccurrence(self):
        """['rare earth','export restrictions'] 是不同方面，必须共现。"""
        trig = _trig(["rare earth", "export restrictions", "shipments"])
        items = [
            _item(0, "White House weighs export restrictions on chips"),
            _item(1, "Rare earth prices climb"),
            _item(2, "China restricts rare earth shipments under export restrictions"),
        ]
        hit = scan([trig], items)[0]
        assert hit.count == 1 and hit.matched_ids == {"i2"}

    def test_adaptation_can_be_disabled_for_ab_testing(self):
        """要能关掉自适应做对照，否则没法测出两个口径差多少。

        这是三个口径的实测权衡的来源——没有这个开关，我就只能猜。
        """
        trig = _trig(["agreement", "deal", "pact"])
        items = [_item(i, "Trade deal struck") for i in range(4)] + [
            _item(10 + i, "Trade agreement signed") for i in range(4)
        ]
        strict = scan([trig], items, min_cooccurrence=2, adapt_synonyms=False)[0]
        adapted = scan([trig], items, min_cooccurrence=2, adapt_synonyms=True)[0]
        assert strict.count < adapted.count


class TestInflationIsNotNeverFires:
    """「放大」和「从未触发」是两件事，处置完全相反。

    踩过：inflation 在 count=0 时返回 raw_count，于是「Ukraine 命中 30、
    有效 0」报成「放大 30×」。但那是「从未触发」，该问的是这条支线
    是不是根本没走到，不是去改关键词。
    """

    def test_zero_valid_hits_reports_no_inflation(self):
        # 用两组同义词，避免落入「只有 1 个词有命中」的歧义分支
        trig = _trig(["alpha", "alpha2", "beta", "beta2"])
        items = [_item(0, "alpha2 only")] * 10
        hit = scan([trig], items)[0]
        assert hit.count == 0
        assert hit.raw_count == 10
        assert hit.inflation == 1.0, "从未触发不是放大"
        assert hit.never_fires is True

    def test_real_inflation_still_reported(self):
        trig = _trig(["alpha", "beta"])
        items = [_item(i, "alpha only") for i in range(9)] + [_item(9, "alpha beta")]
        hit = scan([trig], items)[0]
        assert hit.count == 1 and hit.inflation == 10.0
        assert hit.never_fires is False


class TestReporting:
    def test_fired_respects_threshold(self):
        trig = _trig(["alpha", "beta"], threshold=2)
        items = [_item(0, "alpha beta"), _item(1, "alpha beta again")]
        hit = scan([trig], items)[0]
        assert hit.count == 2
        assert hit.fired is True

    def test_unscannable_triggers_are_listed_not_hidden(self):
        """扫不了的触发器必须显式列出来。

        如果它们只是被跳过，覆盖率就会显得比实际高——
        「没测」和「测了但没有」看起来一模一样，但含义完全相反。
        """
        hits = scan([_trig([], kind="value"), _trig(["a", "b"])], [_item(0, "a b")])
        rep = summary(hits, 1)
        assert rep["scannable"] == 1
        assert len(rep["unscannable"]) == 1

    def test_summary_counts_consumed_once_per_item(self):
        """一条材料被 10 个触发器命中，只能算消费了 1 条。"""
        trigs = [_trig(["alpha", "beta"]) for _ in range(10)]
        hits = scan(trigs, [_item(0, "alpha beta")])
        rep = summary(hits, 1)
        assert rep["consumed_items"] == 1
        assert rep["consumption_rate"] == 1.0

    def test_inflation_exposes_vague_keywords(self):
        """放大倍数要能把「关键词形同虚设」直接指出来。"""
        trig = _trig(["alpha", "beta", "gamma"])
        items = [_item(i, "alpha only") for i in range(9)] + [_item(9, "alpha beta gamma")]
        hit = scan([trig], items)[0]
        assert hit.raw_count == 10
        assert hit.count == 1
        assert hit.inflation == 10.0

    def test_empty_item_list_does_not_divide_by_zero(self):
        rep = summary(scan([_trig(["a", "b"])], []), 0)
        assert rep["consumption_rate"] == 0.0
