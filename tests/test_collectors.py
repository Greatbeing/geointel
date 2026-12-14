"""采集层测试：解析 / SSRF 防护 / 重试 / 死信 / 水位 / 市场序列。"""

from __future__ import annotations

import pytest

from geointel.collectors.market import (
    SeriesSpec,
    collect_market,
    load_series,
    parse_frankfurter,
    parse_fred_csv,
    staleness,
)
from geointel.collectors.rss import (
    FetchResult,
    Source,
    assert_safe_url,
    fetch_source,
    load_sources,
    parse_feed,
    persist,
)
from geointel.core.config import Settings
from geointel.core.errors import CollectError
from geointel.core.store import Store

RSS_XML = """<?xml version="1.0"?>
<rss version="2.0"><channel><title>T</title>
<item><title>Fed cuts rates</title><link>https://example.com/1</link>
<description>Policy easing begins</description>
<pubDate>Tue, 10 Dec 2026 08:00:00 GMT</pubDate></item>
<item><title>ECB holds</title><link>https://example.com/2</link>
<description>No change</description>
<pubDate>2026-12-11T09:00:00Z</pubDate></item>
</channel></rss>"""

ATOM_XML = """<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>A</title>
<entry><title>Yen weakens</title><link href="https://example.com/3"/>
<updated>2026-12-12T01:00:00Z</updated><summary>BOJ commentary</summary></entry>
</feed>"""


class TestFeedParsing:
    def test_rss(self):
        items = parse_feed(RSS_XML)
        assert len(items) == 2
        assert items[0]["title"] == "Fed cuts rates"
        assert items[0]["link"] == "https://example.com/1"
        assert "Policy easing" in items[0]["summary"]

    def test_atom(self):
        items = parse_feed(ATOM_XML)
        assert len(items) == 1 and items[0]["link"] == "https://example.com/3"

    def test_cdata_and_html_stripped(self):
        xml = (
            "<rss><channel><item><title><![CDATA[Oil <b>spikes</b>]]></title>"
            "<link>https://e.com/x</link></item></channel></rss>"
        )
        assert parse_feed(xml)[0]["title"] == "Oil spikes"

    def test_malformed_raises(self):
        with pytest.raises(CollectError):
            parse_feed("<rss><channel><item>")

    def test_empty_feed(self):
        assert parse_feed("<rss><channel></channel></rss>") == []


class TestSSRFGuard:
    @pytest.mark.parametrize(
        "url",
        [
            "file:///etc/passwd",
            "ftp://example.com/x",
            "http://127.0.0.1:8080/admin",
            "http://localhost/x",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.5/x",
            "http://192.168.1.1/x",
        ],
    )
    def test_blocks_unsafe(self, url):
        with pytest.raises(CollectError):
            assert_safe_url(url)

    def test_allows_public_https(self):
        assert_safe_url("https://example.com/feed.xml")

    def test_allow_private_flag(self):
        assert_safe_url("http://127.0.0.1:3425/x", allow_private=True)

    def test_missing_host(self):
        with pytest.raises(CollectError):
            assert_safe_url("https:///nohost")


class TestSourcesConfig:
    def test_load_sources(self, tmp_path):
        import json

        p = tmp_path / "sources.json"
        p.write_text(
            json.dumps(
                [
                    {
                        "name": "fed",
                        "url": "https://fed.example/rss",
                        "region": "us",
                        "weight": 1.5,
                    },
                    {"url": "https://x.example/rss"},  # 无 name → 用 hostname
                    {"name": "bad"},  # 无 url → 跳过
                ]
            )
        )
        srcs = load_sources(str(p))
        assert len(srcs) == 2 and srcs[0].weight == 1.5
        assert srcs[1].name == "x.example"

    def test_load_sources_dict_form(self, tmp_path):
        import json

        p = tmp_path / "sources.json"
        p.write_text(json.dumps({"sources": [{"name": "a", "url": "https://a.example/x"}]}))
        assert len(load_sources(str(p))) == 1

    def test_missing_file(self):
        assert load_sources("/nonexistent/sources.json") == []


