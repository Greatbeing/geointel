"""score.py 的扣分分支、接地豁免与 CLI 入口（评审 2026-12-30 P1）。

此前 tests/test_delivery_scoring.py 只有 7 个结构分用例，扣分项大多没被执行过：
情景缺名/缺概率、触发条件描述太短/无数值阈值、value 型描述没数字、
类型不明无关键词、复核日期不晚于生成日、缺期限无法核对、最晚决策点没日期；
以及 check_grounding 的量词/区间/「估计」豁免与异常兜底、brier_score 空概率、
backfill_* 的异常路径和 score.main 的各入口。
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import score  # noqa: E402

BODY = "**最晚决策点**：2027-01-15（留出 30 天执行窗口）。\n"


def _data(**over):
    d = {
        "scenarios": [
            {"name": "A", "prob": 45},
            {"name": "B", "prob": 35},
            {"name": "C", "prob": 20},
        ],
        "triggers": [
            {"id": "t1", "description": "两项以上跨党派出口管制法案通过众院委员会",
             "keywords": ["export control bill"], "threshold": 2, "type": "count",
             "action": "启动供应链去风险预案"},
            {"id": "t2", "description": "BIS 对华 AI 芯片许可证拒签率连续两月超过 50%",
             "keywords": [], "threshold": 50, "type": "value",
             "action": "冻结先进制程流片计划"},
            {"id": "t3", "description": "至少两个关键盟友正式采纳与美国等效的管制措施",
             "keywords": ["Netherlands", "Japan"], "threshold": 2, "type": "count",
             "action": "加速非美供应链合规审计"},
            {"id": "t4", "description": "中国正式发布针对美防务科技领域的稀土出口许可限制",
             "keywords": ["rare earth", "China"], "threshold": 1, "type": "count",
             "action": "触发备选采购合同与库存调拨预案"},
        ],
        "confidence": "medium",
        "review_date": "2027-02-18",
        "question": "未来 90 天半导体出口管制升级的概率与应对",
        "generated_at": "2026-11-21T04:11:02Z",
        "horizon_days": 90,
        "items_used": 40,
    }
    d.update(over)
    return d


def _memo(data=None, body=None):
    return {"data": data if data is not None else _data(),
            "frontmatter": {}, "body": BODY if body is None else body}


class StructuralBranchTest(unittest.TestCase):
    def test_good_fixture_scores_100(self):
        total, deductions = score.structural_score(_memo())
        self.assertEqual(total, 100)
        self.assertEqual(deductions, [])

    def test_scenario_missing_name_or_prob_is_deducted(self):
        d = _data(scenarios=[{"name": "A", "prob": 45}, {"name": "B", "prob": 55},
                             {"name": "", "prob": 0}])
        total, deductions = score.structural_score(_memo(d))
        self.assertEqual(total, 95)
        self.assertTrue(any("缺名字或概率" in r for _, r in deductions))

    def test_trigger_description_too_short(self):
        d = _data()
        d["triggers"][0]["description"] = "太短"
        total, deductions = score.structural_score(_memo(d))
        self.assertEqual(total, 97)
        self.assertTrue(any("描述太短" in r for _, r in deductions))

    def test_trigger_without_numeric_threshold(self):
        d = _data()
        d["triggers"][0]["threshold"] = "高"
        total, deductions = score.structural_score(_memo(d))
        self.assertEqual(total, 97)
        self.assertTrue(any("没有数值阈值" in r for _, r in deductions))

    def test_value_trigger_description_without_number(self):
        d = _data()
        d["triggers"][1]["description"] = "美联储政策声明出现明显的转鸽措辞"
        total, deductions = score.structural_score(_memo(d))
        self.assertEqual(total, 98)
        self.assertTrue(any("value 型但描述里没有数字" in r for _, r in deductions))

    def test_unknown_trigger_type_without_keywords(self):
        d = _data()
        d["triggers"][2]["type"] = "weird"
        d["triggers"][2]["keywords"] = []
        total, deductions = score.structural_score(_memo(d))
        self.assertEqual(total, 98)
        self.assertTrue(any("类型不明且没有关键词" in r for _, r in deductions))

    def test_review_date_not_after_generation(self):
        d = _data(review_date="2026-11-01")
        total, deductions = score.structural_score(_memo(d))
        self.assertTrue(any("复核日期不晚于生成日期" in r for _, r in deductions))
        self.assertLess(total, 100)

    def test_missing_horizon_cannot_check_review_gap(self):
        d = _data(horizon_days=None)
        total, deductions = score.structural_score(_memo(d))
        self.assertEqual(total, 95)
        self.assertTrue(any("无法核对复核日期与期限是否一致" in r for _, r in deductions))

    def test_deadline_without_date(self):
        body = "**最晚决策点**：等条件成熟后再决定。\n"
        total, deductions = score.structural_score(_memo(body=body))
        self.assertEqual(total, 95)
        self.assertTrue(any("没给日期" in r for _, r in deductions))


class GroundingTest(unittest.TestCase):
    def test_quantifier_range_and_estimate_are_exempt(self):
        body = ("## 2. 已知事实\n"
                "本月新增 12 条措施；\n"
                "收益率区间 10.5–11.0%；\n"
                "缺口约为 37%（估计）。\n")
        data = {"triggers": [{"threshold": 11.0}], "scenarios": []}
        res = score.check_grounding(data, body)
        self.assertEqual(res["unsupported_numbers"], [])
        self.assertEqual(res["checked"], 1)  # 只有 11.0 真的进了核对，且被阈值放行

    def test_unsupported_number_is_flagged(self):
        body = "## 2. 已知事实\n失业率升到 42.5%。\n"
        res = score.check_grounding({}, body)
        self.assertEqual(res["unsupported_numbers"], [42.5])
        self.assertEqual(res["checked"], 1)

    def test_fact_sections_ignores_non_string(self):
        self.assertEqual(score._fact_sections(None), "")

    def test_grounding_exception_returns_empty(self):
        with mock.patch.object(score, "_fact_sections", side_effect=RuntimeError("boom")):
            res = score.check_grounding({}, "## 2. 已知事实\n")
        self.assertEqual(res, {"unsupported_numbers": [], "checked": 0})

    def test_brier_score_empty_probs(self):
        self.assertEqual(score.brier_score([], 0), (None, None))


class BackfillTest(unittest.TestCase):
    def test_backfill_missing_memos_returns_zero_when_dir_missing(self):
        with tempfile.TemporaryDirectory() as d:
            n = score.backfill_missing_memos(scores_path=os.path.join(d, "scores.jsonl"),
                                             decisions_dir=os.path.join(d, "nope"))
        self.assertEqual(n, 0)

    def test_backfill_missing_memos_skips_broken_memo(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "2026-11-21-broken.md"), "w", encoding="utf-8") as f:
                f.write("---\nquestion: q\n---\n\n```json\n{not valid json\n```\n\n# t\n")
            with mock.patch.object(score, "record_structural") as rec:
                n = score.backfill_missing_memos(scores_path=os.path.join(d, "scores.jsonl"),
                                                 decisions_dir=d)
        self.assertEqual(n, 0)
        rec.assert_not_called()

    def test_backfill_scenarios_skips_json_without_valid_scenarios(self):
        with tempfile.TemporaryDirectory() as d:
            scores = os.path.join(d, "scores.jsonl")
            with open(scores, "w", encoding="utf-8") as f:
                f.write(json.dumps({"memo": "2026-11-21-x", "scenarios": []}) + "\n")
            with open(os.path.join(d, "2026-11-21-x.json"), "w", encoding="utf-8") as f:
                json.dump({"scenarios": [{"name": "", "prob": 0}]}, f)
            updated = score.backfill_scenarios(scores_path=scores, decisions_dir=d)
        self.assertEqual(updated, 0)


class ScoreCliTest(unittest.TestCase):
    def test_print_structural_with_and_without_deductions(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            score._print_structural({"stem": "m"}, 100, [])
            score._print_structural({"stem": "m"}, 90, [(5, "原因甲"), (5, "原因乙")])
        out = buf.getvalue()
        self.assertIn("结构分：100/100", out)
        self.assertIn("扣分：无", out)
        self.assertIn("-5 分：原因甲", out)

    def test_main_requires_target(self):
        with self.assertRaises(SystemExit):
            score.main([])

    def test_main_outcome_requires_occurred(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "2026-11-21-x.md")
            with open(path, "w", encoding="utf-8") as f:
                f.write("---\nquestion: q\n---\n\n```json\n%s\n```\n\n# t\n"
                        % json.dumps(_data(), ensure_ascii=False))
            with self.assertRaises(SystemExit):
                score.main(["--outcome", path])

    def test_main_outcome_unknown_scenario_returns_1(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "2026-11-21-x.md")
            with open(path, "w", encoding="utf-8") as f:
                f.write("---\nquestion: q\n---\n\n```json\n%s\n```\n\n# t\n"
                        % json.dumps(_data(), ensure_ascii=False))
            buf = io.StringIO()
            with mock.patch.object(score, "record_outcome",
                                   side_effect=ValueError("情景名不存在")), \
                    contextlib.redirect_stdout(buf):
                rc = score.main(["--outcome", path, "--occurred", "不存在的名字"])
        self.assertEqual(rc, 1)
        self.assertIn("错误", buf.getvalue())

    def test_record_outcome_rejects_overwrite_until_forced(self):
        m = _memo()
        m["stem"] = "2026-11-21-x"
        m["memo_date"] = "2026-11-21"
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "scores.jsonl")
            score.record_outcome(m, "A", path=path)
            with self.assertRaises(ValueError) as cm:
                score.record_outcome(m, "B", path=path)
            self.assertIn("--force", str(cm.exception))
            rows = score._read_scores(path)
            self.assertEqual(rows[0]["outcome"]["occurred"], "A")
            out = score.record_outcome(m, "B", path=path, force=True)
            self.assertEqual(out["occurred"], "B")
            rows = score._read_scores(path)
            self.assertEqual(rows[0]["outcome_history"][0]["occurred"], "A")

    def test_main_outcome_prints_brier_scale_not_0_to_2(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "2026-11-21-x.md")
            with open(path, "w", encoding="utf-8") as f:
                f.write("---\nquestion: q\n---\n\n```json\n%s\n```\n\n# t\n"
                        % json.dumps(_data(), ensure_ascii=False))
            scores = os.path.join(d, "scores.jsonl")
            buf = io.StringIO()
            with mock.patch.object(score, "SCORES_PATH", scores), \
                    contextlib.redirect_stdout(buf):
                rc = score.main(["--outcome", path, "--occurred", "A"])
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertNotIn("范围 0-2", out)
        self.assertIn("2/n", out)


if __name__ == "__main__":
    unittest.main()
