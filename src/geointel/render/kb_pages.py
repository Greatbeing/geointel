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
        '<p class="lede">机构、指标、术语。每条事实都必须能在材料原文里找到'
        "——数字对不上就不进库。</p>",
    ]
    if not entries:
        parts.append('<p class="mat-empty">还没有词条。</p>')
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
            f'<h2>{escape(KINDS.get(kind, kind))}<span class="mat-n">{len(items)}</span></h2>'
        )
        rows = []
        for e in items:
            flag = " · 待复核" if e.status == "review" else ""
            # index-list 是两栏网格：.when 放类型，.what 放标题，否则标题被挤成竖排
            rows.append(
                f'<li><div class="when">词条</div><div>'
                f'<p class="what"><a href="kb-{escape(e.slug)}.html">{escape(e.title)}</a></p>'
                f'<p class="note">{len(e.facts)} 条事实{flag}</p></div></li>'
            )
        parts.append('<ul class="index-list">' + "".join(rows) + "</ul>")
    return "\n".join(parts)


def kb_entry_page(entry: Any, revisions: list[dict[str, Any]]) -> str:
    """单个词条：要点 / 事实（带出处）/ 关联 / 修订历史。"""
    parts = [
        f"<h1>{escape(entry.title)}</h1>",
        f'<p class="lede">{escape(entry.kind_zh)}',
    ]
    if entry.aliases:
        parts.append(f" · 又称 {escape('、'.join(entry.aliases[:6]))}")
    if entry.status == "review":
        parts.append(" ·  · 待复核")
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
            f'<tr><td>{escape(f.text)}</td><td class="pct-cell">{_src_label(f)}</td></tr>'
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

    return f"""<p class="lede">简报、备忘、知识库，按词找。</p>
<label for="q" style="position:absolute;left:-9999px">搜索</label>
<input id="q" type="search" placeholder="输入关键词，如 期限溢价、回购、复盘"
       autocomplete="off"
       style="width:100%;font:inherit;font-size:17px;padding:11px 14px;margin:8px 0 6px;
              border:1px solid var(--rule-2);border-radius:0;background:var(--paper-2);
              color:var(--ink)">
<p id="hint" aria-live="polite" style="margin:8px 0 0;font-size:12.5px;color:var(--ink-3)"></p>
<div id="res"></div>
<button id="more" hidden>显示更多结果</button>
<style>
/* 检索引擎吐出的 sr-* 结构，按 v1 的排版语言重写：发丝线、等宽小字、无圆角 */
.sr-item{{padding:18px 0;border-bottom:1px solid var(--rule)}}
.sr-item:last-child{{border-bottom:0}}
.sr-meta{{display:flex;gap:10px;font-family:var(--mono);font-size:11px;
          letter-spacing:.2em;text-transform:uppercase;color:var(--ink-3)}}
.sr-kick{{color:var(--accent);letter-spacing:.24em}}
.sr-src{{margin-left:auto}}
.sr-title{{font-family:var(--serif);font-size:18px;line-height:1.6;margin:.25em 0 .2em;
           font-weight:600}}
.sr-title a{{color:var(--ink)}}
.sr-snip{{color:var(--ink-2);font-size:14.5px;line-height:1.8;margin:0}}
.sr-item mark{{background:transparent;color:var(--accent);font-weight:700}}
#q:focus{{outline:2px solid var(--accent);outline-offset:1px}}
#more{{
  display:block;margin:24px auto 0;font:inherit;font-size:13px;padding:9px 24px;
  border:1px solid var(--rule-2);border-radius:0;background:transparent;
  color:var(--ink-2);cursor:pointer;letter-spacing:.08em;
}}
#more:hover{{border-color:var(--ink);color:var(--ink)}}
#more[hidden]{{display:none}}
</style>
<script>{SEARCH_JS}</script>"""
