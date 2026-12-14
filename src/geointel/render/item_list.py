"""材料行渲染：全站所有列表共用。

单独成文件的原因：它同时被首页、区域页、透镜页使用，放 pages.py 会造成
pages ↔ region_pages 循环导入。
"""

from __future__ import annotations

from collections.abc import Iterable

from geointel.core.models import Item
from geointel.core.utils import clean, escape, relative_day


def item_list(
    items: Iterable[Item], show_source: bool = True, tr: dict[str, str] | None = None
) -> str:
    """材料行。tr 是 {原题: 译文}：有译文时显示中文，原题进 title 属性供悬停核对。

    显示层翻译不吞原文——读者随时能看到机构原本怎么说的。
    """
    rows = []
    for it in items:
        meta = f'<span class="pill">{escape(it.source)}</span>' if show_source else ""
        date = escape(relative_day(it.published) or (it.published or "")[:10])
        zh = (tr or {}).get(it.title.strip()) if tr else None
        shown = escape(zh or it.title)
        hover = f' title="{escape(it.title)}"' if zh else ""
        link = (
            f'<a class="t" href="{escape(it.link)}" rel="noopener noreferrer"{hover}>{shown}</a>'
            if it.link
            else f'<span class="t"{hover}>{shown}</span>'
        )
        summary = f'<p class="s">{escape(clean(it.summary, 220))}</p>' if it.summary else ""
        rows.append(f'<li>{link}<p class="meta">{meta}{date}</p>{summary}</li>')
    if not rows:
        return '<p class="empty">今天没有值得看的材料。宁缺毋滥。</p>'
    return '<ul class="items">' + "".join(rows) + "</ul>"
