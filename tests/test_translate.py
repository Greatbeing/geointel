#!/usr/bin/env python3
"""translate.py 测试：批量翻译、缓存复用、LLM 失败降级；_item_rows 显示层译文。

全部离线（chat 打桩），不联网、不建库。
"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import render  # noqa: E402
import translate  # noqa: E402


TITLES = [
    "The Philippines: Navigating Today's Shocks, Building Tomorrow's Resilience",
    "Japan: Balancing Monetary Normalization, Fiscal Discipline, and Growth",
]
ZH = ["菲律宾：应对今日冲击，构筑明日韧性", "日本：平衡货币政策正常化、财政纪律与增长"]


class ChatStub:
    def __init__(self, reply=None, raise_exc=None):
        self.reply = reply if reply is not None else json.dumps(ZH, ensure_ascii=False)
        self.raise_exc = raise_exc
        self.calls = []

    def __call__(self, prompt, system=None, model=None, timeout=None, max_tokens=None):
        self.calls.append(prompt)
        if self.raise_exc:
            raise self.raise_exc
        return self.reply


class TranslateTitlesTest(unittest.TestCase):
    def test_translates_and_caches(self):
        with tempfile.TemporaryDirectory() as d:
            cache = os.path.join(d, "translations.json")
            stub = ChatStub()
            got = translate.translate_titles(TITLES, cache_path=cache, chat=stub)
            self.assertEqual(got, dict(zip(TITLES, ZH)))
            self.assertEqual(len(stub.calls), 1)  # 一次调用翻完整批
            # 缓存落盘且可重读
            self.assertEqual(translate.load_cache(cache), dict(zip(TITLES, ZH)))
            # 第二次：全命中缓存，不再调 LLM
            stub2 = ChatStub()
            got2 = translate.translate_titles(TITLES, cache_path=cache, chat=stub2)
            self.assertEqual(got2, dict(zip(TITLES, ZH)))
            self.assertEqual(stub2.calls, [])

    def test_llm_failure_degrades_to_english(self):
        with tempfile.TemporaryDirectory() as d:
            cache = os.path.join(d, "translations.json")
            stub = ChatStub(raise_exc=RuntimeError("gateway down"))
            got = translate.translate_titles(TITLES, cache_path=cache, chat=stub)
            self.assertEqual(got, {})
            self.assertFalse(os.path.exists(cache))  # 失败不写缓存

    def test_count_mismatch_not_cached(self):
        with tempfile.TemporaryDirectory() as d:
            cache = os.path.join(d, "translations.json")
            stub = ChatStub(reply=json.dumps(["只有一条"]))
            got = translate.translate_titles(TITLES, cache_path=cache, chat=stub)
            self.assertEqual(got, {})
            self.assertFalse(os.path.exists(cache))

    def test_chinese_titles_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            cache = os.path.join(d, "translations.json")
            stub = ChatStub()
            got = translate.translate_titles(["东盟发布宏观经济展望"], cache_path=cache, chat=stub)
            self.assertEqual(got, {})
            self.assertEqual(stub.calls, [])  # 中文标题不进翻译批次

    def test_model_junk_around_json_still_parsed(self):
        with tempfile.TemporaryDirectory() as d:
            cache = os.path.join(d, "translations.json")
            stub = ChatStub(reply="好的，译文如下：\n%s\n以上。" % json.dumps(ZH, ensure_ascii=False))
            got = translate.translate_titles(TITLES, cache_path=cache, chat=stub)
            self.assertEqual(got, dict(zip(TITLES, ZH)))


class ItemRowsTranslationTest(unittest.TestCase):
    def _it(self, title):
        return {"title": title, "link": "https://example.org/a", "source": "amro-main",
                "published": "2026-12-09T00:00:00Z"}

    def test_translated_title_shown_with_original_in_hover(self):
        tr = {TITLES[0]: ZH[0]}
        out = render._item_rows([self._it(TITLES[0])], tr)
        self.assertIn(ZH[0], out)                       # 正文显示中文
        self.assertIn('title="%s"' % TITLES[0].replace("'", "&#x27;"), out)  # 原题进悬停
        self.assertNotIn("lang=\"en\"", out)            # 译文不再按英文排版

    def test_untranslated_keeps_english_and_lang_attr(self):
        out = render._item_rows([self._it(TITLES[1])], {})
        self.assertIn(TITLES[1], out)
        self.assertIn('lang="en"', out)


if __name__ == "__main__":
    unittest.main()
