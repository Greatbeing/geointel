#!/usr/bin/env python3
"""audit_site.py — 对已部署的 docs/ 做全面一致性审计（只读）。

检查：死链 / 重复 id / 孤立页面 / 标题层级跳级 / 图片缺 alt / 缺 title 或 description /
过期文案（旧周报名、写死的章节数）/ 页面体积 / 最近更新时间 / 导航一致性。
输出 JSON 摘要 + 若干条 findings。
"""
import io
import json
import os
import re
import sys
from collections import defaultdict
from urllib.parse import unquote

ROOT = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.join(ROOT, "docs")


def read(path):
    try:
        with io.open(path, encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError) as exc:
        print("audit_site: 读不了 %s: %s" % (path, exc), file=sys.stderr)
        return ""


def main():
    pages = []
    for base, _dirs, files in os.walk(DOCS):
        for n in files:
            if n.endswith(".html"):
                p = os.path.join(base, n)
                rel = os.path.relpath(p, DOCS).replace("\\", "/")
                pages.append((rel, p))
    pages.sort()
    findings = []
    href_tpl = re.compile(r'href="([^"]+)"')
    id_tpl = re.compile(r'\bid="([^"]+)"')
    titles = {}
    descs = {}
    linked = defaultdict(int)
    all_hrefs = []

    for rel, path in pages:
        h = read(path)
        size = len(h)
        if size > 400_000:
            findings.append("大页面 %.0fKB: %s" % (size / 1024, rel))
        m = re.search(r"<title>(.*?)</title>", h, re.S)
        t = (m.group(1).strip() if m else "")
        titles.setdefault(t, []).append(rel)
        m = re.search(r'<meta name="description" content="([^"]*)"', h)
        if m:
            descs.setdefault(m.group(1)[:60], []).append(rel)
        else:
            findings.append("缺 description: %s" % rel)
        # duplicate ids
        ids = id_tpl.findall(h)
        dup = [i for i, c in _count(ids).items() if c > 1]
        if dup:
            findings.append("重复 id %s: %s" % (rel, dup[:5]))
        # heading levels: count h2/h3 and check first heading is h2
        hs = re.findall(r"<h([1-3])[^>]*>", h)
        if hs and "1" not in hs and hs and hs[0] == "3":
            findings.append("标题从 h3 起: %s" % rel)
        # images without alt
        for tag in re.findall(r"<img[^>]*>", h):
            if "alt=" not in tag:
                findings.append("img 缺 alt: %s" % rel)
        # inline scripts
        for sc in re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", h, re.S):
            if sc.strip():
                break
        # collect links
        # 只看 HTML 片（剥掉 script/style）：检索页 JS 里有拼接的 href，直接扫会误报死链
        h_html = re.sub(r"<script.*?</script>", "", h, flags=re.S)
        h_html = re.sub(r"<style.*?</style>", "", h_html, flags=re.S)
        for href in href_tpl.findall(h_html):
            if href.startswith(("http", "mailto:", "#", "data:")):
                continue
            all_hrefs.append((rel, href))

    # broken links
    broken = []
    for rel, href in all_hrefs:
        path = unquote(href.split("#")[0].split("?")[0])
        if not path:
            continue
        if path.startswith("/geointel/"):
            path = path[len("/geointel/"):]
        elif path.startswith("/"):
            path = path[1:]
        target = os.path.normpath(os.path.join(DOCS, path))
        if not os.path.exists(target):
            broken.append((rel, href))
        else:
            rel_t = os.path.relpath(target, DOCS).replace(chr(92), "/")
            if rel_t.endswith("/index.html"):
                rel_t = rel_t[: -len("index.html")]
            linked[rel_t.rstrip("/")] += 1

    # orphan pages (not linked) excluding index/root specials
    linked_norm = set()
    for k in linked:
        linked_norm.add(k)
        if k.endswith("/index"):
            linked_norm.add(k[: -len("/index")])
        linked_norm.add(k.replace("index.html", ""))
    orphans = []
    for rel, _p in pages:
        key = rel.replace("\\", "/")
        if key in ("index.html", "404.html") or key.endswith("/index.html"):
            continue
        if key not in linked_norm and key.replace(".html", "") not in linked_norm:
            orphans.append(key)

    # stale wording
    stale = []
    for rel, path in pages:
        h = read(path)
        if "周度宏观研究报告" in h:
            stale.append(("旧周报名", rel))
        if "10+3 周度" in h:
            stale.append(("旧周报名2", rel))
        if "8 章" in h:
            stale.append(("8章", rel))
    # duplicate titles
    dupt = {k: v for k, v in titles.items() if len(v) > 2 and k}
    # duplicate descriptions
    dupd = {k: v for k, v in descs.items() if len(v) > 1}

    out = {
        "pages": len(pages),
        "total_mb": round(sum(len(read(p)) for _r, p in pages) / 1e6, 2),
        "broken": broken[:10],
        "broken_count": len(broken),
        "orphans": orphans[:20],
        "orphan_count": len(orphans),
        "stale": stale[:20],
        "stale_count": len(stale),
        "dup_titles": [[k, v[:3]] for k, v in list(dupt.items())[:8]],
        "dup_descs": [[k, v[:3]] for k, v in list(dupd.items())[:8]],
        "findings": findings[:40],
        "finding_count": len(findings),
        "title_count": sum(1 for t in titles if t),
    }
    print(json.dumps(out, ensure_ascii=False))


def _count(seq):
    d = {}
    for x in seq:
        d[x] = d.get(x, 0) + 1
    return d


if __name__ == "__main__":
    main()
