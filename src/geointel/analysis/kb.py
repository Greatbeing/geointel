"""知识库（KB）：机构 / 指标 / 术语三类词条，带来源校验与增量合并。

移植自 v1 `kb.py` 的核心纪律——**正确比全面重要**：

1. 模型只负责「从给定材料里抽取事实」，每条事实必须引用材料 ID。
2. **代码校验，不靠模型**：引用的 ID 必须存在；事实里的每个数字/日期必须出现在被引用原文里。
   不通过的事实直接丢弃；一条事实都不剩的词条不入库。
3. 备忘录是模型写的，**不能当事实出处**（只接受 `item:` 前缀）。
4. 已有词条只做增量合并，每次修改写 `kb_revisions`；涉及数值或改动过大标记「待复核」。

模块 A（本文件）：纯函数 + 存储 + 校验，零 LLM 依赖，可单测。
模块 B（`kb_draft.py`）：LLM 起草，交给本模块校验。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from geointel.core.store import Store, iso, now_utc
from geointel.core.utils import sha1, slugify_cjk

KINDS: dict[str, str] = {"org": "机构", "indicator": "指标", "term": "术语"}
MAX_NEW_PER_DAY = 10
REVIEW_CHANGE_RATIO = 0.5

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

# 数字按「独立记号」切分后再按数值比较，而不是裸子串匹配。
# v1 用子串匹配，有两个实测缺陷（见 tools/diff_v1_v2.py 的 kb.verify_fact 用例）：
#   1. 假阳性：事实写「降息 50bp」，原文只有「3.50%」——子串能匹配上，错的被放进知识库。
#   2. 假阴性：事实写「3.5%」，原文写「3.50%」——同一数值被判不通过，对的被丢掉。
# 现在：两边都抽成数值集合再比对，两个问题一起修掉。
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_WS_RE = re.compile(r"\s+")


def number_values(text: str) -> set[float]:
    """把文本里的数字抽成规范数值集合（3.50 与 3.5 视为同一个）。"""
    vals: set[float] = set()
    for raw in _NUM_RE.findall(text or ""):
        try:
            vals.add(round(float(raw), 6))
        except ValueError:
            continue
    return vals


# ---------------------------------------------------------------- 数据模型
@dataclass
class Fact:
    text: str
    src: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"text": self.text, "src": list(self.src)}


@dataclass
class Entry:
    slug: str
    kind: str
    title: str
    aliases: list[str] = field(default_factory=list)
    points: list[str] = field(default_factory=list)
    facts: list[Fact] = field(default_factory=list)
    fields: dict[str, str] = field(default_factory=dict)
    related: list[str] = field(default_factory=list)
    status: str = "ok"
    created: str = ""
    updated: str = ""

    @property
    def kind_zh(self) -> str:
        return KINDS.get(self.kind, self.kind)

    def to_row(self) -> tuple[Any, ...]:
        import json

        return (
            self.slug,
            self.kind,
            self.title,
            json.dumps(self.aliases, ensure_ascii=False),
            json.dumps(self.points, ensure_ascii=False),
            json.dumps([f.to_dict() for f in self.facts], ensure_ascii=False),
            json.dumps(self.fields, ensure_ascii=False),
            json.dumps(self.related, ensure_ascii=False),
            self.status,
        )

    @classmethod
    def from_row(cls, row: tuple[Any, ...]) -> Entry:
        import json

        return cls(
            slug=row[0],
            kind=row[1],
            title=row[2],
            aliases=json.loads(row[3] or "[]"),
            points=json.loads(row[4] or "[]"),
            facts=[Fact(**f) for f in json.loads(row[5] or "[]")],
            fields=json.loads(row[6] or "{}"),
            related=json.loads(row[7] or "[]"),
            status=row[8] or "ok",
            created=row[9] if len(row) > 9 else "",
            updated=row[10] if len(row) > 10 else "",
        )

    def to_dict_like(self) -> dict[str, Any]:
        """API 序列化（不含 created/updated 之外的内部字段）。"""
        return {
            "slug": self.slug,
            "kind": self.kind,
            "kind_zh": self.kind_zh,
            "title": self.title,
            "aliases": self.aliases,
            "points": self.points,
            "fields": self.fields,
            "related": self.related,
            "status": self.status,
            "facts": [{"text": f.text, "src": f.src} for f in self.facts],
            "created": self.created,
            "updated": self.updated,
        }

    def signature(self) -> str:
        """用于判定「改动过大」的内容指纹。"""
        blob = self.title + "".join(f.text for f in self.facts) + "".join(self.points)
        return sha1(blob)


# ---------------------------------------------------------------- 校验
def normalize(text: str) -> str:
    return _WS_RE.sub(" ", (text or "").lower())


def numbers_in(text: str) -> list[str]:
    return _NUM_RE.findall(text or "")


def verify_fact(fact: dict[str, Any] | Fact, sources: dict[str, str]) -> tuple[bool, str]:
    """纯字符串比对：引用必须存在，且事实里每个数字必须出现在被引用原文里。

    sources: {材料 ID: 原文}。只接受 `item:` 前缀（备忘录不算一手材料）。
    """
    data = fact.to_dict() if isinstance(fact, Fact) else (fact or {})
    text = str(data.get("text", "")).strip()
    src = [str(s).strip() for s in (data.get("src") or []) if isinstance(s, str)]
    # 模型常漏 "item:" 前缀：裸 ID 能对上材料就补全
    src = [("item:" + s) if s not in sources and ("item:" + s) in sources else s for s in src]

    if not text:
        return False, "empty"
    if not src:
        return False, "no source"
    missing = [s for s in src if s not in sources]
    if missing:
        return False, f"unknown source {missing[0]}"
    if any(not s.startswith("item:") for s in src):
        return False, "non-primary source"

    # 数值集合比对（不是裸子串）：假阳性与假阴性都收窄
    allowed = number_values(" ".join(sources[s] for s in src))
    for raw in _NUM_RE.findall(text):
        if len(raw) == 1:  # 单个数字（如「3 个」）误伤太多，跳过
            continue
        try:
            if round(float(raw), 6) not in allowed:
                return False, f"number {raw} not in source"
        except ValueError:
            continue
    return True, ""


def verify_entry(draft: dict[str, Any], sources: dict[str, str]) -> tuple[Entry | None, list[str]]:
    """过滤草稿：丢掉校验不过的事实与要点；一条事实都不剩则整条丢弃。"""
    kind = draft.get("kind")
    title = str(draft.get("title") or "").strip()
    if kind not in KINDS or not title:
        return None, ["bad kind/title"]

    dropped: list[str] = []
    facts: list[Fact] = []
    for raw in draft.get("facts") or []:
        ok, why = verify_fact(raw, sources)
        if ok:
            data = raw.to_dict() if isinstance(raw, Fact) else dict(raw)
            facts.append(Fact(text=str(data["text"]).strip(), src=list(dict.fromkeys(data["src"]))))
        else:
            dropped.append(why)
    if not facts:
        return None, dropped or ["no facts"]

    fact_blob = normalize(" ".join(f.text for f in facts))
    fact_numbers = number_values(fact_blob)

    # 要点与字段只能复述已校验事实里的数字（防二次编造）
    points: list[str] = []
    for raw_point in (draft.get("points") or [])[:3]:
        point = str(raw_point or "").strip()
        if not point:
            continue
        if all(len(n) == 1 or round(float(n), 6) in fact_numbers for n in _NUM_RE.findall(point)):
            points.append(point)
        else:
            dropped.append("point number unverified")

    def _safe_fields(raw_fields: dict[str, Any] | None) -> dict[str, str]:
        out: dict[str, str] = {}
        for k, raw_value in (raw_fields or {}).items():
            value = str(raw_value).strip() if isinstance(raw_value, str) else ""
            if value and all(
                len(n) == 1 or round(float(n), 6) in fact_numbers for n in _NUM_RE.findall(value)
            ):
                out[str(k)] = value
        return out

    status = "ok"
    if kind != "indicator":
        fields: dict[str, str] = {}  # 职能/上级等描述无出处可核，不收
    else:
        fields = _safe_fields(draft.get("fields"))
        status = "review"  # 指标口径来自模型，必须人工复核

    aliases = [
        str(a).strip() for a in draft.get("aliases") or [] if isinstance(a, str) and a.strip()
    ][:8]

    # 标题强制中文：没有中文就用别名里的中文顶上，英文名转别名
    if not _CJK_RE.search(title):
        zh = next((a for a in aliases if _CJK_RE.search(a)), None)
        if zh:
            aliases = [title] + [a for a in aliases if a != zh]
            title = zh

    related = [slugify_cjk(str(r)) for r in draft.get("related") or [] if isinstance(r, str)][:8]

    return Entry(
        slug=slugify_cjk(title),
        kind=kind,
        title=title,
        aliases=aliases,
        points=points,
        facts=facts,
        fields=fields,
        related=related,
        status=status,
    ), dropped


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


# ---------------------------------------------------------------- 检索/关联
def link_table(entries: list[Entry], href_base: str = "") -> dict[str, str]:
    """词条标题/别名 → 页面链接（渲染时把正文里的机构名自动挂链接）。"""
    table: dict[str, str] = {}
    for e in entries:
        url = f"{href_base}kb-{e.slug}.html"
        for name in [e.title, *e.aliases]:
            if name and len(name) >= 2:
                table[name] = url
    return dict(sorted(table.items(), key=lambda kv: -len(kv[0])))


def linkify(body_html: str, table: dict[str, str], limit: int = 1) -> str:
    """给正文里的首次出现的词条名加链接；每页每个词条只链一次，避免满屏蓝字。"""
    counts: dict[str, int] = {}
    for name, url in table.items():
        if counts.get(name, 0) >= limit:
            continue
        # 只在标签外替换：用简单分块，避免破坏已有 <a>
        parts = re.split(r"(<[^>]+>)", body_html)
        for i, part in enumerate(parts):
            if part.startswith("<"):
                continue
            if name in part and counts.get(name, 0) < limit:
                parts[i] = part.replace(name, f'<a href="{url}" class="kb-link">{name}</a>', 1)
                counts[name] = counts.get(name, 0) + 1
        body_html = "".join(parts)
    return body_html
