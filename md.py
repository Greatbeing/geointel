"""md.py — 极简 markdown 渲染（零依赖，纯函数）。

只覆盖本仓库真正用到的语法：标题、粗斜体、行内代码、链接、列表、引用、
表格、围栏代码块。转义策略是「先全文 html.escape，再回填受控标签」——
这是 v1 就有的正确做法，也是它能安全渲染抓来的第三方文本的原因。
"""
import html
import re

SRC_RE = re.compile(r"（([^（）]*(?:\d{4}-\d{2}-\d{2}|[A-Za-z]{2,})[^（）]*)）\s*$")


def inline(s):
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<a href="\2" rel="nofollow">\1</a>', s)
    s = re.sub(r"(?<![\"=>])(https?://[^\s<）)]+)", r'<a href="\1" rel="nofollow">\1</a>', s)
    # 句末出处（来源、日期）压小压淡，让正文先被读到
    s = SRC_RE.sub(lambda m: '<span class="src">（%s）</span>' % m.group(1), s)
    return s


def _slugify(text):
    """标题 → 锚点 id：中文保留（URL 里会被编码），去掉标点与空白。"""
    t = re.sub(r"\*\*|__|`|\[|\]|\(|\)", "", text or "")
    t = re.sub(r"[^\w\u4e00-\u9fff-]+", "-", t.strip())
    return t.strip("-")[:60].lower()


