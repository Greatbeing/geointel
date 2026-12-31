"""site_shell.py — 页面骨架、品牌标识与导航（页面身份的唯一处）。

page() 是站内所有页面的唯一外壳：<head> 的 SEO meta、CSP、顶栏导航、页脚。
导航只在这里定义一次，检索页也从 NAV_ITEMS 渲染——两份定义迟早漂移，
而 bench 的「导航一致性」门禁只能事后发现，不如根本不留两份。

CSS 走 site_style.CSS（**调用时**读），因为可选模块 ledger_view 会在导入时
往基础样式后面追加一段；用 `from site_style import CSS` 会拿到追加前的值。
"""
import html
import re
from datetime import datetime, timezone

import csp
import site_style
from site_paths import href

# canonical 用的站点源：只写域名；路径前缀 BASE 统一由 href() 拼，这里别再带 /geointel
SITE_ORIGIN = "https://greatbeing.github.io"

# 标记 + wordmark：圆=世界，横线=地平线，砖红方块=写下的概率；字母部分（几何单线条骨架，小写、正圆、直竖），由 geointel-brand/gen.py 生成：
# 统一线宽 16/100 x-height + geo/intel 之间留一格呼吸 + i 的点改成小方块（数据点）。
# currentColor 继承页面文字色，深色模式自动跟随。
WORDMARK = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="-250.00 -162.00 998.00 236.00" '
    'role="img" aria-label="geointel">'
    '<g fill="none" stroke="currentColor" stroke-width="12" stroke-linecap="round"><circle cx="-150" cy="-50" r="70"/><path d="M -220 -50 H -80"/></g><rect x="-112" y="-122" width="26" height="26" style="fill:var(--accent,#9b2c1f)"/>'
    '<g fill="none" stroke="currentColor" stroke-width="16.0" stroke-linecap="round" '
    'stroke-linejoin="round">'
    '<path d="M 100.00 -50.00 A 50.00 50.00 0 0 1 0.00 -50.00 A 50.00 50.00 0 0 1 100.00 -50.00 M 100.00 -50.00 V 30 A 32.00 32.00 0 0 1 68.00 62.00"/>'
    '<path d="M 126.00 -50.00 H 226.00 A 50.00 50.00 0 1 0 211.36 -14.64"/>'
    '<path d="M 352.00 -50.00 A 50.00 50.00 0 0 1 252.00 -50.00 A 50.00 50.00 0 0 1 352.00 -50.00"/>'
    '<path d="M 388.00 0.00 V -100"/>'
    '<path d="M 418.00 0.00 V -50.00 A 50.00 50.00 0 0 1 518.00 -50.00 V 0"/>'
    '<path d="M 556.00 0.00 V -145 M 542.00 -100.00 H 574.00"/>'
    '<path d="M 614.00 -50.00 H 714.00 A 50.00 50.00 0 1 0 699.36 -14.64"/>'
    '<path d="M 740.00 0.00 V -152.00"/></g>'
    '<g fill="currentColor" stroke="none">'
    '<rect x="379.00" y="-142.00" width="18.0" height="18.0"/></g></svg>'
)

SLOGAN = "判断留痕，到期对账。"
SLOGAN_SUB = "先读世界，再下判断。"

# 顶栏导航：**唯一定义处**。page() 与检索页都用它。
# 原来同一份列表在 render.py 里写了两遍（page() 一份、生成检索页一份），
# 加一个导航项要改两处，漏一处就会让检索页的导航与全站不一致——
# bench 的「导航一致性」门禁正是为此设的，但那是事后发现，不如根本不留两份。
NAV_ITEMS = [("简报", "/index.html", "digest"),
             ("区域宏观研究", "/macro.html", "macro"),
             ("主线", "/pillars.html", "pillars"),
             ("决策备忘录", "/decisions.html", "decisions"),
             ("战绩", "/track-record.html", "track-record"),
             ("检索", "/search.html", "search")]

# 英文站的导航（四页）。两个站的分工（2026-12-31 定的定位）：
#   中文站 =「账本」：每日简报、决策备忘录、告警、校准、知识库、检索，全量、日更；
#   英文站 =「作品」：这四页 + 英文原生周报/季报，周更 + 季更，给第一次来的人五分钟看懂。
# 同一份数据、同一套账本；不翻译中文页，也不做双语镜像。完整中文站仍在 /index.html 等。
EN_NAV_ITEMS = [("Home", "/en/index.html", "home"),
                ("10+3 Macro", "/en/macro.html", "macro"),
                ("Track record", "/en/track-record.html", "track-record"),
                ("Methodology", "/en/methodology.html", "methodology")]
EN_SLOGAN = "Judgement on record, settled on schedule."
EN_SLOGAN_SUB = "Read the world first, then write the judgement."
_MONTHS_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _meta_text(s, limit=160):
    """meta 用纯文本：去 HTML 标签、反转义实体、压空白；超长截断到 limit 字（含末尾省略号）。"""
    s = html.unescape(re.sub(r"<[^>]*>", " ", str(s or "")))
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


def page(title, kicker, body, current="", under=None, big=True, tagline=False,
         description=None, urlpath=None, lang="zh-CN", doc_title=None):
    # SEO 基本面（评审 P1-5）：description / urlpath 都可选，老调用点不传照常出页。
    # <title> 加站名后缀（已含 geointel 不重复，大小写不敏感）；description 优先用参数，
    # 缺省时由 title 与 kicker 拼一句纯文本，保证不为空；canonical 只在给了 urlpath
    # （站内路径，同 href() 入参）时输出：宁缺毋滥，不猜页面路径。
    doc_title = doc_title or (title if "geointel" in title.lower() else "%s · geointel" % title)
    auto_desc = "——".join(t for t in (_meta_text(title), _meta_text(kicker)) if t)
    desc = html.escape(_meta_text(description) or _meta_text(auto_desc) or "geointel")
    seo = ('<meta name="description" content="%s">'
           '<meta property="og:title" content="%s">'
           '<meta property="og:description" content="%s">'
           '<meta property="og:type" content="website">') % (desc, html.escape(doc_title), desc)
    if urlpath:
        # href() 已拼好 BASE，这里只补站点源，避免双前缀
        seo += '<link rel="canonical" href="%s">' % html.escape(SITE_ORIGIN + href(urlpath))
    now = datetime.now(timezone.utc)
    en = (lang == "en")
    # 导航收为 6 项：简报仍是首页主体；告警、校准、知识库、方法论移到页脚，原地址照常生成
    if current in ("alerts", "calibration"):
        current = "track-record"
    navs = []
    for label, path, key in (EN_NAV_ITEMS if en else NAV_ITEMS):
        cur = ' aria-current="page"' if key == current else ""
        navs.append('<a href="%s"%s>%s</a>' % (href(path), cur, label))
    en_label = "EN" if not en else "中文"
    en_href = href("/en/") if not en else href("/index.html")
    navs.append('<a class="lang-switch" href="%s">%s</a>' % (en_href, en_label))
    under_html = ""
    if under:
        under_html = '<p class="under">%s</p>' % "".join(
            "<span>%s</span>" % html.escape(str(u)) for u in under)
    tagline_html = ""
    if tagline:
        tagline_html = '<p class="tagline">%s</p>' % html.escape(
            EN_SLOGAN if en else SLOGAN)
        if SLOGAN_SUB:
            tagline_html += '<p class="tagline tagline-sub">%s</p>' % html.escape(
                EN_SLOGAN_SUB if en else SLOGAN_SUB)
    if en:
        foot_html = (
            '<footer class="colophon"><span class="slogan">%s</span>'
            '<span>Based only on collected material</span>'
            '<span class="foot-links"><a href="%s">Methodology</a> · '
            '<a href="%s">Track record</a> · <a href="%s">10+3 Macro</a> · '
            '<a href="%s">中文站</a></span>'
            '<span>%d %s %d %02d:%02d UTC</span></footer>'
            % (html.escape(EN_SLOGAN), href("/en/methodology.html"),
               href("/en/track-record.html"), href("/en/macro.html"),
               href("/index.html"), now.day, _MONTHS_EN[now.month - 1], now.year,
               now.hour, now.minute))
        feed_title = "geointel · updates"
    else:
        foot_html = (
            '<footer class="colophon"><span class="slogan">%s</span>'
            '<span>只基于抓取材料</span>'
            '<span class="foot-links"><a href="%s">方法论</a> · <a href="%s">触发告警</a> · '
            '<a href="%s">概率校准</a> · <a href="%s">知识库</a></span>'
            '<span>%d 月 %d 日 %02d:%02d UTC 更新</span></footer>'
            % (html.escape(SLOGAN), href("/methodology.html"), href("/alerts.html"),
               href("/calibration.html"), href("/kb.html"),
               now.month, now.day, now.hour, now.minute))
        feed_title = "geointel · 更新"

    return (
        '<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="{csp}">'
        '<link rel="alternate" type="application/atom+xml" title="{feed_title}" href="{feed}">'
        '<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns=%27http://www.w3.org/2000/svg%27 viewBox=%270 0 64 64%27%3E%3Ccircle cx=%2730%27 cy=%2734%27 r=%2722%27 fill=%27none%27 stroke=%27%231d1d1b%27 stroke-width=%275%27/%3E%3Cpath d=%27M8 34H52%27 stroke=%27%231d1d1b%27 stroke-width=%275%27/%3E%3Crect x=%2740%27 y=%276%27 width=%2714%27 height=%2714%27 fill=%27%239b2c1f%27/%3E%3C/svg%3E">'
        "<title>{doc_title}</title>{seo}<style>main h2{{margin:1.6em 0 .55em;padding-bottom:.35em;border-bottom:1px solid var(--line,#e5e5e5)}}main h3{{margin:1.1em 0 .35em}}main p{{line-height:1.55;margin:.4em 0}}main li{{line-height:1.5;margin:.2em 0}}ul.items{{list-style:none;padding:0;margin:.4em 0}}ul.items>li{{padding:.15em .75em;border-left:2px solid var(--line,#e2e2e2);margin:.3em 0}}.src{{display:inline-block;font-size:.85em;opacity:.65;margin-left:.2em}}.signal{{border:1px solid var(--line,#ddd);border-left:3px solid var(--accent,#b5651d);border-radius:6px;padding:.5em .9em;margin:.7em 0}}.sig-row{{margin:.3em 0}}.sig-label{{font-size:.82em;font-weight:600;opacity:.7;margin-bottom:.05em}}.sig-val p{{margin:0}}.sig-val ul{{margin:.2em 0 0 1.2em;padding:0}}.sig-val li{{margin:.15em 0}}{css}</style></head><body>"
        '<div class="top"><a class="brand" href="{home}">{mark}</a>'
        "<nav>{nav}</nav></div>"
        '<div class="wrap"><header class="masthead">'
        '<p class="kicker">{kicker}</p>'
        '<h1 class="dateline{q}">{title}</h1>{under}{tagline}</header>'
        '<div class="body">{body}</div>'
        '{foot}</div></body></html>'
    ).format(
        lang=html.escape(lang), title=html.escape(title), css=site_style.CSS, home=href("/index.html"), mark=WORDMARK,
        doc_title=html.escape(doc_title), seo=seo,
        csp=html.escape(csp.policy(body), quote=True), feed=href("/feed.xml"),
        nav="".join(navs), kicker=html.escape(kicker),
        q="" if big else " q", under=under_html, tagline=tagline_html, body=body,
        foot=foot_html, feed_title=html.escape(feed_title),
    )
