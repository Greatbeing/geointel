"""展示层中文化测试：页面来源显示中文，模型输入保留英文原名与标题。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import decide  # noqa: E402
import digest  # noqa: E402
import render  # noqa: E402
from render.common import _source_name  # noqa: E402


class DisplayLanguageTest(unittest.TestCase):
    def test_page_source_prefers_chinese_name(self):
        self.assertEqual(_source_name("amro-main"), "AMRO·最新动态")
        self.assertEqual(_source_name("gn-aiib-ndb"), "谷歌新闻·亚投行与新开发银行")
        self.assertEqual(digest.source_display_zh("ft"), "金融时报")

    def test_llm_material_keeps_english_source_and_title(self):
        items = [{"source": "gn-aiib-ndb", "published": "2026-12-08T00:00:00Z",
                  "title": "AIIB signs climate financing agreement", "summary": "s",
                  "link": "https://example.org/a"}]
        text = decide.material(items)
        self.assertIn("Google News · AIIB & NDB", text)
        self.assertNotIn("谷歌新闻", text)
        self.assertIn("AIIB signs climate financing agreement", text)
        # digest 自己的 LLM 输入也不翻译
        self.assertIn("Google News · AIIB & NDB", digest.material(items))

    def test_materials_page_uses_chinese_source(self):
        out = render.materials_section({"materials": [
            {"n": 1, "title": "T", "source": "gn-aiib-ndb",
             "published": "2026-12-08", "link": "https://example.org/a"}]})
        self.assertIn("谷歌新闻·亚投行与新开发银行", out)
        self.assertNotIn("gn-aiib-ndb", out)


if __name__ == "__main__":
    unittest.main()
