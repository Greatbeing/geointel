"""周报生成：漏引用时反馈补引用重试，仍不合格则拒绝发布。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import macro_weekly_report as mwr  # noqa: E402


PACKET = [
    {"id": "E1", "kind": "news", "title": "央行加息", "source": "test",
     "date": "2026-12-09", "url": ""},
    {"id": "D1", "kind": "data", "country": "泰国", "indicator": "CPI 通胀",
     "value": 2.1, "unit": "%", "year": 2024, "code": "FP.CPI.TOTL.ZG"},
]


class WeeklyRetryTest(unittest.TestCase):
    def test_uncited_paragraph_triggers_retry_then_publishes(self):
        calls = []

        def chat(prompt, system=None, model=None, timeout=None, max_tokens=None):
            calls.append(prompt)
            if len(calls) == 1:
                return "## 本周核心判断\n\n区域通胀压力上升，需要关注。"  # 无引用
            return "## 本周核心判断\n\n区域通胀压力上升 [E1][D1]，需要关注。"

        out = mwr.generate_analysis(PACKET, chat=chat)
        self.assertEqual(len(calls), 2)
        self.assertIn("[E1]", out)
        self.assertIn("质检未通过", calls[1])
        mwr.validate_citations(out, PACKET)

    def test_still_uncited_after_three_attempts_is_rejected(self):
        def chat(prompt, system=None, model=None, timeout=None, max_tokens=None):
            return "## 本周核心判断\n\n完全没有引用的判断句。"

        with self.assertRaisesRegex(ValueError, "未引用"):
            mwr.generate_analysis(PACKET, chat=chat)

    def test_lists_and_tables_do_not_get_rejected_as_uncited_prose(self):
        text = ("## 本周核心判断\n\n区域判断 [E1]。\n\n"
                "## 数据口径与限制\n\n| 经济体 | 指标 |\n|---|---|\n| 泰国 | 2.1% |\n\n"
                "- 列表项不带引用也不该被当作独立判断段")
        self.assertEqual(mwr.validate_citations(text, PACKET), {"E1"})

    def test_empty_packet_returns_material_insufficient(self):
        out = mwr.generate_analysis([], chat=lambda *a, **k: "不该调用")
        self.assertIn("材料不足", out)


if __name__ == "__main__":
    unittest.main()