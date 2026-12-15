"""trigger_lint：触发器写法体检（移植自 PR #68）。

为什么值得单独测：这个模块的价值全在判据上——判据错一格，
要么把好触发器改坏（误报），要么放过静默失效的触发器（漏报）。
"""
import io
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import trigger_lint as tl  # noqa: E402


def trig(**kw):
    base = {"id": "t1", "type": "count", "description": "", "keywords": []}
    base.update(kw)
    return base


class NumericJudgementTest(unittest.TestCase):
    def test_detects_numeric_judgement(self):
        for desc in ("UST 10Y 升破 5.25%", "美元指数跌破 120.0", "国债收益率 ≥ 4.8%",
                     "利差扩大 25bp", "规模超过 100 亿美元"):
            self.assertTrue(tl.numeric_judgement(desc), desc)

    def test_counting_wording_is_not_numeric(self):
        # 「命中条数超过 3 条」本身就是在数条数，不能因为含「超过」判成数值型
        for desc in ("命中条数超过 3 条", "相关报道篇数 ≥ 5 条", "命中次数 3 次"):
            self.assertFalse(tl.numeric_judgement(desc), desc)

    def test_plain_text_is_not_numeric(self):
        self.assertFalse(tl.numeric_judgement("稀土出口管制升级"))


class SuggestKindTest(unittest.TestCase):
    def test_numeric_description_becomes_value(self):
        self.assertEqual(tl.suggest_kind("UST 10Y 升破 5.25%", True), "value")

    def test_count_with_keywords(self):
        self.assertEqual(tl.suggest_kind("稀土出口管制升级", True), "count")

    def test_no_keywords_becomes_value(self):
        # 没有词就无法执行 count，只能交给行情结算
        self.assertEqual(tl.suggest_kind("稀土出口管制升级", False), "value")


class LintTriggerTest(unittest.TestCase):
    def codes(self, t):
        return [f.code for f in tl.lint_trigger(t)]

    def test_numeric_as_count_is_error(self):
        t = trig(type="count", description="UST 10Y 升破 5.25%", keywords=["10Y", "yield"])
        fs = tl.lint_trigger(t)
        self.assertEqual([f.code for f in fs], ["numeric-as-count"])
        self.assertEqual(fs[0].severity, tl.SEVERITY_ERROR)

    def test_numeric_with_value_type_is_clean(self):
        t = trig(type="value", description="UST 10Y 升破 5.25%", keywords=[])
        self.assertEqual(self.codes(t), [])

    def test_count_without_keywords_is_error(self):
        t = trig(type="count", description="稀土出口管制升级", keywords=[])
        self.assertIn("count-without-keywords", self.codes(t))

    def test_single_keyword_warns(self):
        t = trig(description="稀土出口管制升级", keywords=["rare earth"])
        fs = tl.lint_trigger(t)
        self.assertEqual([f.code for f in fs], ["single-keyword-never-fires"])
        self.assertEqual(fs[0].severity, tl.SEVERITY_WARN)

    def test_too_short_ascii_keyword_is_error(self):
        t = trig(description="AIIB 新增贷款", keywords=["AIIB", "B"])
        self.assertIn("too-short-keyword", self.codes(t))

    def test_short_cjk_keyword_is_allowed(self):
        # 中文单字是正常词（税、关税），不能套 ASCII 的短词规则
        t = trig(description="关税上调", keywords=["关税", "税"])
        self.assertEqual(self.codes(t), [])

    def test_value_keywords_are_not_linted_for_length(self):
        # value 型的 keywords 只是注释，不参与匹配，对它们报执行错误是误报
        t = trig(type="value", description="美元指数跌破 120.0", keywords=["B", "5%"])
        self.assertEqual(self.codes(t), [])

    def test_missing_type_is_inferred_not_defaulted_to_count(self):
        # 缺 type 时按描述推断。若像早期版本那样默认 count，
        # 一条「UST 10Y 升破 5.25%」就会被报 numeric-as-count——
        # 但扫描器那边会按 value 处理，于是体检与执行说的是两件事。
        numeric = {"id": "t1", "description": "UST 10Y 升破 5.25%", "keywords": ["10Y"]}
        self.assertEqual(tl.suggest_kind(numeric["description"], True), "value")
        self.assertEqual(self.codes(numeric), [])      # 推断正确，不误报

        textual = {"id": "t2", "description": "稀土出口管制升级",
                   "keywords": ["rare earth", "export restriction"]}
        self.assertEqual(tl.suggest_kind(textual["description"], True), "count")
        self.assertEqual(self.codes(textual), [])

    def test_clean_trigger(self):
        t = trig(description="稀土出口管制升级",
                 keywords=["rare earth", "export restriction"])
        self.assertEqual(self.codes(t), [])


