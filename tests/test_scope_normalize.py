"""页面口径一致性：旧周报的「ASEAN+3 … 14 个经济体」范围表述必须归一为 10+3。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import render  # noqa: E402


class ScopeNormalizeTest(unittest.TestCase):
    def test_old_scope_line_normalized(self):
        text = ("> 监测区间：2026-12-05 至 2026-12-11 · 范围：ASEAN+3：东盟十国、中国内地、"
                "中国香港、日本、韩国，共 14 个经济体；中国香港单独列示 · 生成时间：x")
        out = render._normalize_scope(text)
        self.assertIn("10+3", out)
        self.assertIn("13 个成员", out)
        self.assertNotIn("ASEAN+3", out)
        self.assertNotIn("14 个经济体", out)
        # 区间与生成时间不得被吞掉
        self.assertIn("2026-12-05 至 2026-12-11", out)

    def test_canonical_text_unchanged(self):
        text = "范围：10+3：东盟十国加中国、日本、韩国（13 个成员），另单列中国香港经济体"
        self.assertEqual(render._normalize_scope(text), text)

    def test_empty_safe(self):
        self.assertEqual(render._normalize_scope(""), "")
        self.assertEqual(render._normalize_scope(None), "")


if __name__ == "__main__":
    unittest.main()