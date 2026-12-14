"""HTTP API（可选 extra：fastapi）。v1 完全没有 API，v2 提供 12 个端点。

端点：
  GET /healthz                     健康检查（含依赖状态）
  GET /metrics                     Prometheus 指标
  GET /api/v1/items                筛选材料（pillar/source/days/q/limit）
  GET /api/v1/items/{id}           单条材料
  GET /api/v1/search?q=            混合检索（FTS + 向量）
  GET /api/v1/pillars              主线框架
  GET /api/v1/lenses/{lens}        透镜过滤
  GET /api/v1/memos                备忘列表
  GET /api/v1/memos/{slug}         单篇备忘
  GET /api/v1/forecasts            判断台账 + 校准
  GET /api/v1/export               导出 CSV/JSON
  GET /openapi.json                自描述
"""

from __future__ import annotations

import csv
import io
from typing import Any

from geointel.core.config import Settings
from geointel.core.config import settings as default_settings
from geointel.core.store import Store
from geointel.core.taxonomy import LENSES, PILLARS, filter_lens, pillar_of
from geointel.observability import metrics
from geointel.observability.health import run_checks
from geointel.render.builder import load_ledger, load_memos

try:  # 可选依赖
    from fastapi import FastAPI, HTTPException, Query
    from fastapi.responses import PlainTextResponse, Response

    HAS_FASTAPI = True
except ImportError:  # pragma: no cover
    HAS_FASTAPI = False
    FastAPI = object  # type: ignore[assignment,misc]


