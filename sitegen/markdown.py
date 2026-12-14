"""极简 Markdown -> HTML 与正文清洗（无第三方依赖）。"""
import html
import re
from datetime import datetime

def inline(s):
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<a href="\2" rel="nofollow">\1</a>', s)
    s = re.sub(r"(?<![\"=>])(https?://[^\s<）)]+)", r'<a href="\1" rel="nofollow">\1</a>', s)
    # 句末出处（来源、日期）压小压淡，让正文先被读到
    s = SRC_RE.sub(lambda m: '<span class="src">（%s）</span>' % m.group(1), s)
    return s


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
            pct_col = next((k for k, c in enumerate(cells) if "概率" in c), None)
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
            if level == 2 and not demote:
                body.append("<h2>%s</h2>" % inline(m.group(2)))
            else:
                body.append("<h3>%s</h3>" % inline(m.group(2)))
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


def frontmatter(path):
    with open(path, encoding="utf-8") as _f:
        raw = _f.read()
    m = re.match(r"^---\n(.*?)\n---\n", raw, flags=re.S)
    meta, body = {}, raw
    if m:
        for line in m.group(1).split("\n"):
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
        body = raw[m.end():]
    return meta, body


def strip_lede(body):
    """去掉正文开头的 h1、紧随的加粗日期行和分隔线——刊头已经承担了这些信息。"""
    lines = body.split("\n")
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


OPS_LINE = re.compile(r"^(源状态|抓取状态|统计窗口|覆盖率)\s*[:：]")
FENCE_RE = re.compile(r"```[a-zA-Z]*\s*\n(.*?)```", re.S)
SRC_RE = re.compile(r"（([^（）]*(?:\d{4}-\d{2}-\d{2}|[A-Za-z]{2,})[^（）]*)）\s*$")


def strip_ops(text):
    """删掉生成流程留在正文里的运维行（源状态、抓取条数等），读者不需要。"""
    return "\n".join(l for l in text.split("\n") if not OPS_LINE.match(l.strip()))


def strip_data_blocks(text):
    """备忘录末尾常带一段 JSON（情景/触发条件的机读版），页面上已有正文化表达，不再重复展示。"""
    def drop(m):
        body = m.group(1).strip()
        return "\n" if body.startswith("{") or body.startswith("[") else m.group(0)
    return FENCE_RE.sub(drop, text)


def cn_date(day):
    try:
        d = datetime.strptime(day, "%Y-%m-%d")
        return "%d 年 %d 月 %d 日" % (d.year, d.month, d.day)
    except ValueError:
        return day


# canonical 用的站点源：只写域名；路径前缀 BASE 统一由 href() 拼，这里别再带 /geointel
