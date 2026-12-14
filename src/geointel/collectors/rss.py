"""采集器：Source 协议 + 异步抓取 + ETag 增量 + 重试/死信。

v1 collect.py 问题：线程池 + 每源无 ETag + 失败无重试队列。
v2：
- SourceProtocol 可插拔（RSS/Atom/官方 JSON/市场 API）
- asyncio + 连接池（httpx 可选；无 httpx 时退回线程池 urllib，保持零依赖）
- 条件请求（If-None-Match）→ 304 直接跳过
- 指数退避重试 → 3 次失败进 dead_letters
- SSRF 防护：scheme 白名单 + 私网段拦截
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import urllib.request
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from geointel.core.config import Settings
from geointel.core.errors import CollectError
from geointel.core.models import Item
from geointel.core.store import Store, canonical_id, iso, now_utc
from geointel.core.utils import parse_date_opt, strip_tags
from geointel.observability.logging import get_logger

log = get_logger("collect")

ALLOWED_SCHEMES = {"http", "https"}
MAX_BODY_BYTES = 8 * 1024 * 1024


# ---------------------------------------------------------------- 安全
def _is_private_host(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return True  # 解析不了，按不安全处理
    for info in infos:
        ip = info[4][0]
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            return True
        if (
            addr.is_private
            or addr.is_loopback
            or addr.is_link_local
            or addr.is_reserved
            or addr.is_multicast
        ):
            return True
    return False


def assert_safe_url(url: str, allow_private: bool = False) -> None:
    """SSRF 防护：v1 无此检查，任何 URL 都直接 urlopen。"""
    parsed = urlparse(url)
    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        raise CollectError(url, f"scheme not allowed: {parsed.scheme}")
    if not parsed.hostname:
        raise CollectError(url, "missing host")
    if not allow_private and _is_private_host(parsed.hostname):
        raise CollectError(url, "private/reserved address blocked (SSRF guard)")


# ---------------------------------------------------------------- 源定义
@dataclass
class Source:
    name: str
    url: str
    kind: str = "rss"  # rss | atom | json | market
    region: str = ""
    category: str = ""
    weight: float = 1.0
    parser: str = ""  # 自定义解析器名（json 源用）
    allow_private: bool = False

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Source:
        return cls(
            name=str(d.get("name") or d.get("source") or ""),
            url=str(d.get("url") or d.get("feed") or ""),
            kind=str(d.get("kind") or "rss"),
            region=str(d.get("region") or ""),
            category=str(d.get("category") or ""),
            weight=float(d.get("weight") or 1.0),
            parser=str(d.get("parser") or ""),
            allow_private=bool(d.get("allow_private", False)),
        )


def load_sources(path: str) -> list[Source]:
    from geointel.core.utils import load_json

    raw = load_json(path, default=[]) or []
    if isinstance(raw, dict):
        raw = raw.get("sources", [])
    out: list[Source] = []
    seen: dict[str, str] = {}
    for d in raw:
        if not isinstance(d, dict) or not d.get("url"):
            continue
        s = Source.from_dict(d)
        if not s.name:
            s.name = urlparse(s.url).hostname or s.url
        # watermark 表以源名为主键：两个源重名会共用 ETag 与连续失败计数，
        # 其中一个从此静默不再更新。宁可在加载期报错，也别让它悄悄坏掉。
        if s.name in seen and seen[s.name] != s.url:
            raise ValueError(
                f"sources.json 里源名 {s.name!r} 重复（{seen[s.name]} 与 {s.url}）："
                "源名是采集水位的唯一键，必须唯一"
            )
        seen[s.name] = s.url
        out.append(s)
    return out


# ---------------------------------------------------------------- 解析
def parse_feed(xml_text: str) -> list[dict[str, str]]:
    """RSS 2.0 / Atom 通用解析（stdlib xml.etree）。"""
    import xml.etree.ElementTree as ET

    entries: list[dict[str, str]] = []
    try:
        root = ET.fromstring(xml_text.strip())
    except ET.ParseError as exc:
        raise CollectError("feed", f"xml parse error: {exc}") from exc

    def localname(tag: str) -> str:
        return tag.rsplit("}", 1)[-1].lower()

    for node in root.iter():
        if localname(node.tag) not in ("item", "entry"):
            continue
        rec: dict[str, str] = {"title": "", "link": "", "summary": "", "published": ""}
        for child in node:
            ln = localname(child.tag)
            txt = (child.text or "").strip()
            if ln == "title" and not rec["title"]:
                rec["title"] = strip_tags(txt)
            elif ln == "link" and not rec["link"]:
                rec["link"] = child.get("href") or txt
            elif ln in ("description", "summary", "content") and not rec["summary"]:
                rec["summary"] = strip_tags("".join(child.itertext()))
            elif ln in ("pubdate", "published", "updated", "date") and not rec["published"]:
                rec["published"] = txt
        if rec["title"]:
            if not rec["link"]:
                guid = node.findtext("{*}guid") or node.findtext("guid") or rec["title"]
                rec["link"] = guid
            entries.append(rec)
    return entries


def http_get(
    url: str, timeout: int = 20, etag: str = "", allow_private: bool = False
) -> tuple[int, str, str]:
    """返回 (status, body, etag)。304 时 body 为空。"""
    assert_safe_url(url, allow_private=allow_private)
    headers = {"User-Agent": "geointel/2.0 (+https://github.com/Greatbeing/geointel)"}
    if etag:
        headers["If-None-Match"] = etag
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(MAX_BODY_BYTES)
            return resp.status, raw.decode("utf-8", "replace"), resp.headers.get("ETag", "")
    except urllib.error.HTTPError as exc:
        if exc.code == 304:
            return 304, "", etag
        raise CollectError(url, f"HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise CollectError(url, f"network: {exc}") from exc


# ---------------------------------------------------------------- 抓取
@dataclass
class FetchResult:
    source: str
    items: list[Item] = field(default_factory=list)
    not_modified: bool = False
    error: str = ""
    latency_ms: int = 0


def _entry_published(raw: str) -> str:
    """条目发布时间（ISO Z 串）。解析不出来返回空串，不回落到今天。

    额外认一种常见写法：「13 Dec 2026」（无星期、RFC822 不收）。先补个 00:00 再解析。
    """
    value = (raw or "").strip()
    if not value:
        return ""
    # 只在「看起来像 RFC822 但缺时间」时补尾缀。ISO 串（含 T 或全数字日期）
    # 交给解析器原样处理——之前对它们也补 +0000，反而把好数据弄坏了。
    if (
        "," not in value
        and "T" not in value
        and "年" not in value
        and any(ch.isalpha() for ch in value)
    ):
        value = f"{value} 00:00:00 +0000"
    parsed = parse_date_opt(value)
    return parsed.strftime("%Y-%m-%dT%H:%M:%SZ") if parsed else ""


def fetch_source(
    source: Source, settings: Settings, store: Store | None = None, retries: int | None = None
) -> FetchResult:
    """单源抓取（同步，供线程池并发）。"""
    import time

    retries = settings.collect_retries if retries is None else retries
    wm = store.get_watermark(source.name) if store else None
    etag = (wm or {}).get("etag", "")
    start = time.monotonic()
    last_err = ""
    for attempt in range(1, retries + 1):
        try:
            status, body, new_etag = http_get(
                source.url, settings.collect_timeout, etag, source.allow_private
            )
            latency = int((time.monotonic() - start) * 1000)
            if status == 304:
                if store:
                    store.set_watermark(source.name, etag, ok=True)
                return FetchResult(source.name, [], True, latency_ms=latency)
            entries = parse_feed(body)
            fetched = iso(now_utc())
            # 注意：id 只由规范化链接决定（v1 语义），同一链接跨源入库视为同一条，
            # 便于去重；source 字段记录首次入库来源。
            items = [
                Item(
                    id=canonical_id(e["link"] or e["title"]),
                    source=source.name,
                    region=source.region,
                    category=source.category,
                    title=e["title"],
                    link=e["link"],
                    summary=e["summary"][:2000],
                    # 解析不出的日期不能回落到「现在」——那会把几个月前的旧闻
                    # 顶到简报最前面。宁可留空，让显示层按「日期未知」处理。
                    published=_entry_published(e["published"]),
                    fetched=fetched,
                    weight=source.weight,
                )
                for e in entries
            ]
            if store:
                store.set_watermark(source.name, new_etag, ok=True)
            return FetchResult(source.name, items, latency_ms=latency)
        except CollectError as exc:
            last_err = str(exc)
            log.warning(
                "source_attempt_failed", source=source.name, attempt=attempt, error=last_err
            )
            if attempt < retries:
                time.sleep(min(8.0, 2**attempt) * 0.5)
    if store:
        store.set_watermark(source.name, ok=False)
        store.add_dead_letter("collect", source.url, last_err)
    return FetchResult(
        source.name, [], error=last_err, latency_ms=int((time.monotonic() - start) * 1000)
    )


def collect_all(
    sources: Iterable[Source],
    settings: Settings,
    store: Store | None = None,
    workers: int | None = None,
) -> list[FetchResult]:
    """并发采集（线程池；IO 密集，GIL 无碍）。失败不中断其它源。"""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    srcs = list(sources)
    workers = workers or settings.collect_workers
    results: list[FetchResult] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fetch_source, s, settings, store): s for s in srcs}
        for fut in as_completed(futures):
            src = futures[fut]
            try:
                results.append(fut.result())
            except Exception as exc:  # 单源任何异常都不拖垮整轮
                log.error("source_crashed", source=src.name, error=str(exc))
                results.append(FetchResult(src.name, error=str(exc)))
    return results


# ---------------------------------------------------------------- 异步版
async def fetch_source_async(
    source: Source, settings: Settings, store: Store | None = None
) -> FetchResult:
    """异步封装：把阻塞 http 放线程池（无 httpx 时的零依赖异步方案）。"""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, fetch_source, source, settings, store)


async def collect_all_async(
    sources: Iterable[Source], settings: Settings, store: Store | None = None
) -> list[FetchResult]:
    srcs = list(sources)
    sem = asyncio.Semaphore(settings.collect_workers)

    async def one(s: Source) -> FetchResult:
        async with sem:
            return await fetch_source_async(s, settings, store)

    return list(await asyncio.gather(*(one(s) for s in srcs), return_exceptions=False))


def persist(results: Iterable[FetchResult], store: Store) -> dict[str, int]:
    """入库并返回统计。"""
    stats = {"new": 0, "sources_ok": 0, "sources_failed": 0, "not_modified": 0, "items": 0}
    for r in results:
        if r.error:
            stats["sources_failed"] += 1
            continue
        if r.not_modified:
            stats["not_modified"] += 1
            continue
        stats["sources_ok"] += 1
        stats["items"] += len(r.items)
        stats["new"] += store.upsert_items(r.items)
    return stats
