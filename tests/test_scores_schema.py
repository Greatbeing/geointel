#!/usr/bin/env python3
"""scores.jsonl 结构测试：情景快照、结果分保留、回填、措辞兼容、校准页正文。

全部用 tempfile 里的临时文件，不读写仓库真实的 scores.jsonl / decisions。
"""
import json
import os
import sys
import tempfile
import unittest
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import review  # noqa: E402
import score  # noqa: E402


def make_memo(stem="2026-11-21-test-memo", scenarios=None, body=None,
              confidence="medium", horizon_days=90):
    """构造 structural_score / record_structural 需要的 memo dict。"""
    if scenarios is None:
        scenarios = [
            {"name": "加速收紧", "prob": 45},
            {"name": "管控常态化", "prob": 35},
            {"name": "碎片化升级", "prob": 20},
        ]
    if body is None:
        body = "## 1. 问题与边界\n\n最晚决策点：2027-01-10。\n"
    return {
        "stem": stem,
        "memo_date": "2026-11-21",
        "frontmatter": {
            "question": "测试问题",
            "generated_at": "2026-11-21T09:00:00+08:00",
            "horizon_days": str(horizon_days),
        },
        "data": {
            "question": "测试问题",
            "generated_at": "2026-11-21T09:00:00+08:00",
            "review_date": "2027-02-19",
            "scenarios": scenarios,
            "confidence": confidence,
            "horizon_days": horizon_days,
        },
        "body": body,
    }


def read_rows(path):
    return score._read_scores(path)


class TestRecordStructural(unittest.TestCase):
    def test_record_structural_persists_scenarios(self):
        scenarios = [
            {"name": "加速收紧", "prob": 45},
            {"name": "管控常态化", "prob": "35"},   # 数字字符串要转成数字
            {"name": "坏条目", "prob": "不是数字"},  # 概率无法转数字，跳过
            {"prob": 10},                          # 缺名字，跳过
            "不是字典",                             # 不是 dict，跳过
        ]
        memo = make_memo(scenarios=scenarios, horizon_days="90")
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "scores.jsonl")
            score.record_structural(memo, 90, [], path=path)
            rows = read_rows(path)

        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["scenarios"], [
            {"name": "加速收紧", "prob": 45},
            {"name": "管控常态化", "prob": 35},
        ])
        for sc in row["scenarios"]:
            self.assertIsInstance(sc, dict)
            self.assertIsInstance(sc["name"], str)
            self.assertIsInstance(sc["prob"], (int, float))
            self.assertNotIsInstance(sc["prob"], bool)
        self.assertEqual(row["confidence"], "medium")
        self.assertEqual(row["horizon_days"], 90)

    def test_record_structural_preserves_outcome_on_update(self):
        memo = make_memo(stem="2026-11-21-keep-outcome")
        outcome = {
            "occurred": "加速收紧",
            "brier": 0.245,
            "calibration": 87.8,
            "top_hit": True,
            "coverage_failure": False,
            "scored_at": "2027-02-19T00:00:00",
        }
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "scores.jsonl")
            score._write_scores([{
                "memo": memo["stem"],
                "slug": "keep-outcome",
                "memo_date": memo["memo_date"],
                "question": "测试问题",
                "generated_at": "2026-11-21T09:00:00+08:00",
                "review_date": "2027-02-19",
                "structural": {"score": 70, "deductions": []},
                "outcome": outcome,
                "scored_at": "2026-11-21T10:00:00",
            }], path)
            score.record_structural(memo, 95, [], path=path)
            rows = read_rows(path)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["structural"]["score"], 95)
        self.assertEqual(rows[0]["outcome"], outcome)

    def test_record_structural_preserves_outcome_history_on_update(self):
        """score.py --all 重评重建行时不能丢掉 outcome_history。"""
        memo = make_memo(stem="2026-11-21-keep-history")
        history = [{"occurred": "加速收紧", "brier": 0.245,
                    "scored_at": "2027-02-19T00:00:00"}]
        outcome = {"occurred": "维持", "brier": 0.1217,
                   "scored_at": "2027-03-01T00:00:00"}
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "scores.jsonl")
            score._write_scores([{
                "memo": memo["stem"],
                "slug": "keep-history",
                "memo_date": memo["memo_date"],
                "structural": {"score": 70, "deductions": []},
                "outcome": outcome,
                "outcome_history": history,
                "scored_at": "2026-11-21T10:00:00",
            }], path)
            score.record_structural(memo, 95, [], path=path)
            rows = read_rows(path)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["outcome"], outcome)
        self.assertEqual(rows[0]["outcome_history"], history)


