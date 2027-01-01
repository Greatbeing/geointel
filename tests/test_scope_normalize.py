"""页面口径一致性：旧周报的「ASEAN+3 … 14 个经济体」范围表述必须归一为 10+3。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import render  # noqa: E402
from render.macro import _normalize_scope  # noqa: E402


class ScopeNormalizeTest(unittest.TestCase):
    def test_old_scope_line_normalized(self):
        text = ("> 监测区间：2026-12-05 至 2026-12-11 · 范围：ASEAN+3：东盟十国、中国内地、"
                "中国香港、日本、韩国，共 14 个经济体；中国香港单独列示 · 生成时间：x")
        out = _normalize_scope(text)
        self.assertIn("10+3", out)
        self.assertIn("13 个成员", out)
        self.assertNotIn("ASEAN+3", out)
        self.assertNotIn("14 个经济体", out)
        # 区间与生成时间不得被吞掉
        self.assertIn("2026-12-05 至 2026-12-11", out)

    def test_canonical_text_unchanged(self):
        text = "范围：10+3：东盟十国加中国、日本、韩国（13 个成员），另单列中国香港经济体"
        self.assertEqual(_normalize_scope(text), text)

    def test_empty_safe(self):
        self.assertEqual(_normalize_scope(""), "")
        self.assertEqual(_normalize_scope(None), "")


class ScopeCanonicalSingleSourceTest(unittest.TestCase):
    """SCOPE_ZH_CANON 只有一处来源（lenses/asean3.json，render/macro.py 兜底），
    采集、周报、渲染不得各自再抄一份不同的措辞。"""

    def test_all_consumers_share_canonical(self):
        import json
        import macro_collect
        import macro_weekly_report
        root = ROOT
        with open(os.path.join(root, "lenses", "asean3.json"), encoding="utf-8") as f:
            lens = json.load(f)["constants"]["SCOPE_ZH_CANON"]
        self.assertEqual(render.SCOPE_ZH_CANON, lens)
        self.assertEqual(macro_collect.SCOPE_ZH_CANON, lens)
        # 周报走 render.SCOPE_ZH_CANON 默认值
        from datetime import date
        packet = [{"id": "D1", "kind": "data", "country": "日本", "indicator": "GDP 增速",
                   "value": 1.2, "unit": "%", "year": 2024, "code": "NY.GDP.MKTP.KD.ZG",
                   "status": "current", "url": "https://example.org/x"}]
        out = macro_weekly_report.render_report(
            packet, "## 本周核心判断\n\n事实 [D1]",
            date(2026, 12, 5), date(2026, 12, 11))
        self.assertIn("范围：" + lens, out)


if __name__ == "__main__":
    unittest.main()