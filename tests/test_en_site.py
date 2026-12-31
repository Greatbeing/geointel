"""English edition: chrome, the four pages, graceful fallbacks, translation checks."""
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import en_i18n  # noqa: E402
import en_site  # noqa: E402
import site_shell  # noqa: E402


class EnglishChromeTest(unittest.TestCase):
    def test_english_page_has_english_nav_and_footer(self):
        doc = site_shell.page("geointel", "kicker", "<p>x</p>", "home", lang="en")
        self.assertIn('<html lang="en">', doc)
        nav = doc.split("<nav>")[1].split("</nav>")[0]
        for label in ("Home", "10+3 Macro", "Track record", "Methodology", "中文"):
            self.assertIn(label, nav)
        self.assertIn("Judgement on record, settled on schedule.", doc)
        self.assertIn("Based only on collected material", doc)
        self.assertNotIn("区域宏观研究", nav)

    def test_chinese_page_unchanged(self):
        doc = site_shell.page("测试", "副标题", "<p>正文</p>")
        self.assertIn('<html lang="zh-CN">', doc)
        self.assertIn("区域宏观研究", doc)
        self.assertIn(">EN</a>", doc)


class EnglishBuildTest(unittest.TestCase):
    def test_build_writes_four_pages(self):
        with tempfile.TemporaryDirectory() as d:
            r = en_site.build(site_dir=d)
            self.assertEqual(r["en_pages"], 4)
            for name in ("index.html", "macro.html", "track-record.html", "methodology.html"):
                p = os.path.join(d, "en", name)
                self.assertTrue(os.path.exists(p), name)
                with open(p, encoding="utf-8") as f:
                    h = f.read()
                self.assertIn('<html lang="en">', h)
                self.assertIn('<meta name="description"', h)
                self.assertIn('href="/geointel/en/', h)  # english nav links

    def test_build_does_not_raise_when_data_is_missing(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as here:
            with mock.patch.object(en_site, "HERE", here):
                r = en_site.build(site_dir=d)
            self.assertEqual(r["en_pages"], 4)

    def test_methodology_mentions_brier_and_limitations(self):
        body = en_site._methodology_body()
        self.assertIn("Brier", body)
        self.assertIn("Limitations", body)
        self.assertIn("% of GDP", body)
        self.assertNotIn("%%", body)


class TranslationTest(unittest.TestCase):
    def test_translate_batch_rejects_missing_numbers(self):
        calls = []

        def fake_chat(prompt, **kw):
            calls.append(kw.get("check"))
            ok, why = kw["check"]({"items": [{"i": 1, "en": "no digits here"}]})
            self.assertFalse(ok)
            self.assertIn("number", why)
            return {"items": [{"i": 1, "en": "US CPI rose 2.4% year on year"}]}

        got = en_i18n.translate_batch(["美国CPI同比上涨2.4%"], chat_json=fake_chat)
        self.assertEqual(got["美国CPI同比上涨2.4%"], "US CPI rose 2.4% year on year")

    def test_translate_batch_accepts_valid(self):
        def fake_chat(prompt, **kw):
            ok, why = kw["check"]({"items": [{"i": 1, "en": "VIX closes above 20.0"}]})
            self.assertTrue(ok, why)
            return {"items": [{"i": 1, "en": "VIX closes above 20.0"}]}

        got = en_i18n.translate_batch(["VIX 收于 20.0 上方"], chat_json=fake_chat)
        self.assertIn("VIX 收于 20.0 上方", got)

    def test_cache_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "en_translations.json")
            en_i18n.save_cache({"a": "A"}, p)
            self.assertEqual(en_i18n.load_cache(p), {"a": "A"})
            self.assertEqual(en_i18n.load_cache(os.path.join(d, "nope.json")), {})


if __name__ == "__main__":
    unittest.main()
