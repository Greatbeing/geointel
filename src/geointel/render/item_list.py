"""材料行渲染：全站所有列表共用。

单独成文件的原因：它同时被首页、区域页、透镜页使用，放 pages.py 会造成
pages ↔ region_pages 循环导入。

**版式严格对齐 v1 的 `ul.index-list` 约定**（`li > .when + .what + .note` 两栏网格）：
  .when  左栏等宽小字日期
  .what  右栏标题
  .note  右栏来源与摘要

第一次写 v2 时我用了自己发明的 `.t / .meta / .s`，而 CSS 是从 v1 搬来的、
根本没有这几个类——结果标题套上了 `.body h3` 的等宽红色标签样式，
日期和来源挤成一行。截图一看就露馅了。类名必须服从样式表，不能反过来。
"""

from __future__ import annotations

from collections.abc import Iterable

from geointel.core.models import Item
from geointel.core.utils import clean, escape, relative_day


def _cjk_ratio(text: str) -> float:
    letters = [c for c in (text or "") if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if "\u4e00" <= c <= "\u9fff") / len(letters)


def item_list(
    items: Iterable[Item],
    show_source: bool = True,
    tr: dict[str, str] | None = None,
    empty: str = "今天没有值得看的材料。宁缺毋滥。",
    filter_lang: bool = True,
) -> str:
    """材料列表（v1 的 index-list 版式）。

    tr 是 {原题: 译文}：有译文时显示中文，原题进 title 属性供悬停核对。
    显示层翻译不吞原文——读者随时能看到机构原本怎么说的。
    """
    rows = []
    for it in items:
        zh = (tr or {}).get(it.title.strip()) if tr else None
        shown = zh or it.title
        hover = f' title="{escape(it.title)}"' if zh else ""
        # v1 的规矩：英文摘要不进中文页面（标题已有译文），避免中英夹排
        summary = (it.summary or "").strip()
        if filter_lang and summary and _cjk_ratio(summary) < 0.5:
            summary = ""
        note_bits = []
        if show_source:
            note_bits.append(f"<b>{escape(it.source)}</b>")
        if summary:
            note_bits.append(escape(clean(summary, 120)))
        note = " · ".join(note_bits)
        link = (
            f'<a href="{escape(it.link)}" rel="noopener noreferrer"{hover}>{escape(shown)}</a>'
            if it.link
            else f"<span{hover}>{escape(shown)}</span>"
        )
        # v2 相对 v1 的一个改进：.when 显示「今天 / 3 天前」，绝对日期进 title 属性
        abs_date = (it.published or "")[:10]
        when = escape(relative_day(it.published) or abs_date or "—")
        when_title = f' title="{escape(abs_date)}"' if abs_date else ""
        rows.append(
            f'<li><div class="when"{when_title}>{when}</div><div>'
            f'<p class="what">{link}</p>'
            + (f'<p class="note">{note}</p>' if note else "")
            + "</div></li>"
        )
    if not rows:
        return f'<p class="mat-empty">{escape(empty)}</p>'
    return '<ul class="index-list">' + "".join(rows) + "</ul>"


def link_list(rows: list[tuple[str, str, str]]) -> str:
    """通用链接列表：(日期, 标题, 链接) → index-list。备忘索引、复盘页共用。"""
    if not rows:
        return '<p class="mat-empty">暂无条目。</p>'
    body = "".join(
        f'<li><div class="when">{escape(when or "—")}</div><div>'
        f'<p class="what"><a href="{escape(href)}">{escape(title)}</a></p>'
        f"{note}</div></li>"
        for when, title, href, *rest in ((r[0], r[1], r[2], *r[3:]) for r in rows)
        for note in (rest[0] if rest else "",)
    )
    return '<ul class="index-list">' + body + "</ul>"
