"""页面构建器：首页简报 / 备忘列表 / 判断账本 / 主线 / 透镜 / 日历 / 关于。

v1 render.py 的 12 个 page builder 收拢为纯函数：输入 data dict，输出 HTML 片段，
不碰文件系统（便于单测 + API 复用）。
"""

from __future__ import annotations

from typing import Any

from geointel.core.models import Item, Pillar
from geointel.core.taxonomy import LENSES, PILLARS, filter_lens, pillar_of
from geointel.core.utils import cn_date, escape, pct
from geointel.render.item_list import item_list


def _memo_items(memos: list[dict[str, Any]]) -> list[Item]:
    """备忘 → 材料行形状，复用 index-list 版式（v1 也是如此）。"""
    out = []
    for m in memos:
        slug = str(m.get("slug", ""))
        bits = []
        if m.get("pillar"):
            # 页面上不能出现 fiscal_sovereign 这种内部 slug，换成中文主线名
            key = str(m["pillar"])
            try:
                bits.append(str(PILLARS.get(Pillar(key), {}).get("name_zh") or key))
            except ValueError:
                bits.append(key)
        bits.append(f"置信度 {m.get('confidence', '')}")
        if m.get("review_date"):
            bits.append(f"复核 {m['review_date']}")
        out.append(
            Item(
                id=slug,
                source="",
                title=str(m.get("question", "")),
                summary=" · ".join(bits),
                published=str(m.get("memo_date", "")),
                link=f"memo-{slug}.html",
            )
        )
    return out


def home(
    _date_str: str,  # 标题由模板 masthead 渲染，这里只保留调用签名
    items: list[Item],
    memos: list[dict[str, Any]],
    lead: str = "",
    tr: dict[str, str] | None = None,
) -> str:
    """今日简报。"""  # 标题由模板的 masthead 输出，正文里不再重复 h1
    parts: list[str] = []
    if lead:
        parts.append(f'<p class="lede">{escape(lead)}</p>')
    else:
        parts.append(f'<p class="lede">{len(items)} 条材料，{len(memos)} 篇在研备忘。</p>')

    if memos:
        parts.append("<h2>在研备忘</h2>")
        parts.append(item_list(_memo_items(memos[:4]), show_source=False, filter_lang=False))

    parts.append("<h2>材料</h2>")
    parts.append(item_list(items, tr=tr))
    return "\n".join(parts)


def memos_index(memos: list[dict[str, Any]]) -> str:
    parts = [
        '<p class="lede">先框架，后判断。每篇都给出情景概率与可结算的子预测。</p>',
    ]
    if not memos:
        parts.append('<p class="mat-empty">还没有备忘。</p>')
        return "\n".join(parts)
    parts.append(item_list(_memo_items(memos), show_source=False, filter_lang=False))
    return "\n".join(parts)


