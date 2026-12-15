#!/usr/bin/env python3
"""csp.py — 按页面**实际内容**生成 Content-Security-Policy。

为什么不是写死的常量：站点里绝大多数页面没有任何脚本，可以给到最严的
`default-src 'none'`；但检索页有一段内联脚本、知识库词条页从 CDN 加载 KaTeX。
写死一份只有两种结局——要么把最严的放宽成 `script-src 'unsafe-inline'`
（等于没有 CSP），要么把有脚本的页面拦坏且**页面上看不出报错**
（PR #68 的现场记录：写死 `default-src 'none'` 后搜索框完全没反应）。

所以按页面内容现算：
- 内联脚本逐个算 sha256，只给它自己开白名单（不用 unsafe-inline）；
- 外部域（KaTeX CDN）只在页面真的引了才放行；
- 其余一律 'none'。

两个刻意的取舍：
1. `style-src` 必须带 `'unsafe-inline'`：本仓库把所有 CSS 内联在 `<style>` 里，
   这是有意的设计（零额外请求、子目录部署不用处理相对路径）。改成外链是另一件事。
2. 不用 `'unsafe-hashes'` 放行内联事件属性（`onload=`）：兼容性不稳。
   KaTeX 的 `onload=` 已改成一段可哈希的内联脚本（见 kb_refs.formula_html）。
"""
import base64
import hashlib
import re

# 唯一的外部资源域。页面没引用就不放行。
CDN_ORIGIN = "https://cdn.jsdelivr.net"

# 只匹配**没有 src 属性**的 script：带 src 的是外部脚本，由 script-src 的域放行，
# 它的标签本身不需要哈希。
_INLINE_SCRIPT_RE = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", re.S)


def inline_hashes(html_text):
    """页面里所有内联脚本的 sha256，去重保序（同一段脚本出现多次只算一次）。"""
    out = []
    for match in _INLINE_SCRIPT_RE.finditer(html_text or ""):
        body = match.group(1)
        if not body.strip():
            continue
        digest = hashlib.sha256(body.encode("utf-8")).digest()
        token = "'sha256-%s'" % base64.b64encode(digest).decode("ascii")
        if token not in out:
            out.append(token)
    return out


def policy(html_text):
    """按页面内容生成 CSP 字符串（放进 <meta http-equiv> 的 content）。"""
    html_text = html_text or ""
    # 外部域只在页面真的引了才放行：绝大多数页面没有任何外链，
    # 给它们最严的策略（连 CDN 都不出现）。
    cdn = (" " + CDN_ORIGIN) if CDN_ORIGIN in html_text else ""
    scripts = ["'self'"] + inline_hashes(html_text)
    if cdn:
        scripts.append(CDN_ORIGIN)
    return "; ".join([
        "default-src 'none'",
        "base-uri 'none'",
        "form-action 'none'",
        "img-src 'self' data:",                       # 站点图标是内联 data: URI
        "style-src 'self' 'unsafe-inline'" + cdn,     # CSS 全内联，故需 unsafe-inline
        "font-src 'self'" + cdn,                      # KaTeX 字体走 CDN
        "script-src " + " ".join(scripts),
        "connect-src 'self'",                         # 检索页 fetch('search.json')
    ])