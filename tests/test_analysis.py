"""分析层测试：备忘生成 / 情景归一 / 触发匹配 / LLM 复核 / 记分卡。"""

from __future__ import annotations

import json

from geointel.analysis.bench import (
    _count_api_routes,
    _largest_file,
    _type_coverage,
    render_text,
    scorecard,
    v1_snapshot,
    v2_snapshot,
)
from geointel.analysis.decide import (
    DECIDE_SYSTEM_FALLBACK,
    Alert,
    generate_memo,
    load_decide_system,
    match_trigger,
    normalize_scenarios,
    scan_triggers,
    verify_with_llm,
)
from geointel.core.config import Settings
from geointel.core.models import Item
from geointel.llm.client import LLMClient
from geointel.llm.providers import FakeProvider

GOOD_MEMO = json.dumps(
    {
        "question": "Fed 未来 90 天是否降息？",
        "confidence": "medium",
        "scenarios": [{"name": "降息 25bp", "prob": 55}, {"name": "按兵不动", "prob": 45}],
        "triggers": [{"id": "t1", "description": "CPI 低于 3%"}],
        "forecasts": [
            {
                "question": "10Y >= 4%",
                "prob": 60,
                "resolution": {"series": "DGS10", "op": ">=", "value": 4.0, "date": "2027-03-01"},
            }
        ],
        "invalidation": "若 CPI 反弹至 4% 以上，本判断失效。",
        "body": "## 机制\n\n通胀回落 → 实际利率上升 → 联储有空间降息。[1] 42% 的数据支持。",
    },
    ensure_ascii=False,
)


class TestNormalizeScenarios:
    def test_already_sum_100(self):
        memo = {"scenarios": [{"prob": 60}, {"prob": 40}]}
        assert normalize_scenarios(memo) == []

    def test_renormalized(self):
        memo = {"scenarios": [{"prob": 60}, {"prob": 60}]}
        issues = normalize_scenarios(memo)
        assert issues and abs(sum(s["prob"] for s in memo["scenarios"]) - 100) < 0.01

    def test_zero_total_redistributed(self):
        memo = {"scenarios": [{"prob": 0}, {"prob": 0}]}
        normalize_scenarios(memo)
        assert all(s["prob"] == 50.0 for s in memo["scenarios"])

    def test_no_scenarios(self):
        assert normalize_scenarios({}) == ["no_scenarios"]

    def test_within_tolerance_left_alone(self):
        memo = {"scenarios": [{"prob": 33.33}, {"prob": 33.33}, {"prob": 33.33}]}
        assert normalize_scenarios(memo) == []
        assert abs(sum(s["prob"] for s in memo["scenarios"]) - 100) < 0.5

    def test_rounding_error_corrected(self):
        memo = {"scenarios": [{"prob": 40}, {"prob": 30}, {"prob": 20}]}
        assert normalize_scenarios(memo) != []
        assert abs(sum(s["prob"] for s in memo["scenarios"]) - 100) < 0.01

    def test_non_dict_scenarios_dropped(self):
        memo = {"scenarios": [{"prob": 60}, "garbage", {"prob": 40}]}
        normalize_scenarios(memo)
        assert len(memo["scenarios"]) == 2


class TestGenerateMemo:
    def test_no_items_refuses(self):
        result = generate_memo("q", [], LLMClient([FakeProvider("{}")]))
        assert not result.ok and "材料不足" in result.error

    def test_success(self, sample_items):
        result = generate_memo("Fed 是否降息", sample_items, LLMClient([FakeProvider(GOOD_MEMO)]))
        assert result.ok and result.memo
        assert result.memo["items_used"] == len(sample_items)

    def test_probabilities_normalized_on_bad_output(self, sample_items):
        bad = json.loads(GOOD_MEMO)
        bad["scenarios"] = [{"name": "a", "prob": 30}, {"name": "b", "prob": 30}]
        result = generate_memo(
            "q", sample_items, LLMClient([FakeProvider(json.dumps(bad, ensure_ascii=False))])
        )
        assert result.ok
        assert abs(sum(s["prob"] for s in result.memo["scenarios"]) - 100) < 0.01
        assert any("renormalized" in i for i in result.issues or [])

    def test_llm_failure_returns_error(self, sample_items):
        result = generate_memo(
            "q", sample_items, LLMClient([FakeProvider("nope", fail_times=99)], max_retries=1)
        )
        assert not result.ok and result.error

    def test_unsupported_output_fails_gracefully(self, sample_items):
        result = generate_memo("q", sample_items, LLMClient([FakeProvider('{"question":"q"}')]))
        assert not result.ok

    def test_weak_material_flagged(self):
        items = [Item(id="1", source="blog", title="据悉央行或将降息", summary="rumor")]
        result = generate_memo("q", items, LLMClient([FakeProvider(GOOD_MEMO)]))
        assert any("weak_material" in i for i in result.issues or [])


class TestPromptLoading:
    def test_loads_from_file(self, tmp_path):
        f = tmp_path / "p.md"
        f.write_text("你是分析师。\n\n版本：v9", encoding="utf-8")
        assert load_decide_system(f) == "你是分析师。"

    def test_missing_file_falls_back(self):
        assert load_decide_system("/nonexistent/p.md") == DECIDE_SYSTEM_FALLBACK

    def test_empty_file_falls_back(self, tmp_path):
        f = tmp_path / "p.md"
        f.write_text("版本：v1", encoding="utf-8")
        assert load_decide_system(f) == DECIDE_SYSTEM_FALLBACK

    def test_repo_prompt_has_rules(self):
        assert "失效条件" in load_decide_system()