def memo_page(memo: dict[str, Any], body_html: str, related: list[Item]) -> str:
    parts = [
        f'<p class="lede">成文 {escape(cn_date(str(memo.get("memo_date", ""))))} · '
        f"复核 {escape(str(memo.get('review_date', '')))} · "
        f"置信度 {escape(str(memo.get('confidence', '')))}</p>",
    ]
    scenarios = memo.get("scenarios") or []
    if scenarios:
        parts.append("<h2>情景与概率</h2>")
        rows = "".join(
            f"<tr><td>{escape(str(s.get('name', '')))}</td>"
            f'<td class="pct-cell">{pct(float(s.get("prob", 0)))}</td></tr>'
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
            f'<td class="pct-cell">{pct(float(f.get("prob", 0)))}</td></tr>'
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
        parts.append(item_list(related))
    return "\n".join(parts)


def forecasts_page(
    ledger: list[dict[str, Any]], stats: dict[str, Any], calibration: list[dict[str, Any]]
) -> str:
    parts = [
        '<p class="lede">到期认账。拿不到数据就记「无法结算」，不猜不补零。</p>',
    ]
    if stats:
        b = stats.get("brier")
        brier_text = pct(b * 100, 1) if b is not None else "—"
        # v1 用 ul.caliber 读口径：等宽小字标签 + 衬线数值，不用卡片网格
        parts.append(
            '<ul class="caliber">'
            f"<li><b>Brier</b> {brier_text} · 越低越好（0 完美；0.25 = 抛硬币）</li>"
            f"<li><b>结算</b> {stats.get('settled', 0)} / {stats.get('total', 0)} · "
            f"无法结算 {stats.get('unresolved', 0)} 条，按缺失处理，不补零</li>"
            "</ul>"
        )
    if calibration:
        parts.append("<h2>可靠性曲线</h2>")
        rows = "".join(
            f'<tr><td>{escape(str(r["bin"]))}</td><td class="pct-cell">{r["n"]}</td>'
            f'<td class="pct-cell">{pct(float(r["predicted"]) * 100, 0)}</td>'
            f'<td class="pct-cell">{pct(float(r["observed"]) * 100, 0)}</td></tr>'
            for r in calibration
        )
        parts.append(
            "<table><thead><tr><th>概率桶</th><th>样本</th><th>预测</th>"
            f"<th>实际</th></tr></thead><tbody>{rows}</tbody></table>"
        )
    if ledger:
        parts.append("<h2>台账</h2>")
        rows = "".join(
            # 不能把内部 slug（fed-path-90d）直接印在页面上：换成人能读的入口
            f'<tr><td><a href="memo-{escape(str(r.get("slug", "")))}.html">备忘</a></td>'
            f"<td>{escape(str(r.get('question', '')))}</td>"
            f'<td class="pct-cell">{r.get("settled", 0)}/{r.get("total", 0)}</td></tr>'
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
        '<p class="lede">八条全球宏观主线。每条先问机制，再看数据，最后才是判断。</p>',
    ]
    for key, fw in frameworks.items():
        name = PILLARS.get(Pillar(key), {}).get("name_zh", key)
        parts.append(
            f"<h2>{escape(str(name))}</h2>"
            '<ul class="caliber">'
            f"<li><b>问题</b> {escape(str(fw['question_zh']))}</li>"
            f"<li><b>机制</b> {escape(str(fw['mechanism']))}</li>"
            f"<li><b>指标</b> {escape('、'.join(fw['leading']))}</li>"
            f"<li><b>误区</b> {escape('、'.join(fw['traps']))}</li>"
            "</ul>"
        )
    if not frameworks:
        parts.append('<p class="mat-empty">框架数据未加载（pillars.json）。</p>')
    return "\n".join(parts)


def lenses_page(items: list[Item]) -> str:
    parts = [
        '<p class="lede">十国 + 三条跨国议题。同一批材料，换一副眼镜看。</p>',
    ]
    rendered = 0
    for lens, spec in LENSES.items():
        hits = filter_lens(items, lens)
        if not hits:
            continue
        label = str(spec.get("label_zh") or lens)  # type: ignore[union-attr]
        parts.append(f"<h2>{escape(label)}</h2>")
        parts.append(item_list(hits[:6]))
        rendered += 1
    # 用计数判断，不要用 len(parts)：删掉页面级 h1 后阈值会跟着变，是个隐蔽 bug
    if not rendered:
        parts.append('<p class="mat-empty">本期没有命中透镜的材料。</p>')
    return "\n".join(parts)


def calendar_page(upcoming: list[dict[str, Any]]) -> str:
    parts = ['<p class="lede">央行会议、数据发布、到期结算——判断的时间锚。</p>']
    if not upcoming:
        parts.append('<p class="mat-empty">暂无已登记日程。</p>')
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
        parts.append(item_list(grouped[p][:3], show_source=True))
    return "\n".join(parts)


def alerts_page(memos: list[dict[str, Any]]) -> str:
    """触发告警清单：把每篇备忘的触发条件摊平，按备忘分组。

    v1 是「同一触发条件只保留最近一次」；v2 的备忘 JSON 里 trigger 是一等
    公民，直接摊平即可，不需要再去 alerts 目录里捞文本。
    """
    parts = [
        '<p class="lede">备忘里写下的触发条件。条件成立就说明原判断的前提变了，'
        "该复核而不是硬扛。</p>",
    ]
    rows = []
    for m in memos:
        slug = str(m.get("slug", ""))
        for tg in m.get("triggers") or []:
            if not isinstance(tg, dict):
                continue
            desc = tg.get("description") or tg.get("id") or ""
            if not desc:
                continue
            action = str(tg.get("action") or "").strip()
            note = f'<p class="what">{escape(str(desc))}</p>'
            meta_bits = [
                f'<a href="memo-{escape(slug)}.html">{escape(str(m.get("question", "")))}</a>'
            ]
            if action:
                meta_bits.append(escape(action))
            rows.append(
                f'<li><div class="when">{escape(str(m.get("memo_date", "")) or "—")}</div>'
                f'<div>{note}<p class="note">{" · ".join(meta_bits)}</p></div></li>'
            )
    if rows:
        parts.append('<ul class="index-list">' + "".join(rows) + "</ul>")
    else:
        parts.append('<p class="mat-empty">还没有登记触发条件。</p>')
    return "\n".join(parts)
