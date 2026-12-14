"""历史归档页：日报、决策备忘、周报。

v1 把这三类内容渲染到 `docs/digest/`、`docs/decisions/`、`docs/macro-weekly/`，
合计 84 个页面。v2 重构时这三块**完全没有实现**——线上 400 个地址里
它们占了 84 个，发布 v2 就会一起 404。

数据来源是 `out/` 下的 Markdown（frontmatter + 正文），和 v1 同构：
    out/digest/2026-11-10.md
    out/decisions/2026-11-11-fed-hike-90d.md
    out/macro-weekly/2026-12-10.md

这里只做「渲染」，不做「选择」：文件名就是 URL，frontmatter 就是元数据。
v2 的管线将来会自己产出这些文件（见 pipeline/orchestrator.py 的 digest 步骤），
归档渲染对两边都适用。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from geointel.core.utils import escape
from geointel.render.markdown import render as md_render

_FM = re.compile(r"^---\n(.*?)\n---\n", re.S)
# 生成流程留在正文里的运维行（源状态、抓取条数…），读者不需要
_OPS_LINE = re.compile(r"^(源状态|抓取状态|统计窗口|覆盖率)\s*[:：]")
# 备忘录末尾常附一段机读 JSON（情景/触发条件），页面上已有正文化表达
_FENCE = re.compile(r"```[a-zA-Z]*\s*\n(.*?)```", re.S)


def strip_lede(text: str) -> str:
    """去掉正文开头的 h1、紧随的加粗日期行和分隔线。

    v1 的原话：「刊头已经承担了这些信息」。不去掉的后果是标题印两遍——
    页头大标题一次，正文里又一次。真实数据上亲眼见到。
    """
    lines = text.split("\n")
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines) and lines[i].startswith("# "):
        i += 1
        while i < len(lines) and not lines[i].strip():
            i += 1
        if i < len(lines) and re.match(r"^\*\*.+\*\*$", lines[i].strip()):
            i += 1
            while i < len(lines) and not lines[i].strip():
                i += 1
        if i < len(lines) and lines[i].strip() in ("---", "***", "___"):
            i += 1
    return "\n".join(lines[i:])


def strip_ops(text: str) -> str:
    """删掉运维行。v1 有这个函数，v2 漏了——读者看到「源状态：35/36」很困惑。"""
    return "\n".join(line for line in text.split("\n") if not _OPS_LINE.match(line.strip()))


def strip_data_blocks(text: str) -> str:
    """删掉正文里以 { 或 [ 开头的代码块。

    v1 的原话：「备忘录末尾常带一段 JSON（情景/触发条件的机读版），
    页面上已有正文化表达，不再重复展示。」漏掉这步的后果很直接——
    整块机器配置会被原样印在页面上。
    """

    def drop(m: re.Match[str]) -> str:
        body = m.group(1).strip()
        return "\n" if body.startswith(("{", "[")) else m.group(0)

    return _FENCE.sub(drop, text)


# 归档的三种形态，和 v1 的目录布局一一对应
KINDS = {
    "digest": "每日简报",
    "decisions": "决策备忘录",
    "macro-weekly": "周报",
}


@dataclass
class ArchivePage:
    """一篇归档文章的渲染结果。"""

    slug: str  # 文件名去掉 .md，就是 URL 里那一段
    kind: str
    title: str
    body_html: str
    meta: dict[str, str] = field(default_factory=dict)


def parse_frontmatter(raw: str) -> tuple[dict[str, str], str]:
    """拆 frontmatter。只认 `key: value` 单行——v1 就是这么写的，别过度设计。"""
    m = _FM.match(raw)
    if not m:
        return {}, raw
    meta: dict[str, str] = {}
    for line in m.group(1).split("\n"):
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    return meta, raw[m.end() :]


def _cn_date(day: str) -> str:
    """2026-11-10 -> 2026 年 11 月 10 日（v1 的日报标题格式）。"""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", day)
    if not m:
        return day
    return f"{m.group(1)} 年 {int(m.group(2))} 月 {int(m.group(3))} 日"


def _title_for(kind: str, slug: str, meta: dict[str, str]) -> str:
    if kind == "digest":
        return _cn_date(slug)
    if kind == "decisions":
        # v1 用 frontmatter 里的 question 当标题，没有才退回文件名
        return meta.get("question") or slug
    if kind == "macro-weekly":
        return f"10+3 周报 · {slug}"
    return slug


def load_archives(out_dir: Path) -> dict[str, list[ArchivePage]]:
    """扫 `out/` 下的三类归档，按 kind 分组，各组内按时间倒序。"""
    out_dir = Path(out_dir)
    result: dict[str, list[ArchivePage]] = {}
    for kind in KINDS:
        d = out_dir / kind
        if not d.is_dir():
            continue
        pages = []
        for md in sorted(d.glob("*.md")):
            raw = md.read_text(encoding="utf-8")
            meta, body = parse_frontmatter(raw)
            slug = md.stem
            pages.append(
                ArchivePage(
                    slug=slug,
                    kind=kind,
                    title=_title_for(kind, slug, meta),
                    body_html=md_render(strip_lede(strip_data_blocks(strip_ops(body))).strip()),
                    meta=meta,
                )
            )
        # 文件名以日期开头，倒序即最新在前
        pages.sort(key=lambda p: p.slug, reverse=True)
        if pages:
            result[kind] = pages
    return result


def archive_page(page: ArchivePage) -> str:
    """归档文章正文。顶部给一行元信息，v1 就是这么区分归档和当日页的。"""
    parts: list[str] = []
    bits = []
    if page.kind == "decisions":
        if h := page.meta.get("horizon_days"):
            bits.append(f"视界 {escape(h)} 天")
        if n := page.meta.get("items_used"):
            bits.append(f"基于 {escape(n)} 条材料")
        if t := page.meta.get("generated_at"):
            bits.append(escape(t[:10]))
    elif page.kind == "digest":
        if n := page.meta.get("items_selected"):
            bits.append(f"{escape(n)} 条入选")
        if s := page.meta.get("sources_ok"):
            bits.append(f"源 {escape(s)}")
    if bits:
        parts.append(f'<p class="lede">{" · ".join(bits)}</p>')
    parts.append(page.body_html)
    return "\n".join(parts)


def archive_index(kind: str, pages: list[ArchivePage]) -> str:
    """归档目录页（`digest/index.html` 之类）：按时间列出全部。"""
    label = KINDS.get(kind, kind)
    if not pages:
        return f'<p class="mat-empty">还没有{escape(label)}。</p>'
    rows = []
    for p in pages:
        title = _cn_date(p.slug) if kind == "digest" else p.title
        rows.append(
            f'<li><a href="{escape(p.slug)}.html">{escape(title)}</a>'
            f'<span class="when">{escape(p.slug[:10])}</span></li>'
        )
    return (
        f'<p class="lede">{escape(label)}归档，共 {len(pages)} 篇，最新在上。</p>'
        f'<ul class="plain-list">{"".join(rows)}</ul>'
    )
