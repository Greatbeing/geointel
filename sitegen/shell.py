"""页面壳与 SEO：BASE / href / meta / 整页模板。"""
import html
import os
import re
from datetime import datetime, timezone

from .assets import CSS, SLOGAN, SLOGAN_SUB, WORDMARK

BASE = os.environ.get("GEOINTEL_BASE", "/geointel")

SITE_ORIGIN = "https://greatbeing.github.io"


def href(path):
    return BASE + path


def _meta_text(s, limit=160):
    """meta 用纯文本：去 HTML 标签、反转义实体、压空白；超长截断到 limit 字（含末尾省略号）。"""
    s = html.unescape(re.sub(r"<[^>]*>", " ", str(s or "")))
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


def page(title, kicker, body, current="", under=None, big=True, tagline=False,
         description=None, urlpath=None, lang="zh-CN"):
    # SEO 基本面（评审 P1-5）：description / urlpath 都可选，老调用点不传照常出页。
    # <title> 加站名后缀（已含 geointel 不重复，大小写不敏感）；description 优先用参数，
    # 缺省时由 title 与 kicker 拼一句纯文本，保证不为空；canonical 只在给了 urlpath
    # （站内路径，同 href() 入参）时输出：宁缺毋滥，不猜页面路径。
    doc_title = title if "geointel" in title.lower() else "%s · geointel" % title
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
    # 导航收为 6 项：简报仍是首页主体；告警、校准、知识库、方法论移到页脚，原地址照常生成
    nav_links = [("简报", "/index.html", "digest"),
                 ("区域宏观研究", "/macro.html", "macro"),
                 ("主线", "/pillars.html", "pillars"),
                 ("决策备忘录", "/decisions.html", "decisions"),
                 ("战绩", "/track-record.html", "track-record"),
                 ("检索", "/search.html", "search")]
    if current in ("alerts", "calibration"):
        current = "track-record"
    navs = []
    for label, path, key in nav_links:
        cur = ' aria-current="page"' if key == current else ""
        navs.append('<a href="%s"%s>%s</a>' % (href(path), cur, label))
    en_label = "EN" if lang != "en" else "中文"
    en_href = href("/en/") if lang != "en" else href("/index.html")
    navs.append('<a class="lang-switch" href="%s">%s</a>' % (en_href, en_label))
    under_html = ""
    if under:
        under_html = '<p class="under">%s</p>' % "".join(
            "<span>%s</span>" % html.escape(str(u)) for u in under)
    tagline_html = ""
    if tagline:
        tagline_html = '<p class="tagline">%s</p>' % html.escape(SLOGAN)
        if SLOGAN_SUB:
            tagline_html += '<p class="tagline tagline-sub">%s</p>' % html.escape(SLOGAN_SUB)

    return (
        '<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns=%27http://www.w3.org/2000/svg%27 viewBox=%270 0 64 64%27%3E%3Ccircle cx=%2730%27 cy=%2734%27 r=%2722%27 fill=%27none%27 stroke=%27%231d1d1b%27 stroke-width=%275%27/%3E%3Cpath d=%27M8 34H52%27 stroke=%27%231d1d1b%27 stroke-width=%275%27/%3E%3Crect x=%2740%27 y=%276%27 width=%2714%27 height=%2714%27 fill=%27%239b2c1f%27/%3E%3C/svg%3E">'
        "<title>{doc_title}</title>{seo}<style>main h2{{margin:1.6em 0 .55em;padding-bottom:.35em;border-bottom:1px solid var(--line,#e5e5e5)}}main h3{{margin:1.1em 0 .35em}}main p{{line-height:1.55;margin:.4em 0}}main li{{line-height:1.5;margin:.2em 0}}ul.items{{list-style:none;padding:0;margin:.4em 0}}ul.items>li{{padding:.15em .75em;border-left:2px solid var(--line,#e2e2e2);margin:.3em 0}}.src{{display:inline-block;font-size:.85em;opacity:.65;margin-left:.2em}}.signal{{border:1px solid var(--line,#ddd);border-left:3px solid var(--accent,#b5651d);border-radius:6px;padding:.5em .9em;margin:.7em 0}}.sig-row{{margin:.3em 0}}.sig-label{{font-size:.82em;font-weight:600;opacity:.7;margin-bottom:.05em}}.sig-val p{{margin:0}}.sig-val ul{{margin:.2em 0 0 1.2em;padding:0}}.sig-val li{{margin:.15em 0}}{css}</style></head><body>"
        '<div class="top"><a class="brand" href="{home}">{mark}</a>'
        "<nav>{nav}</nav></div>"
        '<div class="wrap"><header class="masthead">'
        '<p class="kicker">{kicker}</p>'
        '<h1 class="dateline{q}">{title}</h1>{under}{tagline}</header>'
        '<div class="body">{body}</div>'
        '<footer class="colophon"><span class="slogan">{slogan}</span>'
        "<span>只基于抓取材料</span>"
        '<span class="foot-links"><a href="{method}">方法论</a> · <a href="{alerts}">触发告警</a> · '
        '<a href="{calib}">概率校准</a> · <a href="{kbh}">知识库</a></span>'
        "<span>{updated} 更新</span></footer></div></body></html>"
    ).format(
        lang=html.escape(lang), title=html.escape(title), css=CSS, home=href("/index.html"), mark=WORDMARK,
        doc_title=html.escape(doc_title), seo=seo,
        method=href("/methodology.html"), alerts=href("/alerts.html"),
        calib=href("/calibration.html"), kbh=href("/kb.html"),
        nav="".join(navs), kicker=html.escape(kicker),
        q="" if big else " q", under=under_html, tagline=tagline_html, body=body,
        slogan=html.escape(SLOGAN),
        updated="%d 月 %d 日 %02d:%02d UTC" % (now.month, now.day, now.hour, now.minute),
    )


