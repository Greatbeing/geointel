"""通用工具：日期 / JSON / HTML / 文本清洗 / 哈希。

v1 里这些函数在 collect.py / store.py / render.py / decide.py / memo.py
各写一遍（parse_date、load_json、clean、slugify…），v2 统一收口。
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import unicodedata
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def utcnow() -> datetime:
    return datetime.now(UTC)


def parse_date_opt(value: str | None) -> datetime | None:
    """严格解析日期：解析不出来返回 None，**不回落到今天**。

    为什么需要这个：`parse_date(v, None)` 看起来像「失败就返回 None」，
    实际上 `default or utcnow()` 会把 None 当成假值继续回落到现在——
    于是一条日期脏的数据会被按「刚刚发布」处理，几个月前的旧闻能顶到简报最前面。
    凡是「解析不出来要区别对待」的场合都必须用这个函数。
    """
    if not value:
        return None
    v = str(value).strip()
    if not v:
        return None
    try:
        dt = parsedate_to_datetime(v)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC)
    except (TypeError, ValueError):
        pass
    iso_v = v.replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d", "%Y年%m月%d日"):
        try:
            dt = datetime.fromisoformat(iso_v) if fmt is None else datetime.strptime(v, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            return dt.astimezone(UTC)
        except ValueError:
            continue
    return None


def parse_date(value: str | None, default: datetime | None = None) -> datetime:
    """RFC822 / ISO8601 / 中文日期全兼容（v1 collect.parse_date 增强版）。

    注意：解析失败会回落到 default，再不行回落到「现在」。需要区分「解析失败」
    的场合请用 parse_date_opt。
    """
    if not value:
        return default or utcnow()
    return parse_date_opt(value) or default or utcnow()


def iso_date(dt: datetime | date) -> str:
    return dt.strftime("%Y-%m-%d")


_CN_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")


def cn_date(value: str | datetime | date) -> str:
    """`2026-12-14` → `2026 年 12 月 14 日`（v1 render.cn_date 语义，含空格）。

    无法解析时原样返回，绝不抛异常——渲染不能因为一个坏日期整页失败。
    """
    if isinstance(value, (datetime, date)):
        return f"{value.year} 年 {value.month} 月 {value.day} 日"
    raw = str(value or "").strip()
    m = _CN_DATE_RE.match(raw)
    if not m:
        return raw
    y, mo, d = m.groups()
    return f"{int(y)} 年 {int(mo)} 月 {int(d)} 日"


def relative_day(value: str, base: datetime | None = None) -> str:
    """人类可读的相对时间：今天 / 昨天 / 3 天前（首页与列表用）。"""
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return ""
    days = ((base or utcnow()).date() - dt.date()).days
    if days <= 0:
        return "今天"
    if days == 1:
        return "昨天"
    if days < 30:
        return f"{days} 天前"
    return cn_date(dt)


def days_ago(days: int, base: datetime | None = None) -> datetime:
    return (base or utcnow()) - timedelta(days=days)


def strip_tags(text: str) -> str:
    return _WS_RE.sub(" ", _TAG_RE.sub(" ", html.unescape(text or ""))).strip()


def clean(text: str, limit: int = 700) -> str:
    """去标签 + 归一化 + 截断到句读边界（v1 render.clean 语义保留）。"""
    t = strip_tags(text)
    if len(t) <= limit:
        return t
    cut = t[:limit]
    for sep in ("。", "；", "！", "？", ". ", "; ", "! ", "? "):
        idx = cut.rfind(sep)
        if idx > limit * 0.5:
            return cut[: idx + len(sep)].strip()
    return cut.rstrip() + "…"


_CJK_SLUG_RE = re.compile(r"[^0-9a-zA-Z\u4e00-\u9fff]+")


def slugify_cjk(text: str, limit: int = 60) -> str:
    """保留中日韩字符的 slug（v1 kb.slugify 语义）。

    词条标题多为中文，用 ASCII-only 的 slugify 会退化成哈希，URL 与文件名都失去可读性。
    """
    s = _CJK_SLUG_RE.sub("-", (text or "").strip().lower()).strip("-")
    return (s[:limit].rstrip("-")) or sha1(text)[:10]


def slugify(text: str, limit: int = 60) -> str:
    norm = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    s = _SLUG_RE.sub("-", norm.lower()).strip("-")
    return (s[:limit].rstrip("-")) or hashlib.sha1((text or "").encode()).hexdigest()[:10]


def sha1(text: str) -> str:
    return hashlib.sha1((text or "").encode("utf-8")).hexdigest()


def escape(text: str | None) -> str:
    """HTML 转义（v2 统一出口，防 XSS）。"""
    return html.escape(text or "", quote=True)


def load_json(path: str | Path, default: Any = None) -> Any:
    p = Path(path)
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return default


def dump_json(path: str | Path, data: Any, indent: int = 2) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=indent, default=str), encoding="utf-8"
    )
    tmp.replace(p)  # 原子写，避免半截文件


def extract_json(text: str) -> Any:
    """从模型输出里抠 JSON（v1 llm.extract_json 增强：容忍 markdown fence / 尾逗号）。"""
    t = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(.+?)```", t, re.S)
    if fence:
        t = fence.group(1).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    # 括号配对扫描
    for op, cl in (("{", "}"), ("[", "]")):
        start = t.find(op)
        if start < 0:
            continue
        depth = 0
        for i in range(start, len(t)):
            if t[i] == op:
                depth += 1
            elif t[i] == cl:
                depth -= 1
                if depth == 0:
                    chunk = t[start : i + 1]
                    try:
                        return json.loads(chunk)
                    except json.JSONDecodeError:
                        chunk2 = re.sub(r",\s*([}\]])", r"\1", chunk)
                        try:
                            return json.loads(chunk2)
                        except json.JSONDecodeError:
                            break
    return None


def pct(n: float, digits: int = 0) -> str:
    return f"{n:.{digits}f}%"


def truncate_words(text: str, words: int = 40) -> str:
    parts = (text or "").split()
    return " ".join(parts[:words]) + ("…" if len(parts) > words else "")


def chunked(seq: list[Any], size: int) -> list[list[Any]]:
    return [seq[i : i + size] for i in range(0, len(seq), size)]
