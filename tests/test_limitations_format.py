"""报告「数据口径与限制」排版：整段必须拆成条目，引用编号不得丢失。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import macro_weekly_report as mwr  # noqa: E402


LONG = """# 报告

## 本周核心判断
判断一 [E1]。

## 数据口径与限制
本报告引用年度数据，最新多为 2025 年；缅甸 CPI 为 2019 年，属 stale 状态 [D42][D43]；中国香港储备覆盖为 2023 年 [D14]；多国债务快照为 no-data [D5][D10]。年度频率无法反映周内波动，跨年不可直接比较。本报告不代表 AMRO 官方观点。

## 证据索引
- [E1] 来源
"""


class LimitationsFormatTest(unittest.TestCase):
    def test_long_paragraph_becomes_bullets(self):
        out = mwr.format_limitations(LONG)
        sec = out.split("## 数据口径与限制", 1)[1].split("## 证据索引")[0]
        bullets = [ln for ln in sec.splitlines() if ln.startswith("- ")]
        self.assertGreaterEqual(len(bullets), 3)
        # 每条不应过长（合并阈值 70 字，留一点余量）
        for b in bullets:
            self.assertLessEqual(len(b), 110, b)

    def test_citations_preserved(self):
        out = mwr.format_limitations(LONG)
        for cid in ("[D42]", "[D43]", "[D14]", "[D5]", "[D10]"):
            self.assertIn(cid, out)

    def test_other_sections_untouched(self):
        out = mwr.format_limitations(LONG)
        self.assertIn("## 本周核心判断\n判断一 [E1]。", out)
        self.assertIn("## 证据索引", out)

    def test_already_bulleted_left_alone(self):
        md = LONG.replace(
            "本报告引用年度数据，最新多为 2025 年；缅甸 CPI 为 2019 年，属 stale 状态 [D42][D43]；"
            "中国香港储备覆盖为 2023 年 [D14]；多国债务快照为 no-data [D5][D10]。"
            "年度频率无法反映周内波动，跨年不可直接比较。本报告不代表 AMRO 官方观点。",
            "- 年度数据 [D42]\n- 香港储备 2023 [D14]")
        self.assertEqual(mwr.format_limitations(md), md)

    def test_no_section_returns_input(self):
        self.assertEqual(mwr.format_limitations("# 只有标题\n正文"), "# 只有标题\n正文")


if __name__ == "__main__":
    unittest.main()