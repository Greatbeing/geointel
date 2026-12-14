"""模板与 CSS：从 v1 render.py 里 800 行内嵌字符串中抽出，独立可替换。

设计保留 v1 的版式克制：单栏、衬线标题、深色/打印齐备、运维数字不上页面。
v2 额外：CSP meta、可访问性（lang/aria）、纯静态无外链（离线可看）。
"""

from __future__ import annotations

CSS = """
:root{--ink:#12161c;--mid:#5b6672;--line:#dfe3e8;--bg:#fbfaf7;--accent:#8a2b1f;--ok:#2f6b4f}
@media(prefers-color-scheme:dark){:root{--ink:#e8e6e1;--mid:#9aa3ad;--line:#2c333b;--bg:#14181d;}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
  font:16px/1.72 -apple-system,"Segoe UI","Noto Sans SC",system-ui,sans-serif;
  -webkit-font-smoothing:antialiased}
.wrap{max-width:760px;margin:0 auto;padding:48px 22px 96px}
h1,h2,h3{font-family:Georgia,"Songti SC","Noto Serif SC",serif;line-height:1.28;font-weight:600}
h1{font-size:2.05rem;margin:0 0 .3em;letter-spacing:-.01em}
h2{font-size:1.32rem;margin:2.4em 0 .7em;padding-bottom:.3em;border-bottom:1px solid var(--line)}
h3{font-size:1.08rem;margin:1.7em 0 .4em}
a{color:var(--ink);text-decoration:none;border-bottom:1px solid var(--line)}
a:hover{color:var(--accent);border-color:var(--accent)}
.dek{color:var(--mid);font-size:1.02rem;margin:0 0 2.2em}
.meta{color:var(--mid);font-size:.83rem;letter-spacing:.02em;text-transform:uppercase}
nav.top{display:flex;gap:1.2em;flex-wrap:wrap;font-size:.9rem;margin:0 0 2.6em;
  padding-bottom:1em;border-bottom:1px solid var(--line)}
nav.top a{border:0;color:var(--mid)}
nav.top a[aria-current]{color:var(--accent);border-bottom:2px solid var(--accent);padding-bottom:.2em}
ul.items{list-style:none;padding:0;margin:0}
ul.items>li{padding:1.05em 0;border-bottom:1px solid var(--line)}
ul.items>li:last-child{border:0}
.t{display:block;font-size:1.02rem;line-height:1.48;margin-bottom:.28em}
.s{color:var(--mid);font-size:.9rem;margin:.2em 0 0}
.pill{display:inline-block;font-size:.7rem;letter-spacing:.06em;text-transform:uppercase;
  color:var(--mid);border:1px solid var(--line);border-radius:999px;padding:.1em .6em;margin-right:.45em}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:1.4em 2em}
@media(max-width:640px){.grid{grid-template-columns:1fr}.wrap{padding:32px 18px 72px}h1{font-size:1.6rem}}
.card{border:1px solid var(--line);border-radius:6px;padding:1.1em 1.2em;background:transparent}
.card h3{margin-top:0}
table{width:100%;border-collapse:collapse;font-size:.9rem;margin:1em 0}
th,td{text-align:left;padding:.5em .6em;border-bottom:1px solid var(--line)}
th{color:var(--mid);font-weight:500;font-size:.78rem;text-transform:uppercase;letter-spacing:.05em}
td.num{text-align:right;font-variant-numeric:tabular-nums}
blockquote{margin:1.4em 0;padding:.2em 0 .2em 1.1em;border-left:3px solid var(--accent);color:var(--mid)}
footer{margin-top:4em;padding-top:1.6em;border-top:1px solid var(--line);
  color:var(--mid);font-size:.82rem}
.badge{display:inline-block;font-size:.72rem;padding:.12em .55em;border-radius:3px;
  background:var(--line);color:var(--ink)}
.badge.ok{background:var(--ok);color:#fff}
.empty{color:var(--mid);font-style:italic;padding:2em 0}
pre{overflow-x:auto;background:var(--line);padding:1em;border-radius:5px;font-size:.82rem}
@media print{nav.top{display:none}body{background:#fff}.wrap{padding:0}a{border:0}}
"""

PAGE = """<!doctype html>
<html lang="zh-Hans">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy"
      content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'">
<title>{title} · 地缘情报</title>
<meta name="description" content="{description}">
<meta name="generator" content="geointel v2">
<link rel="alternate" type="application/rss+xml" title="地缘情报" href="/feed.xml">
<style>{css}</style>
</head>
<body>
<div class="wrap">
<nav class="top">{nav}</nav>
<main>
{content}
</main>
<footer>
<p>地缘情报 · 先框架，后判断。判断留痕，到期对账。<br>
本页由 geointel v2 生成于 {generated}。所有判断均为分析，不构成投资建议。</p>
</footer>
</div>
</body>
</html>
"""

NAV_ITEMS = [
    ("index.html", "今日简报"),
    ("memos.html", "研究备忘"),
    ("forecasts.html", "判断账本"),
    ("pillars.html", "主线框架"),
    ("lenses.html", "东南亚透镜"),
    ("region.html", "10+3 区域"),
    ("review.html", "复盘战绩"),
    ("kb.html", "知识库"),
    ("search.html", "检索"),
    ("calendar.html", "日历"),
    ("about.html", "关于"),
]


def render_nav(current: str) -> str:
    from geointel.core.utils import escape

    parts = []
    for href, label in NAV_ITEMS:
        cur = ' aria-current="page"' if href == current else ""
        parts.append(f'<a href="{escape(href)}"{cur}>{escape(label)}</a>')
    return "".join(parts)


def render_page(title: str, description: str, content: str, current: str = "index.html") -> str:
    from geointel.core.utils import escape, utcnow

    return PAGE.format(
        title=escape(title),
        description=escape(description),
        css=CSS,
        nav=render_nav(current),
        content=content,
        generated=utcnow().strftime("%Y-%m-%d %H:%M UTC"),
    )
