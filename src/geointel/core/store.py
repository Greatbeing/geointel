"""SQLite 存储层 v2：Repository 模式 + 连接池 + 迁移 + 语义检索扩展点。

相对 v1 store.py 的改进：
- 连接复用（thread-local 单例），不再每次 connect() + executescript
- 增量 schema 迁移（PRAGMA user_version），不再 CREATE IF NOT EXISTS 一把梭
- 类型化 API（Item/MarketPoint），参数化查询防注入
- FTS5 + 可选向量检索（sqlite-vec / 纯 Python 余弦）混合 RRF 融合
- 统计/健康查询内置（源健康率、市场新鲜度）
"""

from __future__ import annotations

import hashlib
import math
import sqlite3
import threading
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from geointel.core.models import Item, MarketPoint

SCHEMA_VERSION = 2

SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS items (
  id TEXT PRIMARY KEY, source TEXT NOT NULL, region TEXT, category TEXT,
  title TEXT NOT NULL, link TEXT, summary TEXT, published TEXT,
  fetched TEXT NOT NULL, weight REAL DEFAULT 1.0
);
CREATE INDEX IF NOT EXISTS idx_items_published ON items(published);
CREATE INDEX IF NOT EXISTS idx_items_category ON items(category);
CREATE INDEX IF NOT EXISTS idx_items_source ON items(source);
CREATE VIRTUAL TABLE IF NOT EXISTS items_fts
  USING fts5(id UNINDEXED, title, summary, tokenize='unicode61');
