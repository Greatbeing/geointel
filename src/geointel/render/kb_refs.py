"""知识库参考层（kb_refs）：术语定义层 + 主题框架层。

这一层的数据**不是系统生成的**，是两个外部知识库导入的：
Better Quant Wiki 的术语词条、EcoFin 的章节框架。线上 305 个 kb 页面里
有 219 个来自这里，而它们只存在于线上数据库——仓库、CI、沙箱都没有。

## 所以这里的核心原则是「缺数据不许删东西」

v1 有过一次事故：对全新数据库跑 render，kb_names 为空，245 个已提交的
词条页被集体清空。原因是「本地知道的 = 全部」这个隐含假设。

本模块的做法：

1. 表不存在 / 表是空的 → 返回空列表，渲染层**一个页面都不碰**（不是渲染成空页）。
2. 表里有数据 → 按线上同样的路径 `kb/<slug>.html` 输出。
3. 判断「有没有数据」看的是行数，不是构建是否成功。

这样即使今天这台机器拿不到那批数据，站点也不会掉一个页面——只会停在
原来的状态，直到有人在有数据的环境里重建。

## 与自动词条的关系

`kb_entries`（系统自己维护、带事实出处的词条）走原有路径；本层是补充。
两者在索引页上分区展示，详情页共用一个目录。
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from geointel.observability.logging import get_logger

log = get_logger(__name__)

# 术语分组的中文名（v1 GROUP_ZH 的等价物；未知分组原样显示）
GROUP_ZH = {
    "derivatives": "衍生品与波动",
    "statistics": "统计推断与回归",
    "markets": "市场与微观结构",
    "economics": "宏观与政策",
    "finance": "公司金融与会计",
}


@dataclass
class KbRef:
    """一条参考词条。term 有定义/公式/误区，theme 只有章节结构。"""

    slug: str
    layer: str  # term | theme
    kind: str
    title_zh: str
    title_en: str = ""
    abbr: str = ""
    definition: str = ""
    formula: str = ""
    why: str = ""
    caveat: str = ""
    related: list[str] = None  # type: ignore[assignment]
    plain: str = ""

    def __post_init__(self) -> None:
        if self.related is None:
            self.related = []

    @property
    def kind_zh(self) -> str:
        return GROUP_ZH.get(self.kind, self.kind)


def _decode(value: str) -> list[str]:
    try:
        got = json.loads(value or "[]")
    except ValueError:
        return []
    return [str(x) for x in got] if isinstance(got, list) else []


def load_refs(db_path: str | Path) -> list[KbRef]:
    """读 kb_refs 表。表不存在或为空都返回 []——这是「不许删东西」的信号。"""
    path = Path(db_path)
    if not path.exists():
        log.info("kb_refs_absent", reason="db_missing")
        return []

    try:
        con = sqlite3.connect(path)
    except sqlite3.Error as exc:
        log.warning("kb_refs_open_failed", error=str(exc)[:200])
        return []

    try:
        rows = con.execute(
            "SELECT slug, layer, coalesce(kind,''), title_zh, coalesce(title_en,''),"
            " coalesce(abbr,''), coalesce(definition,''), coalesce(formula,''),"
            " coalesce(why,''), coalesce(caveat,''), coalesce(related,'[]')"
            " FROM kb_refs ORDER BY layer, kind, title_zh"
        ).fetchall()
    except sqlite3.Error:
        # 表不存在是正常情况（这个库没有导入过参考层）
        log.info("kb_refs_table_missing")
        return []

    plain: dict[str, str] = {}
    try:
        plain = dict(con.execute("SELECT slug, plain FROM kb_plain").fetchall())
    except sqlite3.Error:
        pass
    finally:
        con.close()

    refs = [
        KbRef(
            slug=r[0],
            layer=r[1],
            kind=r[2],
            title_zh=r[3],
            title_en=r[4],
            abbr=r[5],
            definition=r[6],
            formula=r[7],
            why=r[8],
            caveat=r[9],
            related=_decode(r[10]),
            plain=plain.get(r[0], ""),
        )
        for r in rows
    ]
    log.info("kb_refs_loaded", count=len(refs))
    return refs


# ---------------------------------------------------------------- 渲染
def ref_page(ref: KbRef, titles: dict[str, str]) -> str:
    """单条参考词条的正文。对白层/定义/公式/误区按 v1 的顺序输出。"""
    from geointel.core.utils import escape

    parts: list[str] = []
    if ref.layer == "theme":
        parts.append(f'<p class="lede">{escape(ref.kind)} · 章节结构</p>')
        if ref.definition:
            parts.append(f"<p>{escape(ref.definition)}</p>")
        try:
            sections = json.loads(ref.caveat or "[]")
        except ValueError:
            sections = []
        if sections:
            parts.append("<h2>章节</h2>")
            parts.append("<ol>" + "".join(f"<li>{escape(s)}</li>" for s in sections) + "</ol>")
        hit = [s for s in ref.related if s in titles]
        if hit:
            parts.append("<h2>相关术语</h2>")
            parts.append(
                "<p>"
                + " ".join(f'<a href="{escape(s)}.html">{escape(titles[s])}</a>' for s in hit[:20])
                + "</p>"
            )
        return "\n".join(parts)

    sub = " · ".join(x for x in (ref.kind_zh, ref.abbr) if x)
    if sub:
        parts.append(f'<p class="lede">{escape(sub)}</p>')
    if ref.title_en:
        parts.append(f'<p class="sub">{escape(ref.title_en)}</p>')
    if ref.plain:
        parts.append(f"<h2>大白话</h2><p>{escape(ref.plain)}</p>")
    if ref.definition:
        parts.append(f"<h2>定义</h2><p>{escape(ref.definition)}</p>")
    if ref.formula:
        parts.append(f'<h2>公式</h2><p class="formula"><code>{escape(ref.formula)}</code></p>')
    if ref.why:
        parts.append(f"<h2>为什么重要</h2><p>{escape(ref.why)}</p>")
    if ref.caveat:
        parts.append(f"<h2>常见误区</h2><p>{escape(ref.caveat)}</p>")
    rel = [s for s in ref.related if s in titles]
    if rel:
        parts.append("<h2>相关词条</h2>")
        parts.append(
            "<p>"
            + " ".join(f'<a href="{escape(s)}.html">{escape(titles[s])}</a>' for s in rel)
            + "</p>"
        )
    return "\n".join(parts)


def refs_index(refs: list[KbRef]) -> str:
    """索引页上的参考层分区：术语按分组、框架按学科。

    注意链接前缀：这个 HTML 拼在**根目录的 kb.html** 里，所以必须写
    `kb/<slug>.html`；而详情页内部的相关词条是同级互链，写 `<slug>.html`。
    两种场景差一个前缀，混了就是全站死链（实现时踩过）。
    """
    if not refs:
        return ""
    from geointel.core.utils import escape

    terms = [r for r in refs if r.layer == "term"]
    themes = [r for r in refs if r.layer == "theme"]

    parts: list[str] = []
    if terms:
        parts.append(f'<h2>术语（中英对照）<span class="mat-n">{len(terms)}</span></h2>')
        groups: dict[str, list[KbRef]] = {}
        for r in terms:
            groups.setdefault(r.kind_zh, []).append(r)
        for kind_zh in sorted(groups):
            parts.append(f"<h3>{escape(kind_zh)}</h3>")
            links = " ".join(
                f'<a href="kb/{escape(r.slug)}.html">{escape(r.title_zh)}</a>'
                for r in groups[kind_zh]
            )
            parts.append(f"<p>{links}</p>")
    if themes:
        parts.append(f'<h2>主题框架<span class="mat-n">{len(themes)}</span></h2>')
        links = " ".join(
            f'<a href="kb/{escape(r.slug)}.html">{escape(r.title_zh)}</a>' for r in themes
        )
        parts.append(f"<p>{links}</p>")
    return "\n".join(parts)


def ref_search_entries(refs: list[KbRef]) -> list[dict[str, Any]]:
    """并进全站检索索引，和自动词条同一个入口。"""
    out = []
    for r in refs:
        text = " ".join(x for x in (r.title_zh, r.title_en, r.definition, r.why, r.plain) if x)
        out.append(
            {
                "title": r.title_zh,
                "kicker": "知识库",
                "url": f"kb/{r.slug}.html",
                "date": "",
                "text": text,
            }
        )
    return out