class TestMatchTrigger:
    ITEMS = [
        Item(id="1", source="Federal Reserve", title="Fed cuts rates by 25bp"),
        Item(id="2", source="blog", title="据悉 Fed 可能降息"),
        Item(id="3", source="ecb", title="ECB holds rates steady"),
    ]

    def test_keywords_all_required(self):
        trig = {"keywords": ["fed", "cut"]}
        assert [i.id for i in match_trigger(trig, self.ITEMS)] == ["1"]

    def test_weak_word_excluded_for_non_official(self):
        trig = {"keywords": ["降息"]}
        assert match_trigger(trig, self.ITEMS) == []

    def test_weak_word_allowed_for_official(self):
        items = [Item(id="9", source="Federal Reserve", title="据悉将降息")]
        assert len(match_trigger({"keywords": ["降息"]}, items)) == 1

    def test_keyword_groups_or_between(self):
        trig = {"keyword_groups": [["fed", "cut"], ["ecb", "hold"]]}
        assert len(match_trigger(trig, self.ITEMS)) == 2

    def test_exclude_keywords(self):
        trig = {"keywords": ["rates"], "exclude_keywords": ["steady"]}
        hits = match_trigger(trig, self.ITEMS)
        assert all("steady" not in i.title for i in hits)

    def test_threshold(self):
        trig = {"keywords": ["rates"], "threshold": 3}
        assert match_trigger(trig, self.ITEMS) == []

    def test_empty_trigger_no_hits(self):
        assert match_trigger({}, self.ITEMS) == []


class TestScanTriggers:
    MEMOS = [{"slug": "m1", "triggers": [{"id": "t1", "keywords": ["fed"], "action": "check Fed"}]}]

    def test_scan_produces_alerts(self):
        items = [Item(id="1", source="fed", title="Fed decision today")]
        alerts = scan_triggers(self.MEMOS, items)
        assert len(alerts) == 1 and alerts[0].trigger_id == "t1"

    def test_scan_no_hits(self):
        assert scan_triggers(self.MEMOS, [Item(id="1", source="x", title="weather")]) == []

    def test_bad_trigger_entries_skipped(self):
        assert scan_triggers([{"slug": "m", "triggers": ["garbage", None]}], []) == []

    def test_llm_verify_rejects_irrelevant(self):
        items = [Item(id="1", source="fed", title="Fed decision today")]
        client = LLMClient([FakeProvider('{"relevant": false, "reason": "误报"}')])
        assert scan_triggers(self.MEMOS, items, client, llm_verify=True) == []

    def test_llm_verify_keeps_relevant(self):
        items = [Item(id="1", source="fed", title="Fed decision today")]
        client = LLMClient([FakeProvider('{"relevant": true, "reason": "确实相关"}')])
        alerts = scan_triggers(self.MEMOS, items, client, llm_verify=True)
        assert len(alerts) == 1 and alerts[0].verified is True

    def test_llm_verify_failure_keeps_alert(self):
        items = [Item(id="1", source="fed", title="Fed decision")]
        client = LLMClient([FakeProvider("junk", fail_times=99)], max_retries=1)
        alert = verify_with_llm(Alert("t", "m", items), client)
        assert alert.verified is None


class TestBench:
    def test_v2_snapshot_shape(self):
        snap = v2_snapshot()
        assert snap["files"] > 0 and snap["largest_lines"] > 0
        assert 0 <= snap["type_coverage"] <= 1

    def test_largest_file_ignores_venv(self, tmp_path):
        pkg = tmp_path / "pkg"
        pkg.mkdir()
        (pkg / "big.py").write_text("\n".join("x = 1" for _ in range(10)))
        venv = tmp_path / ".venv" / "lib"
        venv.mkdir(parents=True)
        (venv / "huge.py").write_text("\n".join("y = 1" for _ in range(999)))
        name, lines = _largest_file(tmp_path)
        assert name.endswith("big.py") and lines == 10

    def test_type_coverage(self, tmp_path):
        (tmp_path / "m.py").write_text(
            "def a(x: int) -> int:\n    return x\ndef b(x):\n    return x\n"
        )
        assert _type_coverage(tmp_path) == 0.5

    def test_api_routes(self, tmp_path):
        (tmp_path / "app.py").write_text(
            '@app.get("/x")\ndef x(): ...\n@router.post("/y")\ndef y(): ...\n'
        )
        assert _count_api_routes(tmp_path) == 2

    def test_v1_snapshot_missing(self):
        assert v1_snapshot("/nonexistent/repo") == {}

    def test_scorecard_with_v1(self, settings: Settings, tmp_path):
        (tmp_path / "render.py").write_text("\n".join("x=1" for _ in range(500)))
        card = scorecard(settings, str(tmp_path))
        assert card["ratios"]["modularity"] > 1
        assert "type_coverage" in card["ratios"]

    def test_scorecard_without_v1(self, settings: Settings):
        card = scorecard(settings)
        assert card["ratios"] == {} and "v2" in card

    def test_render_text(self, settings: Settings, tmp_path):
        (tmp_path / "render.py").write_text("x=1\n" * 100)
        text = render_text(scorecard(settings, str(tmp_path)))
        assert "记分卡" in text and "倍数" in text
