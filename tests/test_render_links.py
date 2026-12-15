"""render 的站内一致性门禁：死链检查与退出码。

为什么值得测：退出码是**契约**。render.py 原来永远 exit 0，
而 run-*.sh 的退出码取的是后续 publish.sh——于是「这轮渲染有死链」
对 systemd 和 health 完全不可见。
"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import bench  # noqa: E402
import render  # noqa: E402


def _site(tmp, files):
    for rel, body in files.items():
        p = os.path.join(tmp, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True) if os.path.dirname(p) else None
        with open(p, "w", encoding="utf-8") as f:
            f.write(body)


class CheckLinksTest(unittest.TestCase):
    def test_detects_broken_local_links(self):
        with tempfile.TemporaryDirectory() as d:
            _site(d, {
                "index.html": '<a href="/kb/a.html">ok</a>'
                              '<a href="/nope.html">bad</a>'
                              '<img src="/geointel/missing.png">',
                "kb/a.html": '<a href="../index.html">up</a>',
            })
            got = render.check_links(d)
        self.assertIn(("index.html", "/nope.html"), got)
        self.assertIn(("index.html", "/geointel/missing.png"), got)
        self.assertEqual(len(got), 2)

    def test_ignores_external_and_template_links(self):
        with tempfile.TemporaryDirectory() as d:
            _site(d, {"index.html":
                      '<a href="https://x.com/a">ext</a>'
                      '<a href="mailto:a@b.c">mail</a>'
                      '<a href="${tpl}">tpl</a>'
                      '<a href="/x.html?a=1#frag">query</a>'})
            got = render.check_links(d)
        # 只有 /x.html 是真死链（query/fragment 被剥掉后仍指向不存在的文件）
        self.assertEqual(got, [("index.html", "/x.html")])

    def test_ignores_links_inside_script(self):
        with tempfile.TemporaryDirectory() as d:
            _site(d, {"index.html": '<script>var u="/nope.html";</script>'
                                    '<a href="/index.html">self</a>'})
            self.assertEqual(render.check_links(d), [])

    def test_missing_dir_is_empty(self):
        self.assertEqual(render.check_links(os.path.join(ROOT, "docs", "__nope__")), [])


class ExitCodeTest(unittest.TestCase):
    def test_dead_links_mean_failure(self):
        self.assertEqual(render.exit_code({"dead_links": 2}), 3)

    def test_clean_build_is_zero(self):
        self.assertEqual(render.exit_code({"dead_links": 0}), 0)
        self.assertEqual(render.exit_code({}), 0)
        self.assertEqual(render.exit_code(None), 0)


class SingleImplementationTest(unittest.TestCase):
    def test_bench_and_render_agree_on_broken_count(self):
        # 自检与渲染必须用同一份判定：否则「bench 说 0 死链」与
        # 「render 认为有死链」会互相矛盾，两个信号都不能信。
        with tempfile.TemporaryDirectory() as d:
            _site(d, {"index.html": '<a href="/missing.html">bad</a>',
                      "kb/a.html": "<p>ok</p>"})
            state = bench.site_state(d)
            direct = render.check_links(d)
        self.assertEqual(state["broken_count"], len(direct))
        self.assertEqual(state["broken_count"], 1)


if __name__ == "__main__":
    unittest.main()