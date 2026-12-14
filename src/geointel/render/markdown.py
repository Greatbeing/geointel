"""轻量 Markdown 渲染（零依赖，安全优先）。

解析在原始文本上做，转义在每个输出点做——这样 `>` `|` `#` 等 markdown 语法
不会被提前破坏，同时任何原始 HTML 都会被转义（防 XSS）。

支持：标题 / 段落 / 列表 / 引用 / 代码块 / 行内代码 / 粗斜体 / 链接 / 表格 / 分隔线。
"""

from __future__ import annotations

import re

from geointel.core.utils import escape

_SAFE_LINK = re.compile(r"^(https?://|/|#|mailto:)", re.I)
_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_CODE_SENTINEL = "\x00{}\x00"


def _inline(raw: str) -> str:
    """行内元素：先抠出行内代码（原样转义），其余整体转义后再上标记。"""
    codes: list[str] = []

    def stash(m: re.Match[str]) -> str:
        codes.append(m.group(1))
        return _CODE_SENTINEL.format(len(codes) - 1)

    text = re.sub(r"`([^`]+)`", stash, raw)
    text = escape(text)

    def link(m: re.Match[str]) -> str:
        href, label = m.group(2), m.group(1)
        href = href.replace("&amp;", "&")
        if not _SAFE_LINK.match(href):
            return label  # javascript:/data: 等一律降级为纯文本
        return f'<a href="{escape(href)}" rel="noopener noreferrer">{label}</a>'

    text = _LINK_RE.sub(link, text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", text)
    for i, code in enumerate(codes):
        text = text.replace(_CODE_SENTINEL.format(i), f"<code>{escape(code)}</code>")
    return text


def render(md_text: str) -> str:
    """Markdown → HTML 片段。原始 HTML 一律转义。"""
    lines = (md_text or "").split("\n")
    out: list[str] = []
    i = 0
    in_list = in_quote = False

    def close_blocks() -> None:
        nonlocal in_list, in_quote
        if in_list:
            out.append("</ul>")
            in_list = False
        if in_quote:
            out.append("</blockquote>")
            in_quote = False

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        # 代码块
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            buf: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            cls = f' class="lang-{escape(lang)}"' if lang else ""
            body = escape("\n".join(buf))
            out.append(f"<pre><code{cls}>{body}</code></pre>")
            continue

        if not stripped:
            close_blocks()
            i += 1
            continue

        # 表格（表头 + 分隔行）
        if (
            "|" in stripped
            and i + 1 < len(lines)
            and re.match(r"^\s*\|?[\s:|-]+\|[\s:|-]*$", lines[i + 1])
        ):
            header = [c.strip() for c in stripped.strip("|").split("|")]
            rows: list[list[str]] = []
            i += 2
            while i < len(lines) and "|" in lines[i]:
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            th = "".join(f"<th>{_inline(c)}</th>" for c in header)
            body = "".join(
                "<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>" for r in rows
            )
            out.append(f"<table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>")
            continue

        m = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if m:
            close_blocks()
            level = len(m.group(1))
            out.append(f"<h{level}>{_inline(m.group(2))}</h{level}>")
            i += 1
            continue

        if re.match(r"^(-{3,}|\*{3,}|_{3,})$", stripped):
            close_blocks()
            out.append("<hr>")
            i += 1
            continue

        if stripped.startswith(">"):
            if not in_quote:
                close_blocks()
                out.append("<blockquote>")
                in_quote = True
            out.append(f"<p>{_inline(stripped.lstrip('>').strip())}</p>")
            i += 1
            continue

        m = re.match(r"^[-*+]\s+(.*)$", stripped) or re.match(r"^\d+[.)]\s+(.*)$", stripped)
        if m:
            if not in_list:
                close_blocks()
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{_inline(m.group(1))}</li>")
            i += 1
            continue

        close_blocks()
        out.append(f"<p>{_inline(stripped)}</p>")
        i += 1

    close_blocks()
    return "\n".join(out)
