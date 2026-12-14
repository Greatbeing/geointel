"""模板与 CSS。

**版式直接移植自 v1**，这是刻意的取舍：v1 的排版是编辑式设计（衬线标题、1120px 版心、
顶部刊头下的双线、等宽小字标签、缩进的正文），重构不该顺手换掉它——
第一次 v2 重写 CSS 时就犯了这个错，页面退化成通用文档模板，被指出"差别太大而且丑"。

CSS 与页头结构现在与 v1 逐项对应：
  .top / .wrap / .kicker / h1.dateline / .masthead 双线 / .tagline / .section-head
  .index-list 两栏索引 / .body 倒进式段落 / ol 的等宽序号 / .colophon 页脚

v2 在 v1 基础上的增量（都不改变观感）：
  - CSP meta（v1 没有）、aria-current、打印样式
  - 深色模式沿用 v1 的配色变量，未另起一套
"""

from __future__ import annotations

import base64
import hashlib
import re

from geointel.core.utils import escape as _escape
from geointel.render.style import CSS

# v1 的刊头图形（望远镜 + 取景框），直接沿用，viewBox 决定它在顶栏的高度
WORDMARK = (
    # 从 v1 render.py 原样复制：含 geointel 九个字母的笔画与 t 上方的 accent 方块
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="-250.00 -162.00 998.00 236.00" role="img" aria-label="geointel"><g fill="none" stroke="currentColor" stroke-width="12" stroke-linecap="round"><circle cx="-150" cy="-50" r="70"/><path d="M -220 -50 H -80"/></g><rect x="-112" y="-122" width="26" height="26" style="fill:var(--accent,#9b2c1f)"/><g fill="none" stroke="currentColor" stroke-width="16.0" stroke-linecap="round" stroke-linejoin="round"><path d="M 100.00 -50.00 A 50.00 50.00 0 0 1 0.00 -50.00 A 50.00 50.00 0 0 1 100.00 -50.00 M 100.00 -50.00 V 30 A 32.00 32.00 0 0 1 68.00 62.00"/><path d="M 126.00 -50.00 H 226.00 A 50.00 50.00 0 1 0 211.36 -14.64"/><path d="M 352.00 -50.00 A 50.00 50.00 0 0 1 252.00 -50.00 A 50.00 50.00 0 0 1 352.00 -50.00"/><path d="M 388.00 0.00 V -100"/><path d="M 418.00 0.00 V -50.00 A 50.00 50.00 0 0 1 518.00 -50.00 V 0"/><path d="M 556.00 0.00 V -145 M 542.00 -100.00 H 574.00"/><path d="M 614.00 -50.00 H 714.00 A 50.00 50.00 0 1 0 699.36 -14.64"/><path d="M 740.00 0.00 V -152.00"/></g><g fill="currentColor" stroke="none"><rect x="379.00" y="-142.00" width="18.0" height="18.0"/></g></svg>'
)

SLOGAN = "判断留痕，到期对账。"
SLOGAN_SUB = "先读世界，再下判断。"
SITE_ORIGIN = "https://greatbeing.github.io"

# 顶部导航：与 v1 同样收为 6 项，运维页放页脚
NAV_ITEMS = [
    ("index.html", "简报"),
    ("region.html", "区域宏观研究"),
    ("pillars.html", "主线"),
    ("memos.html", "决策备忘录"),
    ("review.html", "战绩"),
    ("search.html", "检索"),
]
# 页脚链接：v1 放在 colophon 里的几页
FOOT_ITEMS = [
    ("about.html", "方法论"),
    ("alerts.html", "触发告警"),
    ("forecasts.html", "概率校准"),
    ("kb.html", "知识库"),
]

PAGE = """<!doctype html>
<html lang="zh-Hans">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{csp}">
<title>{title}</title>
<meta name="description" content="{description}">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{description}">
<meta property="og:type" content="website">
<meta name="generator" content="geointel v2">
<style>{css}</style>
</head>
<body>
<div class="top">
<a class="brand" href="{home}" aria-label="geointel">{mark}</a>
<nav>{nav}</nav>
</div>
<div class="wrap">
<header class="masthead">
<p class="kicker">{kicker}</p>
<h1 class="dateline">{title_text}</h1>
{tagline}
</header>
<div class="body">
{content}
</div>
<footer class="colophon">
<span class="slogan">{slogan}</span>
<span>只基于抓取材料</span>
<span>{foot}</span>
<span>{generated} UTC 更新</span>
</footer>
</div>
</body>
</html>
"""


def render_page(  # noqa: PLR0917 - 与 v1 page() 的参数顺序对齐，便于对照
    title: str,
    kicker: str,
    content: str,
    current: str = "",
    description: str = "",
    generated: str = "",
) -> str:
    """拼一整页 HTML。结构对齐 v1 的 page()：刊头 + 双线 + 正文 + 页脚。

    title 同时用作 <title> 与 h1.dateline（v1 就是这样：日报的 h1 是日期）。
    """
    doc_title = title if "geointel" in title.lower() else f"{title} · geointel"
    csp = _csp_for(content)
    desc = _escape(description or kicker or title)
    return PAGE.format(
        title=_escape(doc_title),
        title_text=_escape(title),
        description=desc,
        kicker=_escape(kicker),
        css=CSS,
        csp=csp,
        home="index.html",
        mark=WORDMARK,
        nav=nav_html(current),
        tagline=f'<p class="tagline">{_escape(SLOGAN)}</p>',
        content=content,
        slogan=_escape(SLOGAN),
        foot=foot_html(),
        generated=_escape(generated),
    )


_CSP_HEAD = (
    "default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
    "base-uri 'none'; form-action 'none'"
)


def _csp_for(content: str) -> str:
    """按页面里的行内脚本生成 CSP。

    默认策略是 default-src 'none'（最严：不执行任何脚本）。检索页需要跑一段
    自带的行内 JS，就只给这一段的 sha256 开白名单——绝不放开了事写成
    'unsafe-inline'。之前写死 default-src 'none' 的后果是线上搜索框完全没反应，
    因为脚本被浏览器直接拦掉了，页面上看不出任何报错。
    """
    scripts = re.findall(r"<script[^>]*>(.*?)</script>", content, re.S)
    if not scripts:
        return _CSP_HEAD
    hashes = " ".join(
        f"'sha256-{base64.b64encode(hashlib.sha256(s.encode()).digest()).decode()}'"
        for s in scripts
    )
    # connect-src 'self'：检索页要 fetch 同源的 search.json；没有它，fetch 会被
    # default-src 'none' 拦下，搜索框照样一动不动。范围仍限本站。
    return f"{_CSP_HEAD}; script-src {hashes}; connect-src 'self'"


def nav_html(current: str = "") -> str:
    """顶部导航。current 传文件名（如 region.html）时高亮对应项。"""
    return "".join(
        '<a href="{href}"{cur}>{label}</a>'.format(
            href=href,
            cur=' aria-current="page"' if href == current else "",
            label=label,
        )
        for href, label in NAV_ITEMS
    )


# 旧名保留：测试与 API 有引用，语义未变
render_nav = nav_html


def foot_html() -> str:
    return " · ".join(f'<a href="{h}">{label}</a>' for h, label in FOOT_ITEMS)