class LintTriggersTest(unittest.TestCase):
    def test_inflation_over_threshold_warns(self):
        class T:
            memo = "m1"
            id = "t1"
            description = "稀土出口管制升级"
            keywords = ["rare earth", "export restriction"]
            kind = "count"
        rep = tl.lint_triggers([T()], inflation_by_key={"m1:t1": 339})
        codes = [f.code for f in rep.findings]
        self.assertIn("keyword-inflation", codes)

    def test_low_inflation_is_silent(self):
        class T:
            memo = "m1"
            id = "t1"
            description = "稀土出口管制升级"
            keywords = ["rare earth", "export restriction"]
            kind = "count"
        rep = tl.lint_triggers([T()], inflation_by_key={"m1:t1": 3})
        self.assertEqual([f.code for f in rep.findings], [])


class ScanDirTest(unittest.TestCase):
    def test_scans_memo_jsons_and_skips_state(self):
        with tempfile.TemporaryDirectory() as d:
            bad = {"triggers": [trig(type="count", description="UST 10Y 升破 5.25%",
                                     keywords=["10Y", "yield"])]}
            good = {"triggers": [trig(description="稀土出口管制升级",
                                      keywords=["rare earth", "export restriction"])]}
            with io.open(os.path.join(d, "2026-12-01-a.json"), "w", encoding="utf-8") as f:
                json.dump(bad, f, ensure_ascii=False)
            with io.open(os.path.join(d, "2026-12-02-b.json"), "w", encoding="utf-8") as f:
                json.dump(good, f, ensure_ascii=False)
            # .state.json 是轮转状态，不是备忘，不该被扫
            with io.open(os.path.join(d, "q.json.state.json"), "w", encoding="utf-8") as f:
                json.dump({"triggers": [trig(description="坏", keywords=[])]}, f,
                          ensure_ascii=False)
            rep, total = tl.scan_dir(d)
        self.assertEqual(total, 2)
        self.assertEqual(len(rep.errors), 1)
        self.assertEqual(rep.errors[0].memo, "2026-12-01-a")

    def test_missing_dir_is_empty_not_error(self):
        with tempfile.TemporaryDirectory() as d:
            rep, total = tl.scan_dir(os.path.join(d, "nope"))
        self.assertEqual((total, len(rep.findings)), (0, 0))


class ReportShapeTest(unittest.TestCase):
    def test_to_dict_counts_and_codes(self):
        rep = tl.LintReport(findings=[
            tl.Finding("m", "t1", "numeric-as-count", tl.SEVERITY_ERROR, "x"),
            tl.Finding("m", "t2", "single-keyword-never-fires", tl.SEVERITY_WARN, "y"),
            tl.Finding("m", "t3", "numeric-as-count", tl.SEVERITY_ERROR, "z"),
        ])
        d = rep.to_dict()
        self.assertEqual(d["errors"], 2)
        self.assertEqual(d["warns"], 1)
        self.assertEqual(d["codes"], {"numeric-as-count": 2,
                                      "single-keyword-never-fires": 1})
        self.assertEqual(len(d["findings"]), 3)


if __name__ == "__main__":
    unittest.main()