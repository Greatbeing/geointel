"""feeds.py — 订阅与发现：Atom feed、sitemap.xml、robots.txt。

为什么补这个：站点有 423 页、每天更新，却**没有 feed、没有 sitemap、没有 robots**
（2026-12-16 实测三者都是 404）。读者只能每天手动来翻；搜索引擎也只能自己发现页面。
对一个「判断留痕」的公开站点来说，这是最低成本的曝光与订阅入口。

全部是纯函数（字符串进、字符串出），不碰文件系统——方便测试。
时间字段用 UTC 的 RFC 3339 形式（Atom 要求）。
"""
from __future__ import annotations

from xml.sax.saxutils import escape

ATOM_NS = "http://www.w3.org/2005/Atom"


def _attr(text):
    """XML 属性转义（比 escape 多处理引号）。"""
    return escape(str(text), {'"': "&quot;", "'": "&apos;"})


def _rfc3339(value, fallback="1970-01-01T00:00:00Z"):
    """把 ''/None/不完整日期补成 RFC 3339 UTC 字符串。"""
    v = (value or "").strip()
    if not v:
        return fallback
    if len(v) == 10:            # YYYY-MM-DD
        return v + "T00:00:00Z"
    if v.endswith("Z") or "+" in v[10:]:
        return v
    return v + "Z"


def atom(entries, *, feed_url, site_url, title, subtitle="", updated=None):
    """生成 Atom 1.0 feed。

    entries: [{title, link, updated, summary?}]，调用方按想要的顺序给。
    feed 的 <updated> 取 entries 里最新的时间（没有就用参数/纪元）。
    """
    dates = [e.get("updated") for e in entries if e.get("updated")]
    stamp = _rfc3339(updated or (max(dates) if dates else None))
    parts = ['<?xml version="1.0" encoding="utf-8"?>',
             '<feed xmlns="%s">' % ATOM_NS,
             "  <title>%s</title>" % escape(str(title)),
             "  <subtitle>%s</subtitle>" % escape(str(subtitle)),
             '  <link rel="self" type="application/atom+xml" href="%s"/>' % _attr(feed_url),
             '  <link rel="alternate" type="text/html" href="%s"/>' % _attr(site_url),
             "  <id>%s</id>" % escape(str(feed_url)),
             "  <updated>%s</updated>" % stamp,
             '  <author><name>geointel</name></author>']
    for e in entries:
        link = str(e.get("link") or "")
        parts += ["  <entry>",
                  "    <title>%s</title>" % escape(str(e.get("title") or "")),
                  '    <link rel="alternate" type="text/html" href="%s"/>' % _attr(link),
                  "    <id>%s</id>" % escape(link or ("urn:geointel:" + str(e.get("title") or ""))),
                  "    <updated>%s</updated>" % _rfc3339(e.get("updated")),
                  "  </entry>"]
    parts.append("</feed>")
    return "\n".join(parts) + "\n"


def sitemap(urls, *, lastmod=None):
    """urls: [(绝对 URL, 可选 YYYY-MM-DD)] 或 [绝对 URL]。"""
    parts = ['<?xml version="1.0" encoding="utf-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for item in urls:
        if isinstance(item, (tuple, list)):
            loc, mod = item[0], (item[1] if len(item) > 1 else None)
        else:
            loc, mod = item, None
        parts.append("  <url>")
        parts.append("    <loc>%s</loc>" % escape(str(loc)))
        if mod:
            parts.append("    <lastmod>%s</lastmod>" % escape(str(mod)[:10]))
        parts.append("  </url>")
    parts.append("</urlset>")
    return "\n".join(parts) + "\n"


def robots(sitemap_url):
    return "User-agent: *\nAllow: /\nSitemap: %s\n" % sitemap_url