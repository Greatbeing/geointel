"""render 拆包后的结构守卫。

拆包的价值全在“依赖方向单向”和“行为不变”这两点上，
所以这两点都必须被测试钉住，否则下次改动会悄悄破坏它们。
"""
import io
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import md  # noqa: E402
import render  # noqa: E402
import site_paths  # noqa: E402
import site_shell  # noqa: E402
import site_style  # noqa: E402

NEW_MODULES = ("site_paths.py", "site_style.py", "md.py", "site_shell.py")


class DependencyDirectionTest(unittest.TestCase):
    def test_new_modules_do_not_import_render(self):
        # 底座不许反向依赖编排层：否则又会回到“一个文件互相牵扯”的状态，
        # 而且平铺结构下 import render 会把 store/llm 的导入副作用一起拉进来。
        for name in NEW_MODULES:
            with io.open(os.path.join(ROOT, name), encoding="utf-8") as f:
                src = f.read()
            self.assertNotRegex(src, r"(?m)^\s*(?:import render|from render import)",
                                "%s 不应依赖 render" % name)

    def test_render_reexports_the_same_objects(self):
        # 老调用点（测试、kb.py、search_index.py）继续用 render.page 等，不能变。
        self.assertIs(render.page, site_shell.page)
        self.assertIs(render.md2html, md.md2html)
        self.assertIs(render.href, site_paths.href)
        self.assertIs(render.NAV_ITEMS, site_shell.NAV_ITEMS)


class StyleAppendOrderTest(unittest.TestCase):
    def test_page_reads_css_at_call_time(self):
        # CSS 在导入时会被可选模块 ledger_view 追加。若 site_shell 写成
        # `from site_style import CSS`，拿到的是追加前的值——样式会静默缺一段。
        marker = "/*__probe__*/"
        before = site_style.CSS
        try:
            site_style.CSS = before + marker
            self.assertIn(marker, site_shell.page("标题", "副标题", "<p>正文</p>"))
        finally:
            site_style.CSS = before

    def test_ledger_view_append_still_happens(self):
        # 这条守卫的是“搬走之后追加逻辑没丢”：有 ledger_view 时 CSS 必须比基础样式长。
        with io.open(os.path.join(ROOT, "site_style.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn("ledger_view", src)
        self.assertIn("CSS += _lv.CSS", src)


class MdModuleTest(unittest.TestCase):
    def test_heading_and_inline(self):
        # 标题带锚点 id（长报告需要章节跳转）
        self.assertEqual(md.md2html("## 小标题"), '<h2 id="小标题">小标题</h2>')
        self.assertIn("<strong>x</strong>", md.md2html("**x**"))

    def test_demote_moves_h2_to_h3(self):
        self.assertEqual(md.md2html("## 小标题", demote=True), '<h3 id="小标题">小标题</h3>')

    def test_source_footer_is_marked(self):
        out = md.md2html("正文（路透社，2026-12-14）")
        self.assertIn('class="src"', out)


class CliEntryTest(unittest.TestCase):
    def test_python_m_render_entry_exists(self):
        # 拆成包后 `python3 render.py` 不再可用，run-*.sh 改走 `python3 -m render`；
        # 缺了 render/__main__.py 时 python -m render 会报「cannot be directly executed」。
        path = os.path.join(ROOT, "render", "__main__.py")
        self.assertTrue(os.path.exists(path))
        with io.open(path, encoding="utf-8") as f:
            src = f.read()
        self.assertIn("def main(", src)
        self.assertIn("sys.exit(main())", src)


class HrefTest(unittest.TestCase):
    def test_href_only_prefixes(self):
        self.assertEqual(site_paths.href("/macro.html"), site_paths.BASE + "/macro.html")
        # 不重复前缀、不改路径本身
        self.assertFalse(site_paths.href("/a/b.html").startswith("/geointel/geointel"))

    def test_nav_items_have_unique_paths(self):
        paths = [p for _l, p, _k in site_shell.NAV_ITEMS]
        self.assertEqual(len(paths), len(set(paths)))
        self.assertTrue(all(p.startswith("/") and p.endswith(".html") for p in paths))


if __name__ == "__main__":
    unittest.main()