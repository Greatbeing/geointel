"""csp.py：按页面内容生成 Content-Security-Policy。

为什么值得单独测：CSP 写错的典型表现是「页面上看不出任何报错」——
脚本被浏览器静默拦掉，看起来像「功能坏了但没线索」。
所以这里逐条钉住白名单的粒度。
"""
import base64
import hashlib
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import csp  # noqa: E402
import kb_refs  # noqa: E402
import render  # noqa: E402


def sha_token(body):
    return "'sha256-%s'" % base64.b64encode(
        hashlib.sha256(body.encode("utf-8")).digest()).decode("ascii")


class PolicyTest(unittest.TestCase):
    def test_script_free_page_is_strict(self):
        pol = csp.policy("<p>正文</p>")
        self.assertIn("default-src 'none'", pol)
        self.assertIn("script-src 'self'", pol)
        self.assertNotIn("sha256-", pol)
        self.assertNotIn("unsafe-inline' https", pol.split("style-src")[0])

    def test_inline_script_gets_its_own_hash(self):
        body = 'console.log("hi")'
        pol = csp.policy("<script>%s</script>" % body)
        self.assertIn(sha_token(body), pol)
        # 不能顺手放开成 unsafe-inline
        script_src = pol.split("script-src ")[1].split(";")[0]
        self.assertNotIn("unsafe-inline", script_src)

    def test_duplicate_inline_script_hashed_once(self):
        body = "var a=1"
        pol = csp.policy("<script>%s</script><script>%s</script>" % (body, body))
        self.assertEqual(pol.count(sha_token(body)), 1)

    def test_external_script_is_not_hashed(self):
        pol = csp.policy('<script src="https://cdn.jsdelivr.net/x.js"></script>')
        self.assertNotIn("sha256-", pol)

    def test_cdn_only_when_referenced(self):
        self.assertNotIn("cdn.jsdelivr.net", csp.policy("<p>x</p>"))
        pol = csp.policy('<link rel="stylesheet" href="https://cdn.jsdelivr.net/k.css">')
        self.assertIn("cdn.jsdelivr.net", pol.split("script-src")[1])

    def test_connect_src_allows_own_json(self):
        # 检索页 fetch('search.json') 需要 connect-src 'self'
        self.assertIn("connect-src 'self'", csp.policy(""))

    def test_img_src_allows_data_uri_favicon(self):
        self.assertIn("img-src 'self' data:", csp.policy(""))

    def test_inline_hashes_ignores_empty_script(self):
        self.assertEqual(csp.inline_hashes("<script>  </script>"), [])


class PageIntegrationTest(unittest.TestCase):
    def _policy_of(self, html_text):
        m = re.search(r'Content-Security-Policy" content="([^"]*)"', html_text)
        return m.group(1) if m else None

    def test_render_page_embeds_policy(self):
        doc = render.page("标题", "副标题", "<p>正文</p>")
        self.assertIsNotNone(self._policy_of(doc))
        self.assertIn("default-src", self._policy_of(doc))

    def test_render_page_hashes_its_own_inline_script(self):
        body = 'window.x=1'
        doc = render.page("标题", "副标题", "<p>正文</p><script>%s</script>" % body)
        pol = self._policy_of(doc).replace("&#x27;", "'")
        self.assertIn(sha_token(body), pol)

    def test_katex_loader_is_hashable_not_onload_attribute(self):
        # 内联事件属性（onload=）在严格 CSP 下会被拦，且不能用哈希放行。
        html_text = kb_refs.formula_html("E = mc^2")
        self.assertNotIn("onload=", html_text)
        pol = csp.policy(html_text)
        for body in re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>",
                               html_text, re.S):
            self.assertIn(sha_token(body), pol)
        self.assertIn("cdn.jsdelivr.net", pol)


if __name__ == "__main__":
    unittest.main()