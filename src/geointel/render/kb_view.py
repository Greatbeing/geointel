"""知识库渲染辅助：词条链接表 + 正文自动挂链。

从存储层移出——这是展示逻辑，不该让知识库的落库模块依赖页面结构。
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from geointel.analysis.kb import Entry


def link_table(entries: list[Entry], href_base: str = "") -> dict[str, str]:
    """词条标题/别名 → 页面链接（渲染时把正文里的机构名自动挂链接）。"""
    table: dict[str, str] = {}
    for e in entries:
        url = f"{href_base}kb-{e.slug}.html"
        for name in [e.title, *e.aliases]:
            if name and len(name) >= 2:
                table[name] = url
    return dict(sorted(table.items(), key=lambda kv: -len(kv[0])))


def linkify(body_html: str, table: dict[str, str], limit: int = 1) -> str:
    """给正文里的首次出现的词条名加链接；每页每个词条只链一次，避免满屏蓝字。"""
    counts: dict[str, int] = {}
    for name, url in table.items():
        if counts.get(name, 0) >= limit:
            continue
        # 只在标签外替换：用简单分块，避免破坏已有 <a>
        parts = re.split(r"(<[^>]+>)", body_html)
        for i, part in enumerate(parts):
            if part.startswith("<"):
                continue
            if name in part and counts.get(name, 0) < limit:
                parts[i] = part.replace(name, f'<a href="{url}" class="kb-link">{name}</a>', 1)
                counts[name] = counts.get(name, 0) + 1
        body_html = "".join(parts)
    return body_html