CREATE TABLE IF NOT EXISTS market_series (
  series TEXT NOT NULL, date TEXT NOT NULL, value REAL NOT NULL,
  source TEXT, fetched_at TEXT NOT NULL, PRIMARY KEY (series, date)
);
CREATE INDEX IF NOT EXISTS idx_market_series ON market_series(series, date);
"""

SCHEMA_V2 = """
-- v2 新增：采集水位（ETag 增量）、LLM 调用账本、向量索引、死信队列
CREATE TABLE IF NOT EXISTS source_watermarks (
  source TEXT PRIMARY KEY, etag TEXT, last_fetched TEXT, last_ok TEXT,
  consecutive_failures INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS llm_calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, provider TEXT,
  model TEXT, prompt_tokens INTEGER DEFAULT 0, completion_tokens INTEGER DEFAULT 0,
  latency_ms INTEGER DEFAULT 0, ok INTEGER DEFAULT 1, error TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS item_embeddings (
  item_id TEXT PRIMARY KEY, dim INTEGER NOT NULL, vec BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS dead_letters (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, payload TEXT, reason TEXT, ts TEXT
);
CREATE INDEX IF NOT EXISTS idx_llm_calls_ts ON llm_calls(ts);
"""


def now_utc() -> datetime:
    return datetime.now(UTC)


def iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def canonical_id(url: str) -> str:
    """规范化 URL 的 sha1（v1 collect.canonical 语义保留）。"""
    return hashlib.sha1((url or "").strip().encode("utf-8")).hexdigest()


class Store:
    """线程安全的存储门面。"""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self._local = threading.local()
        self._lock = threading.Lock()
        self._migrate()

    # -- 连接 ------------------------------------------------------------
    def connect(self) -> sqlite3.Connection:
        con = getattr(self._local, "con", None)
        if con is None:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            con = sqlite3.connect(str(self.db_path), timeout=30, check_same_thread=False)
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA synchronous=NORMAL")
            con.execute("PRAGMA foreign_keys=ON")
            self._local.con = con
        return con

    def close(self) -> None:
        con = getattr(self._local, "con", None)
        if con is not None:
            con.close()
            self._local.con = None

    def _migrate(self) -> None:
        con = self.connect()
        with self._lock:
            con.executescript(SCHEMA_V1)
            ver = con.execute("PRAGMA user_version").fetchone()[0]
            if ver < 2:
                con.executescript(SCHEMA_V2)
                con.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            con.commit()

    # -- items -----------------------------------------------------------
    def upsert_items(self, items: Iterable[Item]) -> int:
        """批量入库，返回**新增**条数。FTS 同步维护（参数化，防注入）。

        名字叫 upsert 就得真的 upsert。原来是 INSERT OR IGNORE：条目一旦入库就
        再也不会更新，下面的情况全部静默失效——
          · RSS 源事后修正标题或摘要（真实新闻源经常这么干）
          · 补上了摘要 / 换了链接
          · 译文回填后 title 变化
        而且 FTS 索引停在旧文本上，站内检索永远搜不到新标题。
        现在改为：内容真的变了才 UPDATE + 重建该条 FTS，内容没变则跳过（省写入）。
        """
        con = self.connect()
        fetched = iso(now_utc())
        new = 0
        with self._lock, con:
            for it in items:
                row = con.execute(
                    "SELECT title, summary, link, region, category, weight FROM items WHERE id=?",
                    (it.id,),
                ).fetchone()
                if row is None:
                    con.execute(
                        "INSERT INTO items"
                        "(id,source,region,category,title,link,summary,published,fetched,weight)"
                        " VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (
                            it.id,
                            it.source,
                            it.region,
                            it.category,
                            it.title,
                            it.link,
                            it.summary,
                            it.published or fetched,
                            # 用调用方给的抓取时刻：回填/导入历史数据时若一律盖
                            # 「现在」，健康检查会把早已停更的源报成 ok。
                            it.fetched or fetched,
                            float(it.weight),
                        ),
                    )
                    con.execute(
                        "INSERT INTO items_fts(id,title,summary) VALUES(?,?,?)",
                        (it.id, it.title, it.summary),
                    )
                    new += 1
                    continue

                old_title, old_summary, old_link, old_region, old_cat, old_weight = row
                changed = (
                    old_title != it.title
                    or (old_summary or "") != (it.summary or "")
                    or (old_link or "") != (it.link or "")
                    or (old_region or "") != (it.region or "")
                    or (old_cat or "") != (it.category or "")
                    or float(old_weight or 1.0) != float(it.weight)
                )
                if not changed:
                    continue
                con.execute(
                    "UPDATE items SET source=?,region=?,category=?,title=?,link=?,summary=?,"
                    "weight=?,fetched=? WHERE id=?",
                    (
                        it.source,
                        it.region,
                        it.category,
                        it.title,
                        it.link,
                        it.summary,
                        float(it.weight),
                        fetched,
                        it.id,
                    ),
                )
                # FTS 是外部内容表，必须显式删旧行再插新行
                con.execute("DELETE FROM items_fts WHERE id=?", (it.id,))
                con.execute(
                    "INSERT INTO items_fts(id,title,summary) VALUES(?,?,?)",
                    (it.id, it.title, it.summary),
                )
        return new

    def search_fts(self, query: str, limit: int = 40) -> list[Item]:
        """FTS5 全文检索（query 经转义，防 FTS 语法注入）。"""
        con = self.connect()
        safe = '"' + query.replace('"', '""') + '"'
        rows = con.execute(
            "SELECT i.* FROM items i JOIN items_fts f ON f.id=i.id"
            " WHERE items_fts MATCH ? ORDER BY rank LIMIT ?",
            (safe, limit),
        ).fetchall()
        return [self._row_to_item(r) for r in rows]

    def recent(self, days: int = 30, limit: int = 500) -> list[Item]:
        con = self.connect()
        rows = con.execute(
            "SELECT * FROM items WHERE published >= date('now', ?) ORDER BY published DESC LIMIT ?",
            (f"-{days} days", limit),
        ).fetchall()
        return [self._row_to_item(r) for r in rows]

    def source_health(self, days: int = 7) -> dict[str, dict[str, Any]]:
        """各源近 N 天条数 + 最近抓取（供 health/bench）。"""
        con = self.connect()
        rows = con.execute(
            "SELECT source, COUNT(*), MAX(fetched) FROM items"
            " WHERE fetched >= date('now', ?) GROUP BY source",
            (f"-{days} days",),
        ).fetchall()
        return {r[0]: {"count": r[1], "last_fetched": r[2]} for r in rows}

    @staticmethod
    def _row_to_item(r: Any) -> Item:
        return Item(
            id=r[0],
            source=r[1],
            region=r[2] or "",
            category=r[3] or "",
            title=r[4],
            link=r[5] or "",
            summary=r[6] or "",
            published=r[7] or "",
            fetched=r[8] or "",
            weight=float(r[9] or 1.0),
        )

    # -- market ----------------------------------------------------------
    def upsert_market(self, points: Iterable[MarketPoint]) -> int:
        con = self.connect()
        n = 0
        with self._lock, con:
            for p in points:
                cur = con.execute(
                    "INSERT OR REPLACE INTO market_series(series,date,value,source,fetched_at)"
                    " VALUES(?,?,?,?,?)",
                    (p.series, p.date, p.value, p.source, p.fetched_at or iso(now_utc())),
                )
                n += cur.rowcount or 0
        return n

    def market_history(self, series: str, limit: int = 500) -> list[tuple[str, float]]:
        con = self.connect()
        rows = con.execute(
            "SELECT date, value FROM market_series WHERE series=? ORDER BY date DESC LIMIT ?",
            (series, limit),
        ).fetchall()
        return [(r[0], float(r[1])) for r in rows]

    def market_latest(self, series: str) -> tuple[str, float] | None:
        con = self.connect()
        row = con.execute(
            "SELECT date, value FROM market_series WHERE series=? ORDER BY date DESC LIMIT 1",
            (series,),
        ).fetchone()
        return (row[0], float(row[1])) if row else None

    # -- watermarks / llm ledger / dead letters --------------------------
    def get_watermark(self, source: str) -> dict[str, Any] | None:
        con = self.connect()
        row = con.execute("SELECT * FROM source_watermarks WHERE source=?", (source,)).fetchone()
        if not row:
            return None
        return {
            "source": row[0],
            "etag": row[1],
            "last_fetched": row[2],
            "last_ok": row[3],
            "consecutive_failures": row[4] or 0,
        }

    def all_watermarks(self) -> dict[str, dict[str, Any]]:
        """全部源的采集水位。健康检查用它判断「最近一次成功抓取」。"""
        con = self.connect()
        rows = con.execute("SELECT * FROM source_watermarks").fetchall()
        return {
            r[0]: {
                "source": r[0],
                "etag": r[1],
                "last_fetched": r[2],
                "last_ok": r[3],
                "consecutive_failures": r[4] or 0,
            }
            for r in rows
        }

    def set_watermark(self, source: str, etag: str = "", ok: bool = True) -> None:
        con = self.connect()
        with self._lock, con:
            if ok:
                con.execute(
                    "INSERT INTO source_watermarks"
                    "(source,etag,last_fetched,last_ok,consecutive_failures)"
                    " VALUES(?,?,?,?,0) ON CONFLICT(source) DO UPDATE SET etag=excluded.etag,"
                    " last_fetched=excluded.last_fetched,"
                    " last_ok=excluded.last_ok, consecutive_failures=0",
                    (source, etag, iso(now_utc()), iso(now_utc())),
                )
            else:
                con.execute(
                    "INSERT INTO source_watermarks(source,last_fetched,consecutive_failures)"
                    " VALUES(?,?,1) ON CONFLICT(source) DO UPDATE SET"
                    " last_fetched=excluded.last_fetched,"
                    " consecutive_failures=consecutive_failures+1",
                    (source, iso(now_utc())),
                )

    def record_llm_call(  # noqa: PLR0917
        self,
        provider: str,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        latency_ms: int,
        ok: bool,
        error: str = "",
    ) -> None:
        con = self.connect()
        with self._lock, con:
            con.execute(
                "INSERT INTO llm_calls"
                "(ts,provider,model,prompt_tokens,completion_tokens,latency_ms,ok,error)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (
                    iso(now_utc()),
                    provider,
                    model,
                    prompt_tokens,
                    completion_tokens,
                    latency_ms,
                    1 if ok else 0,
                    error[:500],
                ),
            )

    def llm_stats(self, days: int = 7) -> dict[str, Any]:
        con = self.connect()
        row = con.execute(
            "SELECT COUNT(*), COALESCE(SUM(prompt_tokens+completion_tokens),0),"
            " COALESCE(AVG(latency_ms),0) FROM llm_calls WHERE ts >= date('now', ?)",
            (f"-{days} days",),
        ).fetchone()
        return {"calls": row[0] or 0, "tokens": row[1] or 0, "avg_latency_ms": round(row[2] or 0)}

    def add_dead_letter(self, kind: str, payload: str, reason: str) -> None:
        con = self.connect()
        with self._lock, con:
            con.execute(
                "INSERT INTO dead_letters(kind,payload,reason,ts) VALUES(?,?,?,?)",
                (kind, payload[:4000], reason[:500], iso(now_utc())),
            )

    # -- 向量检索（可选，纯 Python 余弦，零依赖） -------------------------
    def save_embedding(self, item_id: str, vec: list[float]) -> None:
        import struct

        con = self.connect()
        blob = struct.pack(f"<{len(vec)}f", *vec)
        with self._lock, con:
            con.execute(
                "INSERT OR REPLACE INTO item_embeddings(item_id,dim,vec) VALUES(?,?,?)",
                (item_id, len(vec), blob),
            )

    def search_vector(self, query_vec: list[float], limit: int = 20) -> list[tuple[str, float]]:
        """暴力余弦（数据量 < 10 万时足够；大规模换 sqlite-vec）。"""
        import struct

        con = self.connect()
        qn = math.sqrt(sum(x * x for x in query_vec)) or 1.0
        scored: list[tuple[str, float]] = []
        for item_id, dim, blob in con.execute("SELECT item_id,dim,vec FROM item_embeddings"):
            vec = list(struct.unpack(f"<{dim}f", blob))
            vn = math.sqrt(sum(x * x for x in vec)) or 1.0
            scored.append(
                (item_id, sum(a * b for a, b in zip(query_vec, vec, strict=False)) / (qn * vn))
            )
        scored.sort(key=lambda t: -t[1])
        return scored[:limit]

    def hybrid_search(
        self, query: str, query_vec: list[float] | None = None, limit: int = 40
    ) -> list[Item]:
        """FTS + 向量 RRF 融合（v2 新增；无向量时退化为 FTS）。"""
        fts = self.search_fts(query, limit=limit)
        if not query_vec:
            return fts
        vec_hits = dict(self.search_vector(query_vec, limit=limit))
        con = self.connect()
        # RRF: score = 1/(60+rank_fts) + 1/(60+rank_vec)
        scores: dict[str, float] = {}
        for rank, it in enumerate(fts):
            scores[it.id] = scores.get(it.id, 0.0) + 1.0 / (60 + rank)
        for rank, (iid, _sim) in enumerate(sorted(vec_hits.items(), key=lambda kv: -kv[1])):
            scores[iid] = scores.get(iid, 0.0) + 1.0 / (60 + rank)
        top_ids = sorted(scores, key=lambda k: -scores[k])[:limit]
        if not top_ids:
            return fts
        placeholders = ",".join("?" * len(top_ids))
        rows = con.execute(f"SELECT * FROM items WHERE id IN ({placeholders})", top_ids).fetchall()
        by_id = {r[0]: self._row_to_item(r) for r in rows}
        return [by_id[i] for i in top_ids if i in by_id]
