"""API 层测试（fastapi 可选依赖；未安装时跳过）。"""

from __future__ import annotations

import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from geointel.api.app import create_app  # noqa: E402
from geointel.core.config import Settings  # noqa: E402
from geointel.core.store import Store  # noqa: E402


@pytest.fixture
def client(settings: Settings, seeded_store: Store):
    data = settings.resolved_data()
    (data / "memo-m1.json").write_text(
        json.dumps(
            {
                "slug": "m1",
                "question": "Fed path?",
                "confidence": "medium",
                "memo_date": "2026-12-01",
                "review_date": "2027-03-01",
                "pillar": "monetary",
                "scenarios": [{"name": "cut", "prob": 60}, {"name": "hold", "prob": 40}],
            }
        ),
        encoding="utf-8",
    )
    (data / "forecast_results.json").write_text(
        json.dumps(
            {
                "stats": {"brier": 0.19, "total": 4, "settled": 3, "unresolved": 1},
                "calibration": [],
                "settled": [],
                "ledger": [],
            }
        ),
        encoding="utf-8",
    )
    app = create_app(settings, seeded_store)
    return TestClient(app)


class TestHealthEndpoints:
    def test_healthz(self, client):
        body = client.get("/healthz").json()
        assert body["status"] in ("ok", "degraded", "down")
        assert any(c["name"] == "db" for c in body["checks"])

    def test_metrics(self, client):
        text = client.get("/metrics").text
        assert "geointel_items_total" in text


class TestItems:
    def test_list_all(self, client):
        body = client.get("/api/v1/items").json()
        assert body["count"] == 8
        assert "pillar" in body["items"][0]

    def test_filter_by_pillar(self, client):
        body = client.get("/api/v1/items", params={"pillar": "monetary"}).json()
        assert all(i["pillar"] == "monetary" for i in body["items"])

    def test_filter_by_source(self, client):
        body = client.get("/api/v1/items", params={"source": "fed"}).json()
        assert body["count"] >= 1 and all(i["source"] == "fed" for i in body["items"])

    def test_query_param(self, client):
        body = client.get("/api/v1/items", params={"q": "Fed"}).json()
        assert body["count"] >= 1

    def test_limit_validation(self, client):
        assert client.get("/api/v1/items", params={"limit": 9999}).status_code == 422

    def test_get_single(self, client):
        first = client.get("/api/v1/items").json()["items"][0]
        body = client.get(f"/api/v1/items/{first['id']}").json()
        assert body["title"] == first["title"]

    def test_get_missing(self, client):
        assert client.get("/api/v1/items/nope").status_code == 404


class TestSearchAndTaxonomy:
    def test_search(self, client):
        body = client.get("/api/v1/search", params={"q": "yield"}).json()
        assert body["query"] == "yield"

    def test_search_requires_q(self, client):
        assert client.get("/api/v1/search").status_code == 422

    def test_pillars(self, client):
        body = client.get("/api/v1/pillars").json()
        assert len(body["pillars"]) == 8
        assert {"id", "name_zh", "name_en", "keywords"} <= set(body["pillars"][0])

    def test_lens(self, client):
        body = client.get("/api/v1/lenses/sg").json()
        assert body["lens"] == "sg" and body["count"] >= 1

    def test_lens_unknown(self, client):
        assert client.get("/api/v1/lenses/xx").status_code == 404


class TestMemosAndForecasts:
    def test_memos_list(self, client):
        body = client.get("/api/v1/memos").json()
        assert body["count"] == 1 and body["memos"][0]["slug"] == "m1"

    def test_memo_detail(self, client):
        body = client.get("/api/v1/memos/m1").json()
        assert body["question"] == "Fed path?"

    def test_memo_missing(self, client):
        assert client.get("/api/v1/memos/nope").status_code == 404

    def test_forecasts(self, client):
        body = client.get("/api/v1/forecasts").json()
        assert body["stats"]["settled"] == 3


