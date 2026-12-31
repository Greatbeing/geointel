"""render 拆包后的结构守卫。

拆包的价值全在“依赖方向单向”和“行为不变”这两点上，
所以这两点都必须被测试钉住，否则下次改动会悄悄破坏它们。
"""
import ast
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


RENDER_SUBMODULES = ("common.py", "track_record.py", "macro.py", "digest.py", "decisions.py")


class PackageBoundaryTest(unittest.TestCase):
    """render/ 包内的依赖方向守卫：子模块导入期不反向依赖包、依赖图无环。

    破了不会让任何用例变红（只有某个组合真的触发导入期环才会报错），所以钉在这里。
    """

    def _src(self, name):
        with io.open(os.path.join(ROOT, "render", name), encoding="utf-8") as f:
            return f.read()

    def test_submodules_do_not_import_render_at_module_level(self):
        # 子模块只能在函数里经 common.pkg() 拿包属性；模块级 import render
        # 会把编排层拉回来，并在包初始化途中形成导入期环。
        for name in RENDER_SUBMODULES:
            tree = ast.parse(self._src(name))
            for node in tree.body:  # 只看模块级；函数内的 import render 是 pkg() 的正常写法
                if isinstance(node, ast.Import):
                    self.assertNotIn("render", [a.name for a in node.names],
                                     "%s 模块级 import render" % name)
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    self.assertNotEqual((node.module or "").split(".")[0], "render",
                                        "%s 模块级 from render import" % name)

    def test_submodule_import_graph_is_acyclic(self):
        graph = {}
        for name in RENDER_SUBMODULES:
            deps = set()
            for node in ast.walk(ast.parse(self._src(name))):
                if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module:
                    deps.add(node.module.split(".")[0] + ".py")
            graph[name] = deps & set(RENDER_SUBMODULES)
        state = {}

        def visit(node, path):
            state[node] = 1
            for dep in graph[node]:
                if state.get(dep) == 1:
                    self.fail("render 子模块循环导入：" + " -> ".join(path + [dep]))
                if state.get(dep) is None:
                    visit(dep, path + [dep])
            state[node] = 2

        for name in RENDER_SUBMODULES:
            if state.get(name) is None:
                visit(name, [name])

    def test_package_init_reexports_every_submodule(self):
        # 门面必须继续汇总五个子模块（搬错文件不会让谁报错，只会让 render.xxx 静默消失）。
        for name in RENDER_SUBMODULES:
            mod = name[:-3]
            self.assertTrue(hasattr(render, mod), "render.%s 子模块未挂到包上" % mod)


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