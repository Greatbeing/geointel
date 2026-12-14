"""旧 URL 别名：v1 的地址不能因为重构就 404。

v2 把页面重命名了（calibration → forecasts、decisions → memos、
track-record → review、methodology → about、macro → region）。新名字更准确，
但旧地址已经发出去很久：外部链接、搜索引擎索引、读者书签全都指着它们。

GitHub Pages 是纯静态托管，没有 301 能力，所以只能生成跳转页：
canonical 告诉搜索引擎「真身在这里」，meta refresh 把读者带过去，
正文里再放一条手动链接兜底（CSP 与禁用 JS 的场合也能用）。

这些页面**不进页面冻结基线**——基线守的是 18 个真实页面。别名页由
tests/test_redirect_aliases.py 逐条断言（目标正确、目标真实存在），
比哈希更能表达意图。
"""

from __future__ import annotations

from pathlib import Path

from geointel.core.utils import escape

# 别名页的身份标记。重建时靠它区分「上次生成跳转页」和「这里本该是真实页面」。
ALIAS_MARKER = 'name="geointel-alias"'

# 旧地址 -> 新地址。改这张表等于改对外 URL 契约，动之前先想清楚。
LEGACY_ALIASES: dict[str, str] = {
    "calibration.html": "forecasts.html",
    "decisions.html": "memos.html",
    "track-record.html": "review.html",
    "methodology.html": "about.html",
    "macro.html": "region.html",
    # 注意：macro-weekly/index.html 曾经也在这里，指向首页。但 v2 现在有了
    # 真正的 macro-weekly/ 归档（见 archive_pages.py），那个目录页有自己的
    # 内容——别名会把它覆盖成跳转页，线上归档入口就此消失过一次。
    # 一个地址只能有一个主人：真实页面优先，别名让位。
}

_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>已迁移 · geointel</title>
<meta http-equiv="refresh" content="1;url={up}{target}">
<link rel="canonical" href="https://greatbeing.github.io/geointel/{target}">
<meta name="robots" content="noindex,follow">
<meta name="geointel-alias" content="{target}">
<style>
html{{background:#fbfaf7;color:#1d1d1b}}
body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
font:16px/1.7 -apple-system,"Segoe UI","Noto Sans SC",sans-serif}}
.box{{max-width:34rem;padding:2rem;border-top:3px double #1d1d1b;border-bottom:1px solid #d8d5cc}}
.kicker{{font-size:.75rem;letter-spacing:.18em;color:#9b2c1f;margin:0 0 .8rem}}
h1{{font-size:1.35rem;line-height:1.5;margin:0 0 .8rem;font-weight:600}}
p{{margin:0;color:#4a4a45}}
a{{color:#9b2c1f;text-decoration:none;border-bottom:1px solid currentColor}}
code{{font-family:ui-monospace,Menlo,monospace;font-size:.9em;color:#1d1d1b}}
</style>
</head>
<body>
<main class="box">
<p class="kicker">页面已迁移</p>
<h1>这个地址换了新名字</h1>
<p>正在带你前往 <a href="{up}{target}">{target}</a>。
原地址 <code>{old}</code> 会继续有效，欢迎更新书签。</p>
</main>
</body>
</html>
"""


def render_alias(old: str, target: str) -> str:
    """生成一个跳转页。

    目标一律写相对路径：站点发布在 /geointel/ 子目录下，
    绝对路径 /forecasts.html 会跑到域名根上去（404）。
    """
    up = "../" * old.count("/")
    return _TEMPLATE.format(up=up, target=target, old=escape(old))


def write_aliases(out_dir: Path, real_pages: set[str] | None = None) -> list[str]:
    """把别名页写进站点目录，返回写出的相对路径。

    `real_pages` 是**本次构建**产出的真实页面集合。判断「会不会覆盖真实页面」
    必须用它，而不是问磁盘——磁盘上还有上一次构建的残留，拿它判断会让
    重建失败（第一次实现就栽在这里），也会因为文件内容推断而变得脆弱。

    目标文件必须真实存在：生成一个把人送到 404 的跳转页比不生成更糟，
    所以构建期就校验并直接抛错。
    """
    out_dir = Path(out_dir)
    written: list[str] = []
    for old, target in sorted(LEGACY_ALIASES.items()):
        if not (out_dir / target).exists():
            raise FileNotFoundError(f"别名 {old} 指向不存在的页面 {target}")
        # 一个地址只能有一个主人。本次构建已经有真实页面占了这个路径，
        # 就不能再盖跳转页——macro-weekly/index.html 正是这样被覆盖过一次。
        if real_pages and old in real_pages:
            raise FileExistsError(
                f"别名 {old} 会覆盖本次构建的真实页面。"
                "如果那是新页面，请把它从 LEGACY_ALIASES 里删掉。"
            )
        path = out_dir / old
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_alias(old, target), encoding="utf-8")
        written.append(old)

    return written
