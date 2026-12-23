#!/usr/bin/env python3
"""store.py — SQLite 存储层：条目、FTS 检索、统计。

零依赖，只用标准库。数据库默认 <仓库>/data/intel.db，可用 GEOINTEL_DB 覆盖。
"""
import log
import os
import sqlite3
from datetime import datetime, timedelta, timezone

# 默认放在仓库自己的 data/ 下；云机上仓库即 /data/workspace/geointel，路径与旧版一致
DB = os.environ.get("GEOINTEL_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "intel.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
  id        TEXT PRIMARY KEY,
  source    TEXT NOT NULL,
  region    TEXT,
  category  TEXT,
  title     TEXT NOT NULL,
  link      TEXT,
  summary   TEXT,
  published TEXT,
  fetched   TEXT NOT NULL,
  weight    REAL DEFAULT 1.0
);
CREATE INDEX IF NOT EXISTS idx_items_published ON items(published);
CREATE INDEX IF NOT EXISTS idx_items_category  ON items(category);
CREATE INDEX IF NOT EXISTS idx_items_source    ON items(source);
CREATE VIRTUAL TABLE IF NOT EXISTS items_fts
  USING fts5(id UNINDEXED, title, summary, tokenize='unicode61');
-- 市场硬数据（Week 2）：利率/汇率等数值序列，来源 FRED / ECB / Frankfurter。
-- 主键 (series, date)：同一序列同一日期只留最新一次抓取的值。
CREATE TABLE IF NOT EXISTS market_series (
  series     TEXT NOT NULL,
  date       TEXT NOT NULL,
  value      REAL NOT NULL,
  source     TEXT,
  fetched_at TEXT NOT NULL,
  PRIMARY KEY (series, date)
);
CREATE INDEX IF NOT EXISTS idx_market_series ON market_series(series, date);
-- 结构化证据层（claims）：从条目原文抽出的数字断言（数字+单位+上下文）。
-- 一次提炼、多处复用：digest/memo/周报不再各自把原文送一遍模型。
CREATE TABLE IF NOT EXISTS claims (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  item_id   TEXT NOT NULL,
  value     REAL NOT NULL,
  unit      TEXT,
  context   TEXT,
  source    TEXT,
  published TEXT,
  created   TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_claims_unique
  ON claims(item_id, value, unit, context);
CREATE INDEX IF NOT EXISTS idx_claims_published ON claims(published);
"""

# ---- schema 迁移 -------------------------------------------------------------
# 机制取自 PR #68 的 core/store.py（改用本仓库的模块级函数式写法）：
# 用 SQLite 自带的 PRAGMA user_version 记版本号，不引入迁移框架。
# 每次 connect() 读一次版本，落后就补建；全部 CREATE ... IF NOT EXISTS，可重复执行。
SCHEMA_VERSION = 2

SCHEMA_V2 = """
-- v2：LLM 调用账本 / 采集水位 / 死信队列
CREATE TABLE IF NOT EXISTS llm_calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, provider TEXT,
  model TEXT, prompt_tokens INTEGER DEFAULT 0, completion_tokens INTEGER DEFAULT 0,
  latency_ms INTEGER DEFAULT 0, ok INTEGER DEFAULT 1, error TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_llm_calls_ts ON llm_calls(ts);
CREATE TABLE IF NOT EXISTS source_watermarks (
  source TEXT PRIMARY KEY, etag TEXT, last_fetched TEXT, last_ok TEXT,
  consecutive_failures INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS dead_letters (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, payload TEXT, reason TEXT, ts TEXT
);
"""


def _migrate(con):
    """按 user_version 补建表。老库自动升级，不需要手工 ALTER。"""
    ver = con.execute("PRAGMA user_version").fetchone()[0]
    if ver < SCHEMA_VERSION:
        con.executescript(SCHEMA_V2)
        con.execute("PRAGMA user_version=%d" % SCHEMA_VERSION)
        con.commit()


def now_utc():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    con = sqlite3.connect(DB, timeout=30)
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    _migrate(con)
    return con


def upsert_many(items):
    """items: list of dict(id, source, region, category, title, link, summary, published, weight)"""
    con = connect()
    try:
        fetched = iso(now_utc())
        new = 0
        with con:
            for it in items:
                cur = con.execute(
                    "INSERT OR IGNORE INTO items"
                    "(id,source,region,category,title,link,summary,published,fetched,weight)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (it["id"], it["source"], it.get("region", ""), it.get("category", ""),
                     it["title"], it.get("link", ""), it.get("summary", ""),
                     it.get("published") or fetched, fetched, float(it.get("weight", 1.0))),
                )
                if cur.rowcount:
                    new += 1
                    con.execute(
                        "INSERT INTO items_fts(id,title,summary) VALUES(?,?,?)",
                        (it["id"], it["title"], it.get("summary", "")),
                    )
    finally:
        con.close()
    return new


def recent(hours=24, limit=400):
    """时间窗内的条目，按 published 倒序。

    limit=None 表示不截断：digest 要用整个 24h 窗口做选择。
    之前固定 limit=600 时，按时间倒序截断实际只覆盖了 15.5 小时
    （实测窗口 949 条 → 只看 600 条），漏掉的 349 条永远没见过。
    """
    since = iso(now_utc() - timedelta(hours=hours))
    sql = ("SELECT id,source,region,category,title,link,summary,published,weight"
           " FROM items WHERE published >= ? ORDER BY published DESC")
    params = [since]
    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)
    con = connect()
    try:
        rows = con.execute(sql, tuple(params)).fetchall()
    finally:
        con.close()
    return [dict(zip(("id", "source", "region", "category", "title", "link",
                      "summary", "published", "weight"), r)) for r in rows]


def by_category(category, limit=80, days=180):
    """某分类下的条目，按发布时间从新到旧。

    板块页不能用全站时间窗：高频源（聚合类）一天几百条，会把 limit 挤满，
    低频但重要的源（机构发布）就被截断在窗口之外。按分类直查才不会漏。
    """
    since = iso(now_utc() - timedelta(days=days))
    con = connect()
    try:
        rows = con.execute(
            "SELECT id,source,region,category,title,link,summary,published,weight"
            " FROM items WHERE category=? AND published >= ?"
            " ORDER BY published DESC LIMIT ?",
            (category, since, limit),
        ).fetchall()
    finally:
        con.close()
    return [dict(zip(("id", "source", "region", "category", "title", "link",
                      "summary", "published", "weight"), r)) for r in rows]


def window(days=30, limit=800, categories=None):
    """时间窗内的条目，可按分类收窄。categories 为空则等价于 recent()。"""
    since = iso(now_utc() - timedelta(days=days))
    sql = ("SELECT id,source,region,category,title,link,summary,published,weight"
           " FROM items WHERE published >= ?")
    params = [since]
    if categories:
        sql += " AND category IN (%s)" % ",".join("?" * len(categories))
        params.extend(categories)
    sql += " ORDER BY published DESC LIMIT ?"
    params.append(limit)
    con = connect()
    try:
        rows = con.execute(sql, tuple(params)).fetchall()
    finally:
        con.close()
    return [dict(zip(("id", "source", "region", "category", "title", "link",
                      "summary", "published", "weight"), r)) for r in rows]


def between(start, end, limit=1500, categories=None):
    """按发布日区间取条目（含端点）。事件结算要用它：window() 只能从今天往回数，
    查不到已经过去的事件窗口。"""
    sql = ("SELECT id,source,region,category,title,link,summary,published,weight"
           " FROM items WHERE published >= ? AND published <= ?")
    params = [str(start)[:10], str(end)[:10] + "T23:59:59"]
    if categories:
        sql += " AND category IN (%s)" % ",".join("?" * len(categories))
        params.extend(categories)
    sql += " ORDER BY published DESC LIMIT ?"
    params.append(limit)
    con = connect()
    try:
        rows = con.execute(sql, tuple(params)).fetchall()
    finally:
        con.close()
    if len(rows) >= limit:
        # 截断必须留痕：事件结算曾因 limit 太小而把「事件当天」的条目整段切掉，
        # 结果被误判成「这件事没发生」——静默截断是最难查的一类错。
        log.warn("store.between_truncated", start=str(start)[:10], end=str(end)[:10],
                 limit=limit)
    return [dict(zip(("id", "source", "region", "category", "title", "link",
                      "summary", "published", "weight"), r)) for r in rows]


# 几乎在哪都出现的泛词：只靠它们命中没有信息量，权重压低，避免把无关条目顶上来。
GENERIC_TERMS = frozenset({
    "loan", "loans", "lending", "financing", "credit", "funding",
    "rate", "rates", "growth", "data", "trade", "market", "bank", "policy", "index",
})
# 兜底补齐只允许从这些分类里取：世界/科技/科学/安全类条目再高权重也与决策问题无关，
# 曾经就是它们把与问题无关的新闻（Rust 编译器、Video QA 论文）塞进备忘录材料。
FALLBACK_CATEGORIES = ("ifi", "macro_policy", "finance", "official", "amro",
                       "asean3", "policy", "trade")


def weighted_terms(query):
    """[(term, weight, source)]：问题里原样出现的英文词 weight=3（literal），
    词典扩展词 weight=1（lexicon），泛词统一压到 0.4。去重时 literal 优先。"""
    out, seen = [], {}
    for t in "".join(c if (c.isascii() and c.isalnum()) else " " for c in query).split():
        if len(t) >= 2 and not t.isdigit():
            k = t.lower()
            if k not in seen:
                seen[k] = len(out)
                out.append([t, 3.0, "literal"])
    for zh, ens in LEXICON.items():
        if zh in query:
            for t in ens:
                k = t.lower()
                if k not in seen:
                    seen[k] = len(out)
                    out.append([t, 1.0, "lexicon"])
    for item in out:
        if item[0].lower() in GENERIC_TERMS:
            item[1] = 0.4
    return [(t, w, s) for t, w, s in out]


def rerank(rows, terms):
    """按加权命中重排：标题命中按全权、摘要命中半权；同分保持 FTS 原序（稳定排序）。"""
    def score(it):
        title = (it.get("title") or "").lower()
        summary = (it.get("summary") or "").lower()
        s = 0.0
        for term, w, _src in terms:
            tl = term.lower()
            if tl in title:
                s += w
            elif tl in summary:
                s += w * 0.5
        return s
    return sorted(rows, key=lambda it: -score(it))


def search(query, limit=40, days=30, categories=None):
    since = iso(now_utc() - timedelta(days=days))
    con = connect()
    try:
        wterms = weighted_terms(query)
        terms = [t for t, _w, _s in wterms]
        rows, seen_ids = [], set()
        if terms:
            # 不再截断到 24 个词：真实问题常扩出 28–38 个词，硬截断会把排在后面的
            # 核心词（FX、USD、climate finance）静默丢掉。分块查询再合并，绕开 FTS 限制。
            for i in range(0, len(terms), 40):
                chunk = terms[i:i + 40]
                match = " OR ".join(f'"{t}"' for t in chunk)
                try:
                    got = con.execute(
                        "SELECT i.id,i.source,i.region,i.category,i.title,i.link,i.summary,i.published,i.weight"
                        " FROM items_fts f JOIN items i ON i.id=f.id"
                        " WHERE items_fts MATCH ? AND i.published >= ?"
                        " ORDER BY rank LIMIT ?",
                        (match, since, limit),
                    ).fetchall()
                except sqlite3.OperationalError as exc:
                    # 不能把「检索坏了」伪装成「没搜到」：调用方（decide）会拿兜底材料
                    # 照样写出一份备忘录，事后无法分辨是材料少还是 FTS 坏了。
                    # MATCH 语法不会因词而错，能走到这里的只有库损坏/FTS 表缺失。
                    log.error("store.fts_failed", error=str(exc)[:200], chunk=len(chunk))
                    got = []
                for r in got:
                    if r[0] not in seen_ids:
                        seen_ids.add(r[0])
                        rows.append(dict(zip(("id", "source", "region", "category", "title",
                                                "link", "summary", "published", "weight"), r)))
        rows = rerank(rows, wterms)[:limit]
        for r in rows:
            r["fallback"] = False
            r["matched"] = True
        # 相关性兜底：只有 FTS 命中太少时才补，且只从白名单分类、且必须共享至少一个
        # 非泛词的检索词。宁可少给材料，也不拿无关高权重条目凑数——那会污染备忘录输入，
        # 模型还会一本正经地引用它们。补进来的条目打 fallback=True 便于事后审计。
        if len(rows) < min(limit, 12):
            cats = tuple(categories) if categories else FALLBACK_CATEGORIES
            strong = [t.lower() for t, w, _s in wterms if w >= 1.0]
            have = {r["id"] for r in rows}
            per_source = {}
            for r in rows:
                per_source[r["source"]] = per_source.get(r["source"], 0) + 1
            extra = []
            q = ",".join("?" * len(cats))
            for tup in con.execute(
                "SELECT id,source,region,category,title,link,summary,published,weight"
                " FROM items WHERE published >= ? AND category IN (%s)"
                " ORDER BY weight DESC, published DESC LIMIT ?" % q,
                (since, *cats, limit * 8),
            ):
                row = dict(zip(("id", "source", "region", "category", "title",
                                "link", "summary", "published", "weight"), tup))
                if row["id"] in have or per_source.get(row["source"], 0) >= 3:
                    continue
                blob = ((row.get("title") or "") + " " + (row.get("summary") or "")).lower()
                if not any(t in blob for t in strong):
                    continue
                row["fallback"] = True
                row["matched"] = False
                per_source[row["source"]] = per_source.get(row["source"], 0) + 1
                extra.append(row)
                have.add(row["id"])
                if len(rows) + len(extra) >= limit:
                    break
            rows = rows + extra
    finally:
        con.close()
    return rows


# 中文决策问题 → 英文检索词。语料全是英文 RSS，没有这层映射，中文问题在 FTS 里
# 几乎必然零命中，只能退化成「最近 40 条」，材料会严重偏科。
LEXICON = {
    "半导体": ["semiconductor", "chip", "chips", "foundry"],
    "芯片": ["chip", "chips", "semiconductor"],
    "台积电": ["TSMC", "Taiwan Semiconductor"],
    "晶圆": ["wafer", "foundry"],
    "代工": ["foundry"],
    "亚利桑那": ["Arizona"],
    "产能": ["capacity", "production"],
    "爬坡": ["ramp", "ramp-up", "ramp up"],
    "良率": ["yield"],
    "出口管制": ["export control", "export controls", "entity list", "restriction"],
    "管制": ["control", "restriction", "sanction"],
    "关税": ["tariff", "tariffs", "trade war"],
    "贸易": ["trade", "tariff", "export"],
    "稀土": ["rare earth", "rare earths", "critical minerals"],
    "制裁": ["sanction", "sanctions"],
    "供应链": ["supply chain", "supply chains"],
    "能源": ["energy", "oil", "gas", "LNG"],
    "石油": ["oil", "crude", "OPEC"],
    "天然气": ["gas", "LNG"],
    "通胀": ["inflation", "CPI"],
    "利率": ["interest rate", "rates", "central bank"],
    "央行": ["central bank", "Fed", "ECB", "PBOC"],
    "降息": ["rate cut", "easing"],
    "加息": ["rate hike", "tightening"],
    "汇率": ["currency", "exchange rate", "yuan", "dollar"],
    "债务": ["debt", "bond", "yield"],
    "股市": ["stocks", "equities", "market"],
    "房地产": ["property", "real estate", "housing"],
    "人工智能": ["AI", "artificial intelligence"],
    "大模型": ["AI model", "LLM", "artificial intelligence"],
    "算力": ["compute", "data center", "GPU"],
    "数据中心": ["data center", "datacenter"],
    "台海": ["Taiwan", "Taiwan Strait"],
    "台湾": ["Taiwan"],
    "中国": ["China", "Chinese", "Beijing"],
    "美国": ["US", "United States", "Washington"],
    "欧洲": ["Europe", "EU", "European"],
    "日本": ["Japan", "Japanese", "Tokyo"],
    "印度": ["India", "Indian"],
    "俄乌": ["Ukraine", "Russia", "Putin"],
    "俄罗斯": ["Russia", "Putin", "Kremlin"],
    "乌克兰": ["Ukraine", "Kyiv"],
    "中东": ["Middle East", "Israel", "Iran"],
    "伊朗": ["Iran", "Tehran"],
    "以色列": ["Israel", "Netanyahu", "Gaza"],
    "选举": ["election", "vote", "electoral"],
    "监管": ["regulator", "regulation", "antitrust"],
    "移民": ["immigration", "migrant", "border"],
    "气候": ["climate", "emissions", "COP"],
    "战争": ["war", "conflict", "military"],
    "军费": ["defense spending", "military budget"],
    "网络安全": ["cyber", "cybersecurity", "hack"],
    "数据": ["data", "privacy"],
    "汽车": ["auto", "car", "EV"],
    "电池": ["battery", "EV", "lithium"],
    "航运": ["shipping", "freight", "Red Sea"],
    # 国际金融组织与多边开发银行（IFI / MDB）
    "世界银行": ["World Bank", "IBRD", "IDA"],
    "世行": ["World Bank", "IBRD", "IDA"],
    "亚洲开发银行": ["Asian Development Bank", "ADB"],
    "亚行": ["ADB", "Asian Development Bank"],
    "亚投行": ["AIIB", "Asian Infrastructure Investment Bank"],
    "新开发银行": ["New Development Bank", "NDB"],
    "农发基金": ["IFAD"],
    "国际货币基金组织": ["IMF", "International Monetary Fund"],
    "基金组织": ["IMF"],
    "国际清算银行": ["BIS", "Bank for International Settlements"],
    "金融稳定理事会": ["FSB", "Financial Stability Board"],
    "多边开发银行": ["multilateral development bank", "MDB", "World Bank", "ADB", "AIIB"],
    "多边机构": ["multilateral", "MDB", "World Bank", "ADB", "IMF"],
    "国际金融组织": ["World Bank", "ADB", "AIIB", "IMF", "MDB"],
    "经合组织": ["OECD"],
    "世贸组织": ["WTO"],
    # 央行、利率与汇率
    "美联储": ["Federal Reserve", "Fed", "FOMC"],
    "欧央行": ["ECB", "European Central Bank"],
    "日央行": ["Bank of Japan", "BOJ"],
    "英央行": ["Bank of England", "BOE"],
    "人行": ["PBOC", "People's Bank of China"],
    "基准利率": ["SOFR", "EURIBOR", "policy rate", "benchmark rate"],
    "利率转换": ["interest rate conversion", "fixed rate", "floating rate", "SOFR"],
    "货币转换": ["currency conversion", "hedging", "FX"],
    "利差": ["spread", "yield spread", "interest rate differential"],
    "收益率": ["yield", "Treasury yield", "bond yield"],
    "国债": ["Treasury", "sovereign bond", "government bond"],
    "美元": ["dollar", "USD", "DXY"],
    "欧元": ["euro", "EUR", "EURIBOR"],
    "日元": ["yen", "JPY", "BOJ"],
    "人民币": ["yuan", "renminbi", "CNY", "RMB"],
    "特别提款权": ["SDR", "Special Drawing Rights"],
    "外汇": ["FX", "foreign exchange", "currency"],
    "资本流动": ["capital flows", "cross-border", "portfolio flows"],
    # 主权债务、财政与多边规则合规
    "主权担保": ["sovereign guarantee", "sovereign-backed", "sovereign loan"],
    "主权": ["sovereign", "sovereign debt", "sovereign credit"],
    "主权债务": ["sovereign debt", "public debt", "debt sustainability"],
    "债务可持续": ["debt sustainability", "DSF", "debt distress"],
    "外债": ["external debt", "foreign currency debt"],
    "外币": ["foreign currency", "FX", "dollar", "euro", "yen"],
    "转贷": ["on-lending", "sub-loan", "sovereign loan"],
    "贷款": ["loan", "lending", "financing", "credit facility"],
    "融资": ["financing", "funding", "credit"],
    "财政": ["fiscal", "public finance", "budget", "Ministry of Finance"],
    "地方债": ["local government debt", "municipal debt", "subnational debt"],
    "信用评级": ["credit rating", "sovereign rating", "Moody's", "Fitch", "S&P"],
    "环社框架": ["Environmental and Social Framework", "ESF", "safeguards"],
    "环境与社会": ["environmental and social", "safeguards", "ESF"],
    "采购": ["procurement", "bidding", "tender"],
    "合规": ["compliance", "safeguards", "governance"],
    "气候融资": ["climate finance", "green finance", "climate adaptation"],
    "绿色基建": ["green infrastructure", "sustainable infrastructure", "clean energy"],
    "绿色金融": ["green finance", "green bond", "sustainable finance"],
    "转型金融": ["transition finance", "energy transition"],
    "基础设施": ["infrastructure", "project finance"],
    "紧缩": ["tightening", "rate hike", "financial conditions"],
    "金融条件": ["financial conditions", "liquidity", "tightening"],
    "绩效评估": ["performance evaluation", "project evaluation"],
    "重组": ["debt restructuring", "restructuring"],
}


def expand(query):
    """把中文问题扩成英文检索词；保留英文原词与缩写，过滤纯中文串避免挤占 FTS 配额。

    实现走 weighted_terms，保证顺序与去重逻辑只有一份；需要权重时用 weighted_terms。
    """
    return [t for t, _w, _s in weighted_terms(query)]


def stats():
    con = connect()
    try:
        total = con.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        since = iso(now_utc() - timedelta(hours=24))
        day = con.execute("SELECT COUNT(*) FROM items WHERE published >= ?", (since,)).fetchone()[0]
        by_cat = con.execute(
            "SELECT category, COUNT(*) FROM items WHERE published >= ? GROUP BY category"
            " ORDER BY 2 DESC", (since,)).fetchall()
    finally:
        con.close()
    return {"total": total, "last_24h": day, "by_category": by_cat}


# ---- 市场硬数据（Week 2）----

def upsert_market(rows):
    """写入市场序列行。rows: list of dict(series, date, value, source)。
    返回写入/更新的行数。"""
    con = connect()
    try:
        fetched = iso(now_utc())
        n = 0
        with con:
            for r in rows:
                cur = con.execute(
                    "INSERT OR REPLACE INTO market_series"
                    "(series,date,value,source,fetched_at) VALUES(?,?,?,?,?)",
                    (r["series"], r["date"], float(r["value"]),
                     r.get("source", ""), fetched),
                )
                n += cur.rowcount
    finally:
        con.close()
    return n


def latest_market(series_ids=None):
    """每个序列的最新一行：{series: {"date":..., "value":..., "source":...}}。
    不传 series_ids 则返回全部序列的最新值。"""
    con = connect()
    try:
        if series_ids:
            q = ",".join("?" for _ in series_ids)
            rows = con.execute(
                f"SELECT series,date,value,source FROM market_series"
                f" WHERE series IN ({q}) ORDER BY date DESC",
                tuple(series_ids)).fetchall()
        else:
            rows = con.execute(
                "SELECT series,date,value,source FROM market_series"
                " ORDER BY date DESC").fetchall()
    finally:
        con.close()
    out = {}
    for s, d, v, src in rows:
        if s not in out:
            out[s] = {"date": d, "value": v, "source": src}
    return out


def market_history(series, limit=60):
    """某序列最近 limit 条 (date, value)，按日期从新到旧。"""
    con = connect()
    try:
        rows = con.execute(
            "SELECT date,value FROM market_series WHERE series=? ORDER BY date DESC LIMIT ?",
            (series, limit)).fetchall()
    finally:
        con.close()
    return [(d, v) for d, v in rows]


# 月度序列保留更久：同比需要 12 个月前的点，再留一年的余量
MONTHLY_KEEP_DAYS = 730
MONTHLY_SERIES = ("CPILFESL", "PCEPILFE", "UNRATE")


def prune_market(days=180, monthly_days=None):
    """删掉超过 days 天的市场旧行，控制库增长。返回删除行数。

    月度序列（见 MONTHLY_SERIES）按 monthly_days（默认 730 天）保留：
    它们一年只有 12 行，但同比要回看 12 个月，按日线阈值裁会把去年同期删掉。"""
    monthly_days = monthly_days or MONTHLY_KEEP_DAYS
    con = connect()
    try:
        n = 0
        with con:
            cutoff = (now_utc() - timedelta(days=days)).strftime("%Y-%m-%d")
            if len(MONTHLY_SERIES) == 1:
                not_monthly = "series <> ?"
                params = (MONTHLY_SERIES[0], cutoff)
            else:
                not_monthly = "series NOT IN (%s)" % ",".join("?" * len(MONTHLY_SERIES))
                params = MONTHLY_SERIES + (cutoff,)
            cur = con.execute("DELETE FROM market_series WHERE " + not_monthly + " AND date < ?", params)
            n = cur.rowcount
            cutoff_m = (now_utc() - timedelta(days=monthly_days)).strftime("%Y-%m-%d")
            cur = con.execute("DELETE FROM market_series WHERE series IN (%s) AND date < ?"
                              % ",".join("?" * len(MONTHLY_SERIES)), MONTHLY_SERIES + (cutoff_m,))
            n += cur.rowcount
    finally:
        con.close()
    return n


# ---- LLM 调用账本 ------------------------------------------------------------
# 实现取自 PR #68 的 Store.record_llm_call / llm_stats。
# 账本是回答「这个月花了多少 token、哪个模型最稳」的唯一依据；
# 没有它，成本与模型质量都只能靠猜。

def record_llm_call(provider, model, prompt_tokens, completion_tokens,
                    latency_ms, ok, error=""):
    """记一次 LLM 调用（成功与失败都记，失败原因截断到 500 字）。"""
    con = connect()
    try:
        with con:
            con.execute(
                "INSERT INTO llm_calls"
                "(ts,provider,model,prompt_tokens,completion_tokens,latency_ms,ok,error)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (iso(now_utc()), provider or "", model or "",
                 int(prompt_tokens or 0), int(completion_tokens or 0),
                 int(latency_ms or 0), 1 if ok else 0, (error or "")[:500]))
    finally:
        con.close()


def llm_stats(days=7):
    """近 days 天的调用数、token 总量、平均延迟、失败数，以及按模型拆分。"""
    days = max(1, int(days))
    since = "-%d days" % days
    con = connect()
    try:
        row = con.execute(
            "SELECT COUNT(*),"
            " COALESCE(SUM(prompt_tokens+completion_tokens),0),"
            " COALESCE(AVG(latency_ms),0),"
            " COALESCE(SUM(CASE WHEN ok=0 THEN 1 ELSE 0 END),0)"
            " FROM llm_calls WHERE ts >= date('now', ?)", (since,)).fetchone()
        per_model = con.execute(
            "SELECT model, COUNT(*),"
            " COALESCE(SUM(prompt_tokens+completion_tokens),0),"
            " COALESCE(SUM(CASE WHEN ok=0 THEN 1 ELSE 0 END),0)"
            " FROM llm_calls WHERE ts >= date('now', ?)"
            " GROUP BY model ORDER BY 3 DESC", (since,)).fetchall()
    finally:
        con.close()
    return {
        "days": days,
        "calls": row[0] or 0,
        "tokens": row[1] or 0,
        "avg_latency_ms": round(row[2] or 0),
        "failures": row[3] or 0,
        "by_model": [{"model": m or "", "calls": c, "tokens": t, "failures": f}
                     for m, c, t, f in per_model],
    }


# ---- 死信队列（实现取自 PR #68 的 Store.add_dead_letter）---------------------
# 用途：修复重试也救不回来的结构化输出，把原始片段留证，别让它无声消失。

def add_dead_letter(kind, payload, reason=""):
    """记一条死信：kind 如 'llm.structured_output'，payload 为原始输出片段。"""
    con = connect()
    try:
        with con:
            con.execute(
                "INSERT INTO dead_letters(kind,payload,reason,ts) VALUES(?,?,?,?)",
                (str(kind or "")[:80], str(payload or "")[:4000],
                 str(reason or "")[:500], iso(now_utc())))
    finally:
        con.close()


def dead_letter_count(days=7):
    """近 days 天的死信条数（自检与排障用）。"""
    days = max(1, int(days))
    con = connect()
    try:
        return con.execute(
            "SELECT COUNT(*) FROM dead_letters WHERE ts >= date('now', ?)",
            ("-%d days" % days,)).fetchone()[0] or 0
    finally:
        con.close()