def create_app(settings: Settings | None = None, store: Store | None = None) -> Any:
    if not HAS_FASTAPI:
        raise RuntimeError("API 需要可选依赖：pip install 'geointel[api]'（核心采集/渲染仍零依赖）")
    cfg = settings or default_settings
    db = store or Store(cfg.resolved_db())
    app = FastAPI(
        title="geointel API", version="2.0.0", description="全球宏观 · 判断账本 · 到期对账"
    )
    data_dir = cfg.resolved_data()

    @app.get("/healthz")
    def healthz() -> dict[str, Any]:
        return run_checks(cfg, db).to_dict()

    @app.get("/metrics", response_class=PlainTextResponse)
    def metrics_endpoint() -> str:
        health = db.source_health(days=1)
        return metrics.prometheus_text(
            {
                "items_total": db.connect().execute("SELECT COUNT(*) FROM items").fetchone()[0],
                "sources_active_24h": len(health),
            }
        )

    @app.get("/api/v1/items")
    def list_items(
        pillar: str | None = None,
        source: str | None = None,
        days: int = Query(30, ge=1, le=365),
        q: str | None = None,
        limit: int = Query(50, ge=1, le=500),
    ) -> dict[str, Any]:
        if q:
            # FTS 分支也要守 days：原来 q 一来 days 就被完全忽略，
            # 一个「搜最近 7 天」的请求会返回全部历史结果。
            items = [
                i
                for i in db.search_fts(q, limit=limit * 3)
                if not i.published or i.published[:10] >= _days_ago(days)
            ]
        else:
            items = db.recent(days=days, limit=limit * 3)
        if pillar:
            items = [i for i in items if pillar_of(i).value == pillar]
        if source:
            items = [i for i in items if i.source == source]
        items = items[:limit]  # 上面的 3 倍余量是给 pillar/source 过滤用的，出口必须截回
        return {
            "count": len(items),
            "items": [
                {
                    "id": i.id,
                    "title": i.title,
                    "source": i.source,
                    "link": i.link,
                    "published": i.published,
                    "summary": i.summary,
                    "pillar": pillar_of(i).value,
                }
                for i in items
            ],
        }

    @app.get("/api/v1/items/{item_id}")
    def get_item(item_id: str) -> dict[str, Any]:
        row = db.connect().execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        if not row:
            raise HTTPException(404, "item not found")
        item = db._row_to_item(row)
        return {
            "id": item.id,
            "title": item.title,
            "source": item.source,
            "link": item.link,
            "published": item.published,
            "summary": item.summary,
            "pillar": pillar_of(item).value,
        }

    @app.get("/api/v1/search")
    def search(
        q: str = Query(..., min_length=1), limit: int = Query(30, ge=1, le=200)
    ) -> dict[str, Any]:
        items = db.search_fts(q, limit=limit)
        return {
            "query": q,
            "count": len(items),
            "items": [
                {
                    "id": i.id,
                    "title": i.title,
                    "source": i.source,
                    "link": i.link,
                    "published": i.published,
                }
                for i in items
            ],
        }

    @app.get("/api/v1/pillars")
    def pillars() -> dict[str, Any]:
        return {
            "pillars": [
                {
                    "id": p.value,
                    "name_zh": m["name_zh"],
                    "name_en": m["name_en"],
                    "keywords": m["keywords"],
                }
                for p, m in PILLARS.items()
            ]
        }

    @app.get("/api/v1/lenses/{lens}")
    def lens_items(lens: str, days: int = 14) -> dict[str, Any]:
        if lens not in LENSES:
            raise HTTPException(404, f"unknown lens, available: {', '.join(LENSES)}")
        items = filter_lens(db.recent(days=days, limit=500), lens)
        return {
            "lens": lens,
            "count": len(items),
            "items": [
                {"id": i.id, "title": i.title, "source": i.source, "link": i.link}
                for i in items[:50]
            ],
        }

    @app.get("/api/v1/memos")
    def memos() -> dict[str, Any]:
        ms = load_memos(data_dir)
        return {
            "count": len(ms),
            "memos": [
                {
                    "slug": m.get("slug"),
                    "question": m.get("question"),
                    "confidence": m.get("confidence"),
                    "memo_date": m.get("memo_date"),
                    "review_date": m.get("review_date"),
                    "pillar": m.get("pillar"),
                }
                for m in ms
            ],
        }

    @app.get("/api/v1/memos/{slug}")
    def memo(slug: str) -> dict[str, Any]:
        ms = {str(m.get("slug")): m for m in load_memos(data_dir)}
        if slug not in ms:
            raise HTTPException(404, "memo not found")
        return ms[slug]

    @app.get("/api/v1/forecasts")
    def forecasts() -> dict[str, Any]:
        return load_ledger(data_dir)

    @app.get("/api/v1/kb")
    def kb_list(kind: str | None = None, q: str | None = None) -> dict[str, Any]:
        from geointel.analysis.kb_store import KnowledgeBase

        entries = KnowledgeBase(db).all(kind)
        if q:
            low = q.lower()
            entries = [
                e
                for e in entries
                if low in e.title.lower()
                or any(low in a.lower() for a in e.aliases)
                or any(low in f.text.lower() for f in e.facts)
            ]
        return {
            "count": len(entries),
            "entries": [
                {
                    "slug": e.slug,
                    "kind": e.kind,
                    "kind_zh": e.kind_zh,
                    "title": e.title,
                    "aliases": e.aliases,
                    "facts": len(e.facts),
                    "status": e.status,
                    "updated": e.updated,
                }
                for e in entries
            ],
        }

    @app.get("/api/v1/kb/{slug}")
    def kb_entry(slug: str) -> dict[str, Any]:
        from geointel.analysis.kb_store import KnowledgeBase

        kb = KnowledgeBase(db)
        entry = kb.get(slug)
        if not entry:
            raise HTTPException(404, "entry not found")
        return {**entry.to_dict_like(), "revisions": kb.revisions(slug)}

    @app.get("/api/v1/export")
    def export(format: str = Query("json", pattern="^(json|csv)$"), days: int = 30) -> Response:
        items = db.recent(days=days, limit=5000)
        if format == "json":
            return Response(io.StringIO(_to_json(items)).read(), media_type="application/json")
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["id", "source", "title", "link", "published", "pillar"])
        for i in items:
            writer.writerow([i.id, i.source, i.title, i.link, i.published, pillar_of(i).value])
        return Response(
            buf.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=geointel.csv"},
        )

    return app


def _days_ago(days: int) -> str:
    """days 天前的日期串（UTC），用于 published 的字符串比较。"""
    from datetime import UTC, datetime, timedelta

    return (datetime.now(UTC) - timedelta(days=days)).strftime("%Y-%m-%d")


def _to_json(items: list[Any]) -> str:
    import json

    return json.dumps(
        [
            {
                "id": i.id,
                "source": i.source,
                "title": i.title,
                "link": i.link,
                "published": i.published,
                "summary": i.summary,
                "pillar": pillar_of(i).value,
            }
            for i in items
        ],
        ensure_ascii=False,
        indent=2,
    )