class TestFetchSource:
    def test_network_error_isolated_and_dead_lettered(self, settings: Settings, store: Store):
        # 私网地址被拦截 → 走重试 → 死信
        src = Source(name="bad", url="http://127.0.0.1:1/rss")
        result = fetch_source(src, settings, store, retries=2)
        assert result.error and not result.items
        assert store.get_watermark("bad")["consecutive_failures"] == 1
        assert store.connect().execute("SELECT COUNT(*) FROM dead_letters").fetchone()[0] == 1

    def test_304_not_modified(self, settings: Settings, store: Store, monkeypatch):
        import geointel.collectors.rss as mod

        monkeypatch.setattr(mod, "http_get", lambda *a, **k: (304, "", "etag-x"))
        src = Source(name="cached", url="https://example.com/rss")
        r = fetch_source(src, settings, store)
        assert r.not_modified and r.items == []

    def test_success_persists_watermark(self, settings: Settings, store: Store, monkeypatch):
        import geointel.collectors.rss as mod

        monkeypatch.setattr(mod, "http_get", lambda *a, **k: (200, RSS_XML, "etag-new"))
        src = Source(
            name="news", url="https://example.com/rss", region="us", category="macro", weight=2.0
        )
        r = fetch_source(src, settings, store)
        assert len(r.items) == 2
        assert r.items[0].source == "news" and r.items[0].weight == 2.0
        assert store.get_watermark("news")["etag"] == "etag-new"

    def test_items_deduped_by_canonical_link(self, settings: Settings, store: Store, monkeypatch):
        import geointel.collectors.rss as mod

        monkeypatch.setattr(mod, "http_get", lambda *a, **k: (200, RSS_XML, ""))
        src = Source(name="news", url="https://example.com/rss")
        first = persist([fetch_source(src, settings, store)], store)
        second = persist([fetch_source(src, settings, store)], store)
        assert first["new"] == 2 and second["new"] == 0  # 第二次全部重复


class TestPersist:
    def test_persist_stats(self, store: Store):
        from geointel.core.models import Item

        results = [
            FetchResult("a", [Item(id="1", source="a", title="t1")]),
            FetchResult("b", error="boom"),
            FetchResult("c", not_modified=True),
        ]
        stats = persist(results, store)
        assert stats == {
            "new": 1,
            "sources_ok": 1,
            "sources_failed": 1,
            "not_modified": 1,
            "items": 1,
        }


class TestMarket:
    def test_parse_fred(self):
        csv_text = "DATE,DGS10\n2026-12-01,4.2\n2026-12-02,.\n2026-12-03,4.3\n"
        pts = parse_fred_csv(csv_text, "DGS10")
        assert len(pts) == 2 and pts[0].value == 4.2  # '.' 跳过

    def test_parse_frankfurter(self):
        payload = '{"rates": {"2026-12-01": {"SGD": 1.34}, "2026-12-02": {"SGD": 1.35}}}'
        pts = parse_frankfurter(payload, "USDSGD")
        assert len(pts) == 2 and pts[1].value == 1.35

    def test_load_series(self, tmp_path):
        import json

        p = tmp_path / "market_series.json"
        p.write_text(
            json.dumps(
                [
                    {"name": "DGS10", "id": "DGS10"},
                    {"name": "USDSGD", "base": "USD", "quote": "SGD"},
                ]
            )
        )
        specs = load_series(str(p))
        assert specs[0].kind == "fred" and specs[1].kind == "fx"

    def test_collect_market_isolates_failure(self, settings: Settings, store: Store, monkeypatch):
        import geointel.collectors.market as mod
        from geointel.core.models import MarketPoint

        def fake(spec, start, timeout=20):
            if spec.name == "bad":
                raise CollectError("bad", "nope")
            return [MarketPoint(spec.name, "2026-12-01", 1.0)]

        monkeypatch.setattr(mod, "fetch_series", fake)
        stats = collect_market(
            [SeriesSpec("ok", "fred", sid="X"), SeriesSpec("bad", "fred", sid="Y")], settings, store
        )
        assert stats["series_ok"] == 1 and stats["series_failed"] == 1
        assert store.market_latest("ok") == ("2026-12-01", 1.0)

    def test_staleness(self, store: Store):
        from geointel.core.models import MarketPoint

        store.upsert_market([MarketPoint("S", "2020-01-01", 1.0)])
        assert staleness(store, ["S"], max_days=7)["S"] is True
        assert staleness(store, ["missing"], max_days=7)["missing"] is False
