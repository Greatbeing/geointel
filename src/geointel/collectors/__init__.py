"""采集器：RSS/Atom 情报源 + 市场序列 + 扩展点（altdata）。"""

from geointel.collectors.market import SeriesSpec, collect_market, load_series, staleness
from geointel.collectors.rss import (
    FetchResult,
    Source,
    assert_safe_url,
    collect_all,
    collect_all_async,
    fetch_source,
    load_sources,
    parse_feed,
    persist,
)

__all__ = [
    "Source",
    "load_sources",
    "parse_feed",
    "fetch_source",
    "collect_all",
    "collect_all_async",
    "persist",
    "FetchResult",
    "assert_safe_url",
    "SeriesSpec",
    "load_series",
    "collect_market",
    "staleness",
]