class TestKnowledgeBaseAPI:
    def _seed_kb(self, settings, store):
        from geointel.analysis.kb import Entry, Fact
        from geointel.analysis.kb_store import KnowledgeBase

        kb = KnowledgeBase(store)
        kb.save(
            Entry(
                slug="美联储",
                kind="org",
                title="美联储",
                aliases=["Fed"],
                facts=[Fact("降息 25bp", ["item:x"])],
            )
        )
        kb.save(
            Entry(
                slug="期限溢价",
                kind="term",
                title="期限溢价",
                status="review",
                facts=[Fact("补偿通胀不确定性", ["item:y"])],
            )
        )

    def test_kb_list(self, settings, seeded_store):
        self._seed_kb(settings, seeded_store)
        client = TestClient(create_app(settings, seeded_store))
        body = client.get("/api/v1/kb").json()
        assert body["count"] == 2

    def test_kb_filter_by_kind(self, settings, seeded_store):
        self._seed_kb(settings, seeded_store)
        client = TestClient(create_app(settings, seeded_store))
        assert client.get("/api/v1/kb", params={"kind": "term"}).json()["count"] == 1

    def test_kb_search(self, settings, seeded_store):
        self._seed_kb(settings, seeded_store)
        client = TestClient(create_app(settings, seeded_store))
        assert client.get("/api/v1/kb", params={"q": "降息"}).json()["count"] == 1

    def test_kb_entry_detail(self, settings, seeded_store):
        self._seed_kb(settings, seeded_store)
        client = TestClient(create_app(settings, seeded_store))
        body = client.get("/api/v1/kb/美联储").json()
        assert body["title"] == "美联储" and body["facts"][0]["text"] == "降息 25bp"
        assert "revisions" in body

    def test_kb_entry_missing(self, settings, seeded_store):
        client = TestClient(create_app(settings, seeded_store))
        assert client.get("/api/v1/kb/nope").status_code == 404


class TestExport:
    def test_export_json(self, client):
        resp = client.get("/api/v1/export", params={"format": "json"})
        assert resp.status_code == 200
        assert len(resp.json()) == 8

    def test_export_csv(self, client):
        resp = client.get("/api/v1/export", params={"format": "csv"})
        assert resp.status_code == 200
        assert resp.text.startswith("id,source,title")
        assert "attachment" in resp.headers["content-disposition"]

    def test_export_bad_format(self, client):
        assert client.get("/api/v1/export", params={"format": "xml"}).status_code == 422


class TestOpenAPI:
    def test_openapi_generated(self, client):
        body = client.get("/openapi.json").json()
        assert len(body["paths"]) >= 10


class TestListItemsFilters:
    """回归：q 分支曾完全忽略 days，且最后没把条数截回 limit。"""

    @pytest.fixture
    def store_client(self, monkeypatch):
        fastapi_testclient = pytest.importorskip("fastapi.testclient")
        from geointel.api.app import create_app
        from geointel.core.models import Item
        from geointel.core.store import Store

        store = Store(Path(tempfile.mkdtemp()) / "api.db")
        store.upsert_items(
            [
                Item(
                    id="old1",
                    source="s",
                    title="fed cuts",
                    summary="",
                    link="https://x/1",
                    published="2020-01-01",
                ),
                Item(
                    id="new1",
                    source="s",
                    title="fed holds",
                    summary="",
                    link="https://x/2",
                    published=datetime.now(UTC).strftime("%Y-%m-%d"),
                ),
            ]
        )
        return fastapi_testclient.TestClient(create_app(store=store))

    def test_q_respects_days(self, store_client):
        body = store_client.get("/api/v1/items", params={"q": "fed", "days": 7}).json()
        assert [i["id"] for i in body["items"]] == ["new1"]

    def test_limit_is_not_multiplied(self, store_client):
        body = store_client.get("/api/v1/items", params={"days": 365, "limit": 1}).json()
        assert len(body["items"]) == 1