def md2html(text, demote=False, preserve_alert_links=False):
    """极简 markdown -> html。demote=True 时 h2 降为 h3（告警页用）。"""
    saved_links = []
    if preserve_alert_links:
        # 只保留 clean_alert 自己生成的白名单 <a href title> 译文链接；
        # 其他原始 HTML 仍全部转义，避免把告警原文当标记执行。
        def _save_link(m):
            saved_links.append(m.group(0))
            return "\nALERTLINKTOKEN%d\n" % (len(saved_links) - 1)
        text = re.sub(r'<a href="https?://[^"\s]+" title="[^"]*">[^<]*</a>',
                      _save_link, text)
    text = html.escape(text)
    lines, pre, in_code, code = [], [], False, []
    used = {}
    for line in text.split("\n"):
        if line.strip().startswith("```"):
            if in_code:
                pre.append("<pre><code>" + "\n".join(code) + "</code></pre>")
                code, in_code = [], False
            else:
                in_code = True
            continue
        if in_code:
            code.append(line)
            continue
        lines.append(line)
    if in_code:
        pre.append("<pre><code>" + "\n".join(code) + "</code></pre>")

    body, buf, list_mode = [], [], None

    def flush():
        nonlocal buf
        if buf:
            if len(buf) > 1:
                body.append('<ul class="items">' + "".join("<li>%s</li>" % inline(b) for b in buf) + "</ul>")
            else:
                body.append("<p>" + inline(buf[0]) + "</p>")
            buf = []

    def close_list():
        nonlocal list_mode
        if list_mode:
            body.append("</%s>" % list_mode)
            list_mode = None

    i = 0
    while i < len(lines):
        s = lines[i].strip()

        if s.startswith("|") and i + 1 < len(lines) and \
                re.match(r"^\|[\s:|-]+\|$", lines[i + 1].strip()):
            flush()
            close_list()
            cells = [c.strip() for c in s.strip("|").split("|")]
            rows, j = [], i + 2
            while j < len(lines) and lines[j].strip().startswith("|"):
                rows.append([c.strip() for c in lines[j].strip().strip("|").split("|")])
                j += 1
            pct_col = next((k for k, c in enumerate(cells)
                            if "概率" in c or "probability" in c.lower()), None)
            tbl = ["<table><thead><tr>"]
            tbl += ["<th>%s</th>" % inline(c) for c in cells]
            tbl.append("</tr></thead><tbody>")
            for r in rows:
                tds = []
                for k, c in enumerate(r):
                    num = re.search(r"(\d{1,3})", c) if k == pct_col else None
                    if num:
                        tds.append('<td class="pct-cell">%s<span class="pct-bar" '
                                   'style="--p:%s"></span></td>' % (inline(c), num.group(1)))
                    else:
                        tds.append("<td>%s</td>" % inline(c))
                tbl.append("<tr>" + "".join(tds) + "</tr>")
            tbl.append("</tbody></table>")
            body.append("".join(tbl))
            i = j
            continue

        _sig = re.match(r"^(现象|为什么值得跟踪|下一步看什么可观测指标|下一步看什么)[：:]\s*(.*)$", s)
        if _sig:
            flush()
            close_list()
            rows = []
            while i < len(lines):
                mm = re.match(r"^(现象|为什么值得跟踪|下一步看什么可观测指标|下一步看什么)[：:]\s*(.*)$", lines[i].strip())
                if not mm:
                    break
                lab, val = mm.group(1), mm.group(2).strip()
                if lab.startswith("下一步"):
                    parts = [x.strip() for x in re.split(r"[；;]", val) if x.strip()]
                    if len(parts) > 1:
                        val_html = "<ul>" + "".join("<li>%s</li>" % inline(x) for x in parts) + "</ul>"
                    else:
                        val_html = "<p>%s</p>" % inline(val)
                    lab = "下一步看什么"
                else:
                    val_html = "<p>%s</p>" % inline(val)
                rows.append('<div class="sig-row"><div class="sig-label">%s</div><div class="sig-val">%s</div></div>' % (lab, val_html))
                i += 1
            body.append('<div class="signal">' + "".join(rows) + "</div>")
            continue

        if not s:
            flush()
            # 空行后若下一条仍是同类列表项，保持列表打开：模型常写「1. …\n\n2. …」，
            # 旧逻辑每个空行都 close_list()，导致每条各起一个 <ol>、CSS counter 全变 01。
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            nxt = lines[j].strip() if j < len(lines) else ""
            keep_ol = list_mode == "ol" and bool(re.match(r"^\d+[.)]\s+", nxt))
            keep_ul = list_mode == "ul" and bool(re.match(r"^[-*]\s+", nxt))
            if not (keep_ol or keep_ul):
                close_list()
            i += 1
            continue

        m = re.match(r"^(#{1,4})\s+(.*)$", s)
        if m:
            flush()
            close_list()
            level = len(m.group(1))
            if level == 1:
                i += 1
                continue
            # 标题带 id：长报告（季报 6 万字）需要章节锚点才能跳转与引用。
            # id 由标题文字生成，重复时追加序号，避免同页多个同名标题撞车。
            hid = _slugify(m.group(2))
            if hid:
                used[hid] = used.get(hid, 0) + 1
                if used[hid] > 1:
                    hid = "%s-%d" % (hid, used[hid])
                hid = ' id="%s"' % hid
            else:
                hid = ""
            if level == 2 and not demote:
                body.append("<h2%s>%s</h2>" % (hid, inline(m.group(2))))
            else:
                body.append("<h3%s>%s</h3>" % (hid, inline(m.group(2))))
            i += 1
            continue

        m = re.match(r"^[-*]\s+(.*)$", s)
        if m:
            flush()
            if list_mode != "ul":
                close_list()
                body.append("<ul>")
                list_mode = "ul"
            body.append("<li>%s</li>" % inline(m.group(1).strip()))
            i += 1
            continue

        m = re.match(r"^\d+[.)]\s+(.*)$", s)
        if m:
            flush()
            if list_mode != "ol":
                close_list()
                body.append("<ol>")
                list_mode = "ol"
            body.append("<li>%s</li>" % inline(m.group(1)))
            i += 1
            continue

        if s in ("---", "***", "___"):
            flush()
            close_list()
            body.append("<hr>")
            i += 1
            continue

        if s.startswith("&gt;"):
            flush()
            close_list()
            quote = [s[4:].strip()]
            j = i + 1
            while j < len(lines) and lines[j].strip().startswith("&gt;"):
                quote.append(lines[j].strip()[4:].strip())
                j += 1
            body.append("<blockquote><p>%s</p></blockquote>" % inline(" ".join(quote)))
            i = j
            continue

        buf.append(s)
        i += 1

    flush()
    close_list()
    rendered = "".join(pre + body)
    if preserve_alert_links:
        for i, link in enumerate(saved_links):
            rendered = rendered.replace("ALERTLINKTOKEN%d" % i, link)
    return rendered
