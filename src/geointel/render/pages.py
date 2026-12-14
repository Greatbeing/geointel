"""页面构建器：首页简报 / 备忘列表 / 判断账本 / 主线 / 透镜 / 日历 / 关于。

v1 render.py 的 12 个 page builder 收拢为纯函数：输入 data dict，输出 HTML 片段，
不碰文件系统（便于单测 + API 复用）。
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from geointel.core.models import Item, Pillar
from geointel.core.taxonomy import LENSES, PILLARS, filter_lens, pillar_of
from geointel.core.utils import clean, cn_date, escape, pct, relative_day


def _item_list(items: Iterable[Item], show_source: bool = True) -> str:
    rows = []
    for it in items:
        meta = f'<span class="pill">{escape(it.source)}</span>' if show_source else ""
        date = escape(relative_day(it.published) or (it.published or "")[:10])
        title = escape(it.title)
        link = (
            f'<a class="t" href="{escape(it.link)}" rel="noopener noreferrer">{title}</a>'
            if it.link
            else f'<span class="t">{title}</span>'
        )
        summary = f'<p class="s">{escape(clean(it.summary, 220))}</p>' if it.summary else ""
        rows.append(f'<li>{link}<p class="meta">{meta}{date}</p>{summary}</li>')
    if not rows:
        return '<p class="empty">今天没有值得看的材料。宁缺毋滥。</p>'
    return '<ul class="items">' + "".join(rows) + "</ul>"


def home(date_str: str, items: list[Item], memos: list[dict[str, Any]], lead: str = "") -> str:
    """今日简报。"""
    parts = [f"<h1>{escape(cn_date(date_str))} 简报</h1>"]
    if lead:
        parts.append(f'<p class="dek">{escape(lead)}</p>')
    else:
        parts.append(f'<p class="dek">{len(items)} 条材料，{len(memos)} 篇在研备忘。</p>')

    if memos:
        parts.append("<h2>在研备忘</h2>")
        cards = []
        for m in memos[:4]:
            slug = escape(str(m.get("slug", "")))
            q = escape(str(m.get("question", "")))
            conf = escape(str(m.get("confidence", "")))
            cards.append(
                f'<div class="card"><h3><a href="memo-{slug}.html">{q}</a></h3>'
                f'<p class="meta">置信度 {conf} · {escape(str(m.get("memo_date", "")))}</p></div>'
            )
        parts.append('<div class="grid">' + "".join(cards) + "</div>")

    parts.append("<h2>材料</h2>")
    parts.append(_item_list(items))
    return "\n".join(parts)


def memos_index(memos: list[dict[str, Any]]) -> str:
    parts = [
        "<h1>研究备忘</h1>",
        '<p class="dek">先框架，后判断。每篇都给出情景概率与可结算的子预测。</p>',
    ]
    if not memos:
        parts.append('<p class="empty">还没有备忘。</p>')
        return "\n".join(parts)
    rows = []
    for m in memos:
        slug = escape(str(m.get("slug", "")))
        q = escape(str(m.get("question", "")))
        conf = escape(str(m.get("confidence", "")))
        pill = escape(str(m.get("pillar") or ""))
        rows.append(
            f'<li><a class="t" href="memo-{slug}.html">{q}</a>'
            f'<p class="meta"><span class="pill">{pill}</span>{escape(str(m.get("memo_date", "")))}'
            f" · 置信度 {conf} · 复核 {escape(str(m.get('review_date', '')))}</p></li>"
        )
    parts.append('<ul class="items">' + "".join(rows) + "</ul>")
    return "\n".join(parts)


def memo_page(memo: dict[str, Any], body_html: str, related: list[Item]) -> str:
    q = escape(str(memo.get("question", "")))
    parts = [
        f"<h1>{q}</h1>",
        f'<p class="dek">成文 {escape(cn_date(str(memo.get("memo_date", ""))))} · '
        f"复核 {escape(str(memo.get('review_date', '')))} · "
        f"置信度 {escape(str(memo.get('confidence', '')))}</p>",
    ]
    scenarios = memo.get("scenarios") or []
    if scenarios:
        parts.append("<h2>情景与概率</h2>")
        rows = "".join(
            f"<tr><td>{escape(str(s.get('name', '')))}</td>"
            f'<td class="num">{pct(float(s.get("prob", 0)))}</td></tr>'
            for s in scenarios
            if isinstance(s, dict)
        )
        parts.append(
            f"<table><thead><tr><th>情景</th><th>概率</th></tr></thead>"
            f"<tbody>{rows}</tbody></table>"
        )
    if memo.get("triggers"):
        parts.append("<h2>触发条件</h2>")
        trig = "".join(
            f"<li>{escape(str(t.get('description') or t.get('id') or ''))}</li>"
            for t in memo["triggers"]
            if isinstance(t, dict)
        )
        parts.append(f"<ul>{trig}</ul>")
    if memo.get("forecasts"):
        parts.append("<h2>可结算子预测</h2>")
        rows = "".join(
            f"<tr><td>{escape(str(f.get('question', '')))}</td>"
            f'<td class="num">{pct(float(f.get("prob", 0)))}</td></tr>'
            for f in memo["forecasts"]
            if isinstance(f, dict)
        )
        parts.append(
            f"<table><thead><tr><th>子预测</th><th>概率</th></tr></thead>"
            f"<tbody>{rows}</tbody></table>"
        )
    parts.append("<h2>论证</h2>")
    parts.append(body_html)
    if memo.get("invalidation"):
        parts.append("<h2>失效条件</h2>")
        parts.append(f"<p>{escape(str(memo['invalidation']))}</p>")
    if related:
        parts.append("<h2>材料出处</h2>")
        parts.append(_item_list(related))
    return "\n".join(parts)


def forecasts_page(
    ledger: list[dict[str, Any]], stats: dict[str, Any], calibration: list[dict[str, Any]]
) -> str:
    parts = [
        "<h1>判断账本</h1>",
        '<p class="dek">到期认账。拿不到数据就记「无法结算」，不猜不补零。</p>',
    ]
    if stats:
        b = stats.get("brier")
        parts.append('<div class="grid">')
        brier_text = pct(b * 100, 1) if b is not None else "—"
        parts.append(
            f'<div class="card"><h3>Brier 分数</h3>'
            f'<p class="meta">{brier_text}</p>'
            f'<p class="s">越低越好（0 完美；第 25 分 = 抛硬币）</p></div>'
        )
        parts.append(
            f'<div class="card"><h3>已结算 / 总数</h3><p class="meta">'
            f"{stats.get('settled', 0)} / {stats.get('total', 0)}</p>"
            f'<p class="s">无法结算 {stats.get("unresolved", 0)} 条</p></div>'
        )
        parts.append("</div>")
    if calibration:
        parts.append("<h2>可靠性曲线</h2>")
        rows = "".join(
            f'<tr><td>{escape(str(r["bin"]))}</td><td class="num">{r["n"]}</td>'
            f'<td class="num">{pct(float(r["predicted"]) * 100, 0)}</td>'
            f'<td class="num">{pct(float(r["observed"]) * 100, 0)}</td></tr>'
            for r in calibration
        )
        parts.append(
            "<table><thead><tr><th>概率桶</th><th>样本</th><th>预测</th>"
            f"<th>实际</th></tr></thead><tbody>{rows}</tbody></table>"
        )
    if ledger:
        parts.append("<h2>台账</h2>")
        rows = "".join(
            f"<tr><td>{escape(str(r.get('slug', '')))}</td>"
            f"<td>{escape(str(r.get('question', '')))}</td>"
            f'<td class="num">{r.get("settled", 0)}/{r.get("total", 0)}</td></tr>'
            for r in ledger
        )
        parts.append(
            f"<table><thead><tr><th>备忘</th><th>问题</th><th>结算</th>"
            f"</tr></thead><tbody>{rows}</tbody></table>"
        )
    return "\n".join(parts)


def pillars_page(frameworks: dict[str, Any] | None = None) -> str:
    """主线框架页：有 frameworks 数据时展示机制/变量/领先指标/误区。"""
    if frameworks is None:
        try:
            from geointel.core.frameworks import load_frameworks

            frameworks = {k: v.to_dict() for k, v in load_frameworks().items()}
        except Exception:  # 配置缺失也要能出页面
            frameworks = {}
    parts = [
        "<h1>主线框架</h1>",
        '<p class="dek">八条全球宏观主线。每条先问机制，再看数据，最后才是判断。</p>',
        '<div class="grid">',
    ]
    for key, fw in frameworks.items():
        name = PILLARS.get(Pillar(key), {}).get("name_zh", key)
        parts.append(
            f'<div class="card"><h3>{escape(str(name))}</h3>'
            f'<p class="s"><strong>问题：</strong>{escape(str(fw["question_zh"]))}</p>'
            f'<p class="s"><strong>机制：</strong>{escape(str(fw["mechanism"]))}</p>'
            f'<p class="s"><strong>领先指标：</strong>'
            f"{escape('、'.join(fw['leading']))}</p>"
            f'<p class="s"><strong>常见误区：</strong>'
            f"{escape('、'.join(fw['traps']))}</p></div>"
        )
    if not frameworks:
        parts.append('<p class="empty">框架数据未加载（pillars.json）。</p>')
    parts.append("</div>")
    return "\n".join(parts)


def lenses_page(items: list[Item]) -> str:
    parts = [
        "<h1>东南亚透镜</h1>",
        '<p class="dek">十国 + 三条跨国议题。同一批材料，换一副眼镜看。</p>',
    ]
    for lens, spec in LENSES.items():
        hits = filter_lens(items, lens)
        if not hits:
            continue
        label = str(spec.get("label_zh") or lens)  # type: ignore[union-attr]
        parts.append(f"<h2>{escape(label)}</h2>")
        parts.append(_item_list(hits[:6]))
    if len(parts) == 2:
        parts.append('<p class="empty">本期没有命中透镜的材料。</p>')
    return "\n".join(parts)


def calendar_page(upcoming: list[dict[str, Any]]) -> str:
    parts = ["<h1>日历</h1>", '<p class="dek">央行会议、数据发布、到期结算——判断的时间锚。</p>']
    if not upcoming:
        parts.append('<p class="empty">暂无已登记日程。</p>')
        return "\n".join(parts)
    rows = "".join(
        f"<tr><td>{escape(str(e.get('date', '')))}</td>"
        f"<td>{escape(str(e.get('title', '')))}</td>"
        f"<td>{escape(str(e.get('region', '')))}</td></tr>"
        for e in upcoming
    )
    parts.append(
        f"<table><thead><tr><th>日期</th><th>事件</th><th>地区</th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
    )
    return "\n".join(parts)


def about_page(version: str, stats: dict[str, Any]) -> str:
    return f"""
