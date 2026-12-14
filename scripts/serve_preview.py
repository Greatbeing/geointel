"""本地预览：同时提供静态站（docs/）与 /api/v1/* 接口，单端口，零额外依赖。

用法：PYTHONPATH=src python3 scripts/serve_preview.py [--port 8000]
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from geointel.core.config import Settings
from geointel.core.store import Store
from geointel.core.taxonomy import LENSES, PILLARS, filter_lens, pillar_of
from geointel.core.utils import utcnow

SETTINGS = Settings()
STORE = Store(SETTINGS.resolved_db())
DOCS = SETTINGS.resolved_docs()


def _json(handler: Handler, payload: dict, status: int = 200) -> None:  # noqa: F821
    body = json.dumps(payload, ensure_ascii=False, indent=2).encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _item(i) -> dict:
    return {
        "id": i.id,
        "title": i.title,
        "source": i.source,
        "link": i.link,
        "published": i.published,
        "summary": i.summary,
        "pillar": pillar_of(i).value,
    }


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(DOCS), **kw)

    def log_message(self, fmt, *args):  # 静音访问日志，避免污染预览日志
        pass

    def do_GET(self) -> None:  # noqa: N802
        u = urlparse(self.path)
        qs = parse_qs(u.query)
        path = u.path.rstrip("/") or "/"

        if path == "/healthz":
            from geointel.observability.health import run_checks

            return _json(self, run_checks(SETTINGS, STORE).to_dict())

        if path == "/metrics":
            from geointel.observability import metrics

            body = metrics.prometheus_text(
                {"items_total": STORE.connect().execute("SELECT COUNT(*) FROM items").fetchone()[0]}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return None

        if path == "/api/v1/items":
            limit = int(qs.get("limit", ["50"])[0])
            days = int(qs.get("days", ["30"])[0])
            query = (qs.get("q") or [None])[0]
            items = STORE.search_fts(query, limit=limit) if query else STORE.recent(days, limit * 3)
            pillar = (qs.get("pillar") or [None])[0]
            if pillar:
                items = [i for i in items if pillar_of(i).value == pillar]
            items = items[:limit]
            return _json(self, {"count": len(items), "items": [_item(i) for i in items]})

        if path == "/api/v1/search":
            query = (qs.get("q") or [""])[0]
            items = STORE.search_fts(query, limit=30) if query else []
            return _json(
                self, {"query": query, "count": len(items), "items": [_item(i) for i in items]}
            )

        if path == "/api/v1/pillars":
            return _json(
                self,
                {
                    "pillars": [
                        {
                            "id": p.value,
                            "name_zh": m["name_zh"],
                            "name_en": m["name_en"],
                            "keywords": m["keywords"],
                        }
                        for p, m in PILLARS.items()
                    ]
                },
            )

        if path.startswith("/api/v1/lenses/"):
            lens = path.rsplit("/", 1)[-1]
            if lens not in LENSES:
                return _json(self, {"error": "unknown lens"}, 404)
            items = filter_lens(STORE.recent(days=365, limit=500), lens)
            return _json(
                self, {"lens": lens, "count": len(items), "items": [_item(i) for i in items[:50]]}
            )

        if path == "/api/v1/memos":
            from geointel.render.builder import load_memos

            ms = load_memos(SETTINGS.resolved_data())
            return _json(
                self,
                {
                    "count": len(ms),
                    "memos": [
                        {
                            k: m.get(k)
                            for k in (
                                "slug",
                                "question",
                                "confidence",
                                "memo_date",
                                "review_date",
                                "pillar",
                            )
                        }
                        for m in ms
                    ],
                },
            )

        if path.startswith("/api/v1/memos/"):
            from geointel.render.builder import load_memos

            slug = path.rsplit("/", 1)[-1]
            ms = {str(m.get("slug")): m for m in load_memos(SETTINGS.resolved_data())}
            if slug not in ms:
                return _json(self, {"error": "memo not found"}, 404)
            payload = dict(ms[slug])
            payload.pop("body", None)
            return _json(self, payload)

        if path == "/api/v1/forecasts":
            from geointel.core.utils import load_json

            data = load_json(SETTINGS.resolved_data() / "forecast_results.json", default={})
            return _json(self, data or {"stats": {"total": 0}, "calibration": []})

        if path == "/api/v1/kb" or path.startswith("/api/v1/kb/"):
            from geointel.analysis.kb_store import KnowledgeBase

            kb = KnowledgeBase(STORE)
            if path == "/api/v1/kb":
                kind = (qs.get("kind") or [None])[0]
                query = (qs.get("q") or [None])[0]
                entries = kb.all(kind)
                if query:
                    low = query.lower()
                    entries = [
                        e
                        for e in entries
                        if low in e.title.lower()
                        or any(low in a.lower() for a in e.aliases)
                        or any(low in f.text.lower() for f in e.facts)
                    ]
                return _json(
                    self,
                    {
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
                    },
                )
            slug = urllib.parse.unquote(path.rsplit("/", 1)[-1])
            entry = kb.get(slug)
            if not entry:
                return _json(self, {"error": "entry not found"}, 404)
            return _json(self, {**entry.to_dict_like(), "revisions": kb.revisions(slug)})

        if path == "/api/v1/export":
            fmt = (qs.get("format") or ["json"])[0]
            items = STORE.recent(days=365, limit=5000)
            if fmt == "csv":
                import csv
                import io

                buf = io.StringIO()
                w = csv.writer(buf)
                w.writerow(["id", "source", "title", "link", "published", "pillar"])
                for i in items:
                    w.writerow([i.id, i.source, i.title, i.link, i.published, pillar_of(i).value])
                body = buf.getvalue().encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", "attachment; filename=geointel.csv")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return None
            return _json(
                self, {"generated_at": utcnow().isoformat(), "items": [_item(i) for i in items]}
            )

        if path == "/":
            self.path = "/index.html"
        return super().do_GET()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--host", default="0.0.0.0")
    args = ap.parse_args()
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"geointel preview → http://{args.host}:{args.port}  (docs={DOCS})", flush=True)
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