class TestBackfillScenarios(unittest.TestCase):
    def test_backfill_scenarios_fills_missing_rows(self):
        scenarios = [
            {"name": "情景甲", "prob": 60},
            {"name": "情景乙", "prob": "40"},
        ]
        with tempfile.TemporaryDirectory() as d:
            decisions = os.path.join(d, "decisions")
            os.makedirs(decisions)
            with open(os.path.join(decisions, "2026-11-21-aaa.json"),
                      "w", encoding="utf-8") as f:
                json.dump({"scenarios": scenarios}, f, ensure_ascii=False)

            path = os.path.join(d, "scores.jsonl")
            score._write_scores([
                {
                    "memo": "2026-11-21-aaa",
                    "slug": "aaa",
                    "memo_date": "2026-11-21",
                    "question": "有 memo json 的行",
                    "structural": {"score": 90, "deductions": []},
                    "outcome": None,
                    "scored_at": "2026-11-21T10:00:00",
                },
                {
                    "memo": "2026-11-21-bbb",
                    "slug": "bbb",
                    "memo_date": "2026-11-21",
                    "question": "memo json 缺失的行",
                    "structural": {"score": 80, "deductions": []},
                    "outcome": None,
                    "scored_at": "2026-11-21T10:00:00",
                },
            ], path)

            self.assertEqual(
                score.backfill_scenarios(scores_path=path,
                                         decisions_dir=decisions), 1)
            rows = read_rows(path)
            by_memo = {r["memo"]: r for r in rows}
            self.assertEqual(by_memo["2026-11-21-aaa"]["scenarios"], [
                {"name": "情景甲", "prob": 60},
                {"name": "情景乙", "prob": 40},
            ])
            # memo json 缺失的行原样保留，不崩也不凭空造数据
            self.assertNotIn("scenarios", by_memo["2026-11-21-bbb"])

            # 幂等：第二次没有可回填的行
            self.assertEqual(
                score.backfill_scenarios(scores_path=path,
                                         decisions_dir=decisions), 0)


class TestBackfillMissingMemos(unittest.TestCase):
    def test_backfill_missing_scores_unscored_memos(self):
        memo = make_memo(stem="2026-11-22-test-memo")
        with tempfile.TemporaryDirectory() as d:
            decisions = os.path.join(d, "decisions")
            os.makedirs(decisions)
            # score.load_memo 的真实落盘形态：front-matter（冒号分隔）+ JSON 块
            fm = "\n".join("%s: %s" % (k, v)
                           for k, v in memo["frontmatter"].items())
            payload = {k: memo["data"][k] for k in
                       ("scenarios", "confidence", "review_date", "question")}
            text = ("---\n%s\n---\n\n```json\n%s\n```\n\n%s\n"
                    % (fm, json.dumps(payload, ensure_ascii=False), memo["body"]))
            with open(os.path.join(decisions, "2026-11-22-test-memo.md"),
                      "w", encoding="utf-8") as f:
                f.write(text)
            with open(os.path.join(decisions, "2026-11-22-test-memo.json"),
                      "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
            path = os.path.join(d, "scores.jsonl")
            score._write_scores([], path)

            self.assertEqual(
                score.backfill_missing_memos(scores_path=path,
                                             decisions_dir=decisions), 1)
            rows = read_rows(path)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["memo"], "2026-11-22-test-memo")
            self.assertIn("structural", rows[0])
            # 幂等：再跑一次不重复入账
            self.assertEqual(
                score.backfill_missing_memos(scores_path=path,
                                             decisions_dir=decisions), 0)
            self.assertEqual(len(read_rows(path)), 1)


class TestStructuralScoreWording(unittest.TestCase):
    def test_structural_score_accepts_alternate_wording(self):
        for phrase in ("最晚决策期限", "最晚决策日", "最晚决策时点"):
            with self.subTest(phrase=phrase):
                with_deadline = make_memo(
                    body="## 1. 问题与边界\n\n%s：2027-01-15。\n" % phrase)
                without_deadline = make_memo(
                    body="## 1. 问题与边界\n\n未写决策安排。\n")
                scored, deductions = score.structural_score(with_deadline)
                baseline, _ = score.structural_score(without_deadline)
                # 合法写法应拿满 10 分，而不是被当成“正文没有最晚决策点”
                self.assertEqual(scored, baseline + 10)
                self.assertFalse(any("最晚决策点" in reason
                                     for _, reason in deductions))


class TestBuildPageContent(unittest.TestCase):
    def test_build_page_content_returns_html_body(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "scores.jsonl")  # 不存在 -> 空页
            body = review.build_page_content(
                scores_path=path, today=date(2026, 12, 9))
        self.assertIsInstance(body, str)
        self.assertIn("概率分档校准", body)


if __name__ == "__main__":
    unittest.main()
