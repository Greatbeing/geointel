"""知识库存储层：写入 / 增量合并 / 修订历史 / 复核状态。

校验逻辑在 `kb.py`（纯函数），这里只负责落库与合并策略。
"""

from __future__ import annotations

from typing import Any

from geointel.analysis.kb import (
    MAX_NEW_PER_DAY,
    Entry,
    numbers_in,
    verify_entry,
)
from geointel.core.store import Store, iso, now_utc

SCHEMA = """
CREATE TABLE IF NOT EXISTS kb_entries (
  slug TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL,
  aliases TEXT NOT NULL DEFAULT '[]', points TEXT NOT NULL DEFAULT '[]',
  facts TEXT NOT NULL DEFAULT '[]', fields TEXT NOT NULL DEFAULT '{}',
  related TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL DEFAULT 'ok',
  created TEXT NOT NULL, updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kb_revisions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, slug TEXT NOT NULL, reason TEXT,
  diff TEXT, ts TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_kb_kind ON kb_entries(kind);
CREATE INDEX IF NOT EXISTS idx_kb_rev_slug ON kb_revisions(slug);
"""

REVIEW_CHANGE_RATIO = 0.5


# ---------------------------------------------------------------- 存储
class KnowledgeBase:
    """KB 读写门面（复用主 Store 的连接与迁移）。"""

    def __init__(self, store: Store) -> None:
        self.store = store
        con = store.connect()
        with store._lock, con:  # noqa: SLF001 - 同一把写锁，避免并发写冲突
            con.executescript(SCHEMA)

    def get(self, slug: str) -> Entry | None:
        row = (
            self.store.connect()
            .execute(
                "SELECT slug,kind,title,aliases,points,facts,fields,related,status,created,updated"
                " FROM kb_entries WHERE slug=?",
                (slug,),
            )
            .fetchone()
        )
        return Entry.from_row(row) if row else None

    def all(self, kind: str | None = None) -> list[Entry]:
        sql = (
            "SELECT slug,kind,title,aliases,points,facts,fields,related,status,created,updated"
            " FROM kb_entries"
        )
        args: tuple[Any, ...] = ()
        if kind:
            sql += " WHERE kind=?"
            args = (kind,)
        sql += " ORDER BY kind, title"
        rows = self.store.connect().execute(sql, args).fetchall()
        return [Entry.from_row(r) for r in rows]

    def save(self, entry: Entry, reason: str = "", previous: Entry | None = None) -> Entry:
        """写入 + 记修订。改动过大或数值变化 → 标记待复核。"""
        now = iso(now_utc())
        entry.updated = now
        entry.created = (previous.created if previous else "") or now
        if previous and previous.signature() != entry.signature():
            changed_nums = set(numbers_in(" ".join(f.text for f in previous.facts))) != set(
                numbers_in(" ".join(f.text for f in entry.facts))
            )
            # 数值变化，或事实被砍掉一半以上 → 必须人工复核
            retention = len(entry.facts) / max(len(previous.facts), 1)
            if changed_nums or retention <= REVIEW_CHANGE_RATIO:
                entry.status = "review"

        con = self.store.connect()
        with self.store._lock, con:  # noqa: SLF001
            con.execute(
                "INSERT INTO kb_entries"
                "(slug,kind,title,aliases,points,facts,fields,related,status,created,updated)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(slug) DO UPDATE SET kind=excluded.kind,title=excluded.title,"
                " aliases=excluded.aliases,points=excluded.points,facts=excluded.facts,"
                " fields=excluded.fields,related=excluded.related,status=excluded.status,"
                " updated=excluded.updated",
                entry.to_row() + (entry.created, entry.updated),
            )
            con.execute(
                "INSERT INTO kb_revisions(slug,reason,diff,ts) VALUES(?,?,?,?)",
                (entry.slug, reason, f"facts={len(entry.facts)}", now),
            )
        return entry

    def revisions(self, slug: str) -> list[dict[str, Any]]:
        rows = (
            self.store.connect()
            .execute(
                "SELECT reason,diff,ts FROM kb_revisions WHERE slug=? ORDER BY id DESC", (slug,)
            )
            .fetchall()
        )
        return [{"reason": r[0], "diff": r[1], "ts": r[2]} for r in rows]

    def mark_reviewed(self, slug: str) -> bool:
        con = self.store.connect()
        with self.store._lock, con:  # noqa: SLF001
            cur = con.execute(
                "UPDATE kb_entries SET status='ok', updated=? WHERE slug=?",
                (iso(now_utc()), slug),
            )
        return bool(cur.rowcount)

    def merge(self, old: Entry, new: Entry) -> Entry:
        """增量合并：事实按文本去重，别名/要点/关联取并集，字段以新值覆盖。"""
        seen = {f.text for f in old.facts}
        merged_facts = list(old.facts) + [f for f in new.facts if f.text not in seen]
        merged = Entry(
            slug=old.slug,
            kind=new.kind or old.kind,
            title=new.title or old.title,
            aliases=list(dict.fromkeys(old.aliases + new.aliases)),
            points=list(dict.fromkeys(old.points + new.points))[:6],
            facts=merged_facts,
            fields={**old.fields, **new.fields},
            related=list(dict.fromkeys(old.related + new.related))[:12],
            status=old.status,
        )
        return merged

    def ingest(
        self, drafts: list[dict[str, Any]], sources: dict[str, str], max_new: int = MAX_NEW_PER_DAY
    ) -> dict[str, Any]:
        """校验 + 合并 + 入库。返回统计，供 CLI/管线报告。"""
        stats: dict[str, Any] = {
            "accepted": 0,
            "rejected": 0,
            "merged": 0,
            "reasons": {},
            "slugs": [],
        }
        existing = {e.slug for e in self.all()}
        new_count = 0
        for draft in drafts:
            entry, dropped = verify_entry(draft, sources)
            for why in dropped:
                stats["reasons"][why] = stats["reasons"].get(why, 0) + 1
            if entry is None:
                stats["rejected"] += 1
                continue
            old = self.get(entry.slug)
            if old is None:
                if new_count >= max_new:
                    stats["rejected"] += 1
                    stats["reasons"]["daily_new_cap"] = stats["reasons"].get("daily_new_cap", 0) + 1
                    continue
                self.save(entry, reason="new")
                new_count += 1
                stats["accepted"] += 1
            else:
                self.save(self.merge(old, entry), reason="merge", previous=old)
                stats["merged"] += 1
            stats["slugs"].append(entry.slug)
        stats["total_existing"] = len(existing)
        return stats
