"""触发器写法体检的契约测试。

关键一条：新 schema 必须**向后兼容**存量数据。
如果加了约束就把已有的 202 个触发器判成非法，那是约束写错了，
因为约束的目的是拦住**未来**的坏写法，不是否定已有数据。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from geointel.analysis.trigger_lint import (
    SEVERITY_ERROR,
    SEVERITY_WARN,
    lint_trigger,
    lint_triggers,
    suggest_kind,
)
from geointel.analysis.trigger_scan import Trigger
from geointel.llm.schema import TRIGGER_ITEM_SCHEMA, SchemaError, validate

DECISIONS = Path(__file__).resolve().parents[1] / "out" / "decisions"


def codes(t: object) -> set[str]:
    return {f.code for f in lint_trigger(t)}


class TestNumericDetection:
    def test_numeric_judgement_marked_as_count_is_error(self):
        """「核心 CPI 环比 ≥ 0.3%」写成 count 型，扫描器会拿关键词去数文章，
        数出来的东西和收益率、通胀率毫无关系。"""
        t = {
            "id": "t1",
            "description": "核心 CPI/PCE 连续两月环比 ≥ 0.3%",
            "type": "count",
            "threshold": 2,
            "keywords": ["core CPI", "0.3%"],
        }
        assert "numeric-as-count" in codes(t)

    def test_counting_wording_is_not_numeric(self):
        """描述里明说在数命中次数，就不该被判成数值判据。

        这一条是被实测逼出来的：初版正则看到"超过"就判数值型，
        把「关键词命中次数超过阈值」误报了一大片。
        """
        t = {
            "id": "t1",
            "description": "如果 90 天内台积电相关事件关键词命中次数超过阈值，触发升级",
            "type": "count",
            "threshold": 3,
            "keywords": ["hack", "cyberattack"],
        }
        assert "numeric-as-count" not in codes(t)

    def test_value_type_numeric_passes(self):
        t = {
            "id": "t1",
            "description": "UST 10Y 收益率升破 5.25%",
            "type": "value",
            "threshold": 5.25,
            "keywords": [],
        }
        assert lint_trigger(t) == []


class TestKeywordQuality:
    def test_single_char_keyword_is_error(self):
        """'B' 命中 31 条 'plan B' / 'grade B'——这类词不是判据。"""
        t = {
            "id": "t1",
            "description": "x",
            "type": "count",
            "threshold": 1,
            "keywords": ["AIIB", "B"],
        }
        assert "too-short-keyword" in codes(t)

    def test_cjk_single_char_is_not_flagged(self):
        """中文单字是正常的词，不该套用英文字母的规则。"""
        t = {
            "id": "t1",
            "description": "x",
            "type": "count",
            "threshold": 1,
            "keywords": ["税", "关税"],
        }
        assert "too-short-keyword" not in codes(t)

    def test_single_keyword_warns_about_never_firing(self):
        """双词共现口径下，只有一个关键词的触发器永远不会命中——
        这是静默失效，比报错更危险。"""
        t = {"id": "t1", "description": "x", "type": "count", "threshold": 1, "keywords": ["solo"]}
        f = lint_trigger(t)
        assert any(
            x.code == "single-keyword-never-fires" and x.severity == SEVERITY_WARN for x in f
        )

    def test_count_without_keywords_is_error(self):
        t = {"id": "t1", "description": "x", "type": "count", "threshold": 2, "keywords": []}
        assert "count-without-keywords" in codes(t)


class TestValueTypeKeywordRules:
    def test_short_keyword_in_value_type_is_not_an_error(self):
        """value 型的 keywords 不参与匹配，只是给人读的注释。

        订正脚本把 28 个数值判据改成 value 后，'5%' 'B' '60' 这类词
        被报成「太短，几乎必然误命中」——但对 value 型它们根本不参与执行。
        对注释提执行层面的错误是误报，会淹掉真问题。
        """
        t = {
            "id": "t1",
            "description": "升破 5.25%",
            "type": "value",
            "threshold": 5.25,
            "keywords": ["5%", "B", "60"],
        }
        assert codes(t) == set()

    def test_same_keywords_are_errors_in_count_type(self):
        """同一批词在 count 型下就是真错误——因为那里它们真的参与匹配。"""
        t = {
            "id": "t1",
            "description": "AIIB announces loan",
            "type": "count",
            "threshold": 1,
            "keywords": ["AIIB", "B"],
        }
        assert "too-short-keyword" in codes(t)


class TestNumericJudgementIsSingleSource:
    def test_public_predicate_matches_linter(self):
        """订正脚本、生成端、体检用的是同一个判据。

        三处各写一份，迟早出现「体检说该改、脚本没改」的分裂。
        """
        from geointel.analysis.trigger_lint import numeric_judgement

        assert numeric_judgement("UST 10Y 收益率升破 5.25%") is True
        assert numeric_judgement("关键词命中次数超过阈值") is False
        assert numeric_judgement("AIIB announces new loan") is False

    def test_missing_type_uses_same_inference_as_scanner(self):
        """缺 type 时，体检和扫描器必须推断出同一个结果。

        早先体检默认 count、扫描器用 suggest_kind，两边不一致——
        问题就永远报不出来。
        """
        t = {"id": "t", "description": "UST 10Y 升破 5.25%", "threshold": 1, "keywords": ["a", "b"]}
        assert "numeric-as-count" not in codes(t)  # 推断成 value，不算错


class TestInflationEvidence:
    def test_high_inflation_is_flagged_from_measurement(self):
        """放大倍数不靠人工判断哪个词太泛，靠实测。
        一个触发器原始命中是有效命中的 20 倍以上，说明关键词没在筛任何东西。"""
        trig = Trigger(memo="m", id="t1", description="x", keywords=["a", "b"])
        rep = lint_triggers([trig], {"m:t1": 339.0})
        assert any(f.code == "keyword-inflation" for f in rep.findings)

    def test_low_inflation_not_flagged(self):
        trig = Trigger(memo="m", id="t1", description="x", keywords=["a", "b"])
        rep = lint_triggers([trig], {"m:t1": 1.5})
        assert not any(f.code == "keyword-inflation" for f in rep.findings)

    def test_severity_split(self):
        rep = lint_triggers(
            [
                {
                    "id": "t1",
                    "description": "≥ 5%",
                    "type": "count",
                    "threshold": 1,
                    "keywords": ["x"],
                }
            ]
        )
        assert rep.errors and all(f.severity == SEVERITY_ERROR for f in rep.errors)


class TestSuggestKind:
    def test_matches_lint_judgement(self):
        """建议器和检查器必须是同一个判据，否则生成端说 value、
        检查器说应该 value——两边永远合不上。"""
        cases = [
            ("UST 10Y 收益率升破 5.25%", False),
            ("关键词命中次数超过阈值", True),
            ("AIIB announces loan", True),
        ]
        for desc, has_kw in cases:
            kind = suggest_kind(desc, has_kw)
            f = lint_trigger(
                {
                    "id": "t",
                    "description": desc,
                    "type": kind,
                    "threshold": 1,
                    "keywords": ["a", "b"],
                }
            )
            assert not any(x.code == "numeric-as-count" for x in f), desc


class TestSchemaBackwardCompatibility:
    def test_trigger_item_schema_requires_core_fields(self):
        with __import__("pytest").raises(SchemaError):
            validate({"id": "t1"}, TRIGGER_ITEM_SCHEMA)

    def test_bad_type_rejected(self):
        with __import__("pytest").raises(SchemaError):
            validate(
                {"id": "t", "description": "x", "type": "countdown", "threshold": 1},
                TRIGGER_ITEM_SCHEMA,
            )

    def test_all_existing_triggers_still_valid(self):
        """存量数据必须照过。加约束的目的是拦未来的坏写法，
        不是把已有数据判成非法。"""
        if not DECISIONS.is_dir():
            return  # 产物不在仓库里时跳过（out/ 已被 gitignore）
        checked = 0
        for md in sorted(DECISIONS.glob("*.md")):
            m = re.search(r"```json\s*\n(.*?)```", md.read_text(encoding="utf-8"), re.S)
            if not m:
                continue
            try:
                payload = json.loads(m.group(1))
            except ValueError:
                continue
            for t in payload.get("triggers") or []:
                validate(t, TRIGGER_ITEM_SCHEMA)
                checked += 1
        assert checked > 0, "没有读到任何触发器，测试失去意义"
