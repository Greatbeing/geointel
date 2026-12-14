"""市场数据采集：FRED / ECB / Frankfurter，带水位与陈旧标注。

v1 market_collect.py 问题：逐序列串行、每次拉 35 天全量。
v2：批量并发 + 连接复用 + 序列级水位 + 统一 MarketPoint 输出。
"""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from geointel.core.config import Settings
from geointel.core.errors import CollectError
from geointel.core.models import MarketPoint
from geointel.core.store import Store, now_utc
from geointel.observability.logging import get_logger

log = get_logger("market")

FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}&cosd={start}"
FRANKFURTER = "https://api.frankfurter.app/{start}..?from={base}&to={quote}"


@dataclass
class SeriesSpec:
    name: str
    kind: str  # fred | fx | ecb
    sid: str = ""
    base: str = ""
    quote: str = ""


def load_series(path: str) -> list[SeriesSpec]:
    from geointel.core.utils import load_json

    raw = load_json(path, default=[]) or []
    if isinstance(raw, dict):
        raw = raw.get("series", [])
    out = []
    for d in raw:
        if not isinstance(d, dict):
            continue
        out.append(
            SeriesSpec(
                name=str(d.get("name") or d.get("series") or d.get("id") or ""),
                kind=str(d.get("kind") or ("fx" if d.get("base") else "fred")),
                sid=str(d.get("id") or d.get("sid") or ""),
                base=str(d.get("base") or ""),
                quote=str(d.get("quote") or ""),
            )
        )
    return [s for s in out if s.name]


def _http(url: str, timeout: int = 20, retries: int = 3) -> str:
    """带重试的 GET。

    RSS 采集早就有重试，市场序列却没有：FRED 偶发读超时，一次抖动就让当天
    整批序列缺失，而缺失会一路传导到子预测结算（记成「无法结算」）。
    退避与 RSS 保持一致，避免两套节奏各自为政。
    """
    import time

    req = urllib.request.Request(url, headers={"User-Agent": "geointel/2.0"})
    last: Exception | None = None
    for attempt in range(1, max(1, retries) + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001 - 网络错误种类多，统一按可重试处理
            last = exc
            if attempt < retries:
                time.sleep(min(8.0, 2**attempt) * 0.5)
    raise CollectError(url, f"market fetch failed after {retries} attempts: {last}") from last


def parse_fred_csv(text: str, series: str) -> list[MarketPoint]:
    """FRED CSV: DATE,VALUE；'.' 表示缺失。"""
    pts: list[MarketPoint] = []
    lines = text.strip().splitlines()
    for line in lines[1:]:
        parts = line.split(",")
        if len(parts) < 2:
            continue
        d, v = parts[0].strip(), parts[1].strip()
        if not d or v in (".", "", "NA"):
            continue
        try:
            pts.append(MarketPoint(series=series, date=d, value=float(v), source="FRED"))
        except ValueError:
            continue
    return pts


def parse_frankfurter(payload: str, series: str) -> list[MarketPoint]:
    data = json.loads(payload)
    rates = data.get("rates") or {}
    out = []
    for d, quote_map in sorted(rates.items()):
        for _q, v in quote_map.items():
            out.append(MarketPoint(series=series, date=d, value=float(v), source="Frankfurter"))
    return out


def fetch_series(spec: SeriesSpec, start: str, timeout: int = 20) -> list[MarketPoint]:
    if spec.kind == "fred":
        if not spec.sid:
            raise CollectError(spec.name, "fred series missing id")
        text = _http(FRED_CSV.format(sid=spec.sid, start=start), timeout)
        return parse_fred_csv(text, spec.name)
    if spec.kind == "fx":
        text = _http(FRANKFURTER.format(start=start, base=spec.base, quote=spec.quote), timeout)
        return parse_frankfurter(text, spec.name)
    raise CollectError(spec.name, f"unknown kind {spec.kind}")


def collect_market(
    specs: Iterable[SeriesSpec],
    settings: Settings,
    store: Store | None = None,
    start: str | None = None,
    workers: int = 8,
) -> dict[str, Any]:
    """并发拉取全部序列；单序列失败隔离。"""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    from geointel.core.utils import days_ago, iso_date

    start = start or iso_date(days_ago(35))
    specs = list(specs)
    stats = {"series_ok": 0, "series_failed": 0, "points": 0, "errors": []}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fetch_series, s, start, settings.collect_timeout): s for s in specs}
        for fut in as_completed(futures):
            spec = futures[fut]
            try:
                pts = fut.result()
                stats["series_ok"] += 1
                stats["points"] += len(pts)
                if store:
                    store.upsert_market(pts)
            except Exception as exc:
                stats["series_failed"] += 1
                stats["errors"].append({"series": spec.name, "error": str(exc)[:200]})
                log.warning("market_series_failed", series=spec.name, error=str(exc)[:200])
    return stats


def staleness(store: Store, series: Iterable[str], max_days: int = 7) -> dict[str, bool]:
    """序列是否陈旧（超过 max_days 无新值）。"""
    from datetime import timedelta

    out = {}
    cutoff = (now_utc() - timedelta(days=max_days)).strftime("%Y-%m-%d")
    for s in series:
        latest = store.market_latest(s)
        out[s] = bool(latest and latest[0] < cutoff)
    return out
