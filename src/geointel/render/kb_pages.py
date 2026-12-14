"""知识库与检索页面。

从 `pages.py` 拆出：知识库是独立子系统（有存储层、有校验层），
页面自然也该独立成文件，而不是混在简报/备忘的构建器里。
"""

from __future__ import annotations

from typing import Any

from geointel.core.utils import escape


def kb_index(entries: list[Any]) -> str:
    """知识库首页：按 kind 分组列出词条。"""
    parts = [
        "<h1>知识库</h1>",
        '<p class="dek">机构、指标、术语。每条事实都必须能在材料原文里找到'
        "——数字对不上就不进库。</p>",
    ]
    if not entries:
        parts.append('<p class="empty">还没有词条。</p>')
        return "\n".join(parts)
    groups: dict[str, list[Any]] = {}
    for e in entries:
        groups.setdefault(e.kind, []).append(e)
    for kind in ("org", "indicator", "term"):
        items = groups.get(kind) or []
        if not items:
            continue
        from geointel.analysis.kb import KINDS

        parts.append(
            f'<h2>{escape(KINDS.get(kind, kind))} <span class="badge">{len(items)}</span></h2>'
        )
        rows = []
        for e in items:
            flag = '<span class="badge">待复核</span>' if e.status == "review" else ""
            rows.append(
                f'<li><a class="t" href="kb-{escape(e.slug)}.html">{escape(e.title)}</a>'
                f'<p class="meta">{len(e.facts)} 条事实 {flag}</p></li>'
            )
        parts.append('<ul class="items">' + "".join(rows) + "</ul>")
    return "\n".join(parts)


def kb_entry_page(entry: Any, revisions: list[dict[str, Any]]) -> str:
    """单个词条：要点 / 事实（带出处）/ 关联 / 修订历史。"""
    parts = [
        f"<h1>{escape(entry.title)}</h1>",
        f'<p class="dek">{escape(entry.kind_zh)}',
    ]
    if entry.aliases:
        parts.append(f" · 又称 {escape('、'.join(entry.aliases[:6]))}")
    if entry.status == "review":
        parts.append(' · <span class="badge">待复核</span>')
    parts.append("</p>")

    if entry.points:
        parts.append("<h2>要点</h2>")
        parts.append("<ul>" + "".join(f"<li>{escape(p)}</li>" for p in entry.points) + "</ul>")

    if entry.fields:
        parts.append("<h2>口径</h2>")
        rows = "".join(
            f"<tr><td>{escape(k)}</td><td>{escape(v)}</td></tr>" for k, v in entry.fields.items()
        )
        parts.append(f"<table><tbody>{rows}</tbody></table>")

    if entry.facts:
        parts.append("<h2>事实</h2>")

        def _src_label(fact: Any) -> str:
            return escape(", ".join(s.replace("item:", "")[:8] for s in fact.src))

        rows = "".join(
            f'<tr><td>{escape(f.text)}</td><td class="num">{_src_label(f)}</td></tr>'
            for f in entry.facts
        )
        parts.append(
            "<table><thead><tr><th>事实（数字须见于原文）</th>"
            f"<th>材料</th></tr></thead><tbody>{rows}</tbody></table>"
        )

    if entry.related:
        parts.append("<h2>关联词条</h2>")
        parts.append(
            "<p>"
            + "、".join(f'<a href="kb-{escape(r)}.html">{escape(r)}</a>' for r in entry.related)
            + "</p>"
        )

    if revisions:
        parts.append("<h2>修订历史</h2>")
        rows = "".join(
            f"<tr><td>{escape(str(r.get('ts', ''))[:19])}</td>"
            f"<td>{escape(str(r.get('reason', '')))}</td>"
            f"<td>{escape(str(r.get('diff', '')))}</td></tr>"
            for r in revisions[:10]
        )
        parts.append(
            f"<table><thead><tr><th>时间</th><th>原因</th><th>变更</th></tr></thead>"
            f"<tbody>{rows}</tbody></table>"
        )
    return "\n".join(parts)


def search_page() -> str:
    """站内检索页（浏览器端过滤 search.json，零第三方 JS）。"""
    from geointel.analysis.search_index import SEARCH_JS

    return f"""<h1>检索</h1>
<p class="dek">简报、备忘、知识库，按词找。</p>
<label for="q" style="position:absolute;left:-9999px">搜索</label>
<input id="q" type="search" placeholder="输入关键词，如 出口管制、期限溢价、复盘"
       autocomplete="off" autofocus
       style="width:100%;font:inherit;font-size:17px;padding:11px 13px;margin:8px 0 6px;
              border:1px solid var(--line);background:transparent;color:var(--ink)">
<p id="hint" class="s" aria-live="polite" style="color:var(--mid);font-size:.85rem"></p>
<div id="res"></div>
<button id="more" hidden
        style="display:block;margin:20px auto 0;font:inherit;font-size:.9rem;padding:8px 22px;
               border:1px solid var(--line);background:transparent;color:var(--mid);cursor:pointer">
</button>
<style>
.sr-item{{padding:16px 0;border-bottom:1px solid var(--line)}}
.sr-meta{{display:flex;gap:10px;font-size:.72rem;letter-spacing:.06em;
          text-transform:uppercase;color:var(--mid)}}
.sr-kick{{border:1px solid var(--line);border-radius:999px;padding:.05em .55em}}
.sr-src{{margin-left:auto}}
.sr-title{{font-family:Georgia,"Songti SC",serif;font-size:1.06rem;margin:.3em 0 .25em}}
.sr-title a{{border:0}}
.sr-snip{{color:var(--mid);font-size:.88rem;margin:0}}
.sr-item mark{{background:transparent;color:var(--accent);font-weight:700}}
</style>
<script>{SEARCH_JS}</script>"""
