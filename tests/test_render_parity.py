#!/usr/bin/env python3
"""render.py 拆分后的输出契约：固定 fixtures 建站，钉住文件清单与关键结构。

拆分只移动代码、不改输出。这里用 tests/fixtures/sitegen 在临时目录跑一次
完整建站，把「生成了哪些文件」和「每类页面的关键结构」固化成回归断言；
任何拆分副作用（少页、缺入口、导航漂移、板块消失）都会让 CI 在合并前失败。
"""
import json
import os
import re
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import site_fixture  # noqa: E402

EXPECTED_FILES = {
    "alerts.html",
    "calibration.html",
    "decisions.html",
    "decisions/2026-11-20-demo.html",
    "decisions/2026-12-01-demo.html",
    "digest/2026-11-30.html",
    "digest/2026-12-01.html",
    "en/index.html",
    "index.html",
    "kb.html",
    "macro-weekly/2026-12-06.html",
    "macro-weekly/index.html",
    "macro.html",
    "methodology.html",
    "pillars.html",
    "scoring-rubric.md",
    "search.html",
    "search.json",
    "track-record.html",
}
NAV_LABELS = ("简报", "区域宏观研究", "主线", "决策备忘录", "战绩", "检索")


def _read(site, rel):
    with open(os.path.join(site, rel), encoding="utf-8") as f:
        return f.read()


class RenderParityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.site, cls.out = site_fixture.build_fixture_site(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_file_manifest_is_stable(self):
        found = set()
        for dp, _, fs in os.walk(self.site):
            for f in fs:
                found.add(os.path.relpath(os.path.join(dp, f), self.site))
        self.assertEqual(found, EXPECTED_FILES)

    def test_every_page_has_shell_and_nav(self):
        for rel in sorted(EXPECTED_FILES):
            if not rel.endswith(".html"):
                continue
            with self.subTest(rel=rel):
                h = _read(self.site, rel)
                self.assertIn("<!doctype html>", h)
                self.assertIn("</html>", h)
                for label in NAV_LABELS:
                    self.assertIn(">%s</a>" % label, h, "%s 缺导航项 %s" % (rel, label))

    def test_digest_and_index_content(self):
        home = _read(self.site, "index.html")
        self.assertIn("判断留痕，到期对账。", home)
        self.assertIn("历史简报", home)
        digest = _read(self.site, "digest/2026-12-01.html")
        self.assertIn("2026 年 12 月 1 日", digest)
        self.assertIn("今日要点", digest)

    def test_macro_sections_and_excerpt(self):
        macro = _read(self.site, "macro.html")
        for head in ("10+3 宏观研究报告", "硬数据与年度指标", "口径"):
            self.assertIn(head, macro)
        self.assertIn("本周核心判断", macro)
        self.assertNotIn("本周事实与区域分化", macro)
        self.assertIn("印度尼西亚", macro)  # 年度指标 fixture

    def test_decisions_list_all_versions(self):
        page = _read(self.site, "decisions.html")
        links = re.findall(r'href="[^"]*/decisions/([^"]+)\.html"', page)
        self.assertEqual(sorted(links), ["2026-11-20-demo", "2026-12-01-demo"])
        self.assertIn("旧版", page)
        detail = _read(self.site, "decisions/2026-12-01-demo.html")
        self.assertIn("情景甲", detail)

    def test_search_index_shape(self):
        with open(os.path.join(self.site, "search.json"), encoding="utf-8") as f:
            entries = json.load(f)
        self.assertIsInstance(entries, list)
        self.assertTrue(entries)
        # search_index 使用紧凑键：t=标题 k=栏目 u=URL d=日期
        for e in entries:
            self.assertIn("t", e)
            self.assertIn("u", e)
            self.assertIn("k", e)

    def test_english_and_rubric_entries(self):
        en = _read(self.site, "en/index.html")
        self.assertIn('<html lang="en">', en)
        rubric = _read(self.site, "scoring-rubric.md")
        self.assertIn("Brier", rubric)
        self.assertIn("满分 100", rubric)


if __name__ == "__main__":
    unittest.main()