<h1>关于</h1>
<p class="dek">先把机制想清楚，再给判断。给了判断，就给概率。给了概率，就等它到期。</p>
<h2>四条原则</h2>
<ul>
<li><strong>只说材料里有的。</strong>没有的材料，标注「材料不足」，不补。</li>
<li><strong>先框架，后判断。</strong>先问机制，再看数据，最后才是观点。</li>
<li><strong>给概率，不给形容词。</strong>「可能」不是判断，「65%」才是。</li>
<li><strong>到期认账。</strong>子预测绑定日频序列，自动结算，错了就是错了。</li>
</ul>
<h2>本期状态</h2>
<table>
<tr><th>项目</th><th>数值</th></tr>
<tr><td>版本</td><td>{escape(version)}</td></tr>
<tr><td>材料总数</td><td>{stats.get("items", 0)}</td></tr>
<tr><td>备忘篇数</td><td>{stats.get("memos", 0)}</td></tr>
<tr><td>已结算子预测</td><td>{stats.get("settled", 0)}</td></tr>
</table>
<h2>免责</h2>
<p>本站所有内容为分析练习，不构成投资建议。数据以原始来源为准。</p>
"""


def pillar_group(items: list[Item]) -> dict[str, list[Item]]:
    grouped: dict[str, list[Item]] = {}
    for it in items:
        p = pillar_of(it)
        grouped.setdefault(p.value, []).append(it)
    return grouped


def section_summary(items: list[Item], top: int = 5) -> str:
    """按 pillar 分组的摘要（首页副栏用）。"""
    grouped = pillar_group(items)
    parts = []
    for p in sorted(grouped, key=lambda k: -len(grouped[k]))[:top]:
        name = PILLARS.get(Pillar(p), {}).get("name_zh", p)
        parts.append(f'<h3>{escape(str(name))} <span class="badge">{len(grouped[p])}</span></h3>')
        parts.append(_item_list(grouped[p][:3], show_source=True))
    return "\n".join(parts)


# ---------------------------------------------------------------- 10+3 区域
def region_page(material: Any, lens_name: str = "10+3 区域") -> str:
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
        parts.append(_item_list(material.published))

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
            parts.append(_item_list(rows))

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
