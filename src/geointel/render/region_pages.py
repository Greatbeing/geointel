"""10+3 区域页：机构研究 / 区域宏观信号 / 相关判断 / 覆盖情况。

拆出 pages.py 的原因：单文件不得超过 350 行（见 docs/REVIEW.md 的工程约束），
而区域页与报告页的数据形状完全不同（吃 RegionalMaterial，不是 items+memos）。
"""

from __future__ import annotations

from typing import Any

from geointel.core.utils import escape
from geointel.render.item_list import item_list


# ---------------------------------------------------------------- 10+3 区域
def region_page(
    material: Any, lens_name: str = "10+3 区域", tr: dict[str, str] | None = None
) -> str:
    """10+3 机构板块：机构研究 / 区域宏观信号 / 相关判断。

    版式沿用 v1 的克制：只列读者需要的，材料池大小、命中数等运维数字不上页面。
    """
    parts = [
        f"<h1>{escape(lens_name)}</h1>",
        '<p class="dek">东盟十国加中国、日本、韩国。机构研究在前，区域宏观信号在后，'
        "每个经济体最多两条——不让一个国家的新闻刷满整页。</p>",
    ]
    counts = material.counts
    if sum(counts) == 0:
        parts.append('<p class="empty">本期没有命中区域口径的材料。</p>')
        return "\n".join(parts)

    if material.published:
        parts.append("<h2>机构研究</h2>")
        parts.append(item_list(material.published, tr=tr))

    if material.regional:
        parts.append("<h2>区域宏观信号</h2>")
        grouped: dict[str, list[Any]] = {}
        for it in material.regional:
            from geointel.analysis.region import country_code_for_item, load_lens

            code = country_code_for_item(it, load_lens())
            name = load_lens().country_names_zh.get(code, "其他")
            grouped.setdefault(name, []).append(it)
        for name, rows in grouped.items():
            parts.append(f'<h3>{escape(name)} <span class="badge">{len(rows)}</span></h3>')
            parts.append(item_list(rows, tr=tr))

    if material.decisions:
        parts.append("<h2>相关判断</h2>")
        rows = "".join(
            f'<li><a href="memo-{escape(str(d.get("slug", "")))}.html">'
            f"{escape(str(d.get('question', '')))}</a></li>"
            for d in material.decisions
        )
        parts.append(f'<ul class="items">{rows}</ul>')

    coverage = {k: v["count"] for k, v in material.country_coverage.items() if v["count"]}
    if coverage:
        from geointel.analysis.region import load_lens

        names = load_lens().country_names_zh
        parts.append("<h2>覆盖情况</h2>")
        cells = "".join(
            f'<span class="pill">{escape(names.get(k, k))} {v}</span>'
            for k, v in sorted(coverage.items(), key=lambda kv: -kv[1])
        )
        parts.append(f"<p>{cells}</p>")
    return "\n".join(parts)
