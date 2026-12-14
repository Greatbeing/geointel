"""pillar / lens 分类法：统一口径、关键词映射、过滤。

v1 taxonomy.py 的语义保留并类型化：
- 8 条宏观主线（Pillar），每条有中英关键词组
- 10+3 东南亚透镜（lens），按国家/议题过滤
- 不迁移老数据：未知 pillar 视为 offtopic
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from geointel.core.models import Item, Pillar

PILLARS: dict[Pillar, dict[str, object]] = {
    Pillar.MONETARY: {
        "name_zh": "货币政策",
        "name_en": "Monetary Policy",
        "keywords": [
            "fed",
            "fomc",
            "ecb",
            "boj",
            "pboc",
            "rate cut",
            "rate hike",
            "hike",
            "cut",
            "quantitative",
            "qe",
            "qt",
            "pivot",
            "dot plot",
            "balance sheet",
            "repo",
            "降息",
            "加息",
            "货币政策",
            "美联储",
            "欧洲央行",
            "日本央行",
            "央行",
            "缩表",
            "公开市场",
            "逆回购",
            "利率决议",
        ],
    },
    Pillar.RATES: {
        "name_zh": "利率曲线",
        "name_en": "Rates & Curve",
        "keywords": [
            "yield",
            "treasury",
            "10-year",
            "2-year",
            "curve",
            "inversion",
            "steepener",
            "term premium",
            "duration",
            "bond",
            "gilt",
            "jgb",
            "bund",
            "auction",
            "收益率",
            "国债",
            "倒挂",
            "期限溢价",
            "久期",
            "债券",
            "招标",
        ],
    },
    Pillar.FX: {
        "name_zh": "汇率",
        "name_en": "FX",
        "keywords": [
            "dollar",
            "dxy",
            "euro",
            "yen",
            "yuan",
            "renminbi",
            "currency",
            "fx",
            "devaluation",
            "intervention",
            "sdr",
            "carry trade",
            "美元",
            "欧元",
            "日元",
            "人民币",
            "汇率",
            "贬值",
            "干预",
            "套息",
        ],
    },
    Pillar.GROWTH_INFLATION: {
        "name_zh": "增长与通胀",
        "name_en": "Growth & Inflation",
        "keywords": [
            "gdp",
            "cpi",
            "ppi",
            "pce",
            "inflation",
            "deflation",
            "recession",
            "payroll",
            "unemployment",
            "pmi",
            "retail sales",
            "industrial production",
            "增长",
            "通胀",
            "通缩",
            "衰退",
            "就业",
            "失业",
            "非农",
            "零售",
            "工业产出",
        ],
    },
    Pillar.COMMODITIES: {
        "name_zh": "大宗商品",
        "name_en": "Commodities",
        "keywords": [
            "oil",
            "brent",
            "wti",
            "opec",
            "gold",
            "copper",
            "iron ore",
            "wheat",
            "gas",
            "lng",
            "uranium",
            "cocoa",
            "shipping",
            "原油",
            "石油",
            "黄金",
            "铜",
            "铁矿石",
            "小麦",
            "天然气",
            "铀",
            "运价",
        ],
    },
    Pillar.CREDIT: {
        "name_zh": "信用与银行",
        "name_en": "Credit & Banks",
        "keywords": [
            "credit",
            "spread",
            "default",
            "npl",
            "bank",
            "leverage",
            "liquidity",
            "shadow banking",
            "cmbs",
            "private credit",
            "insolvency",
            "信用",
            "利差",
            "违约",
            "不良",
            "银行",
            "杠杆",
            "流动性",
            "影子银行",
        ],
    },
    Pillar.FISCAL_SOVEREIGN: {
        "name_zh": "财政与主权",
        "name_en": "Fiscal & Sovereign",
        "keywords": [
            "fiscal",
            "deficit",
            "debt ceiling",
            "budget",
            "sovereign",
            "rating",
            "downgrade",
            "austerity",
            "stimulus",
            "treasury issuance",
            "财政",
            "赤字",
            "债务上限",
            "预算",
            "主权",
            "评级",
            "降级",
            "刺激",
        ],
    },
    Pillar.TRADE_GEO: {
        "name_zh": "贸易与地缘",
        "name_en": "Trade & Geopolitics",
        "keywords": [
            "tariff",
            "trade war",
            "export control",
            "sanction",
            "chip",
            "semiconductor",
            "supply chain",
            "reshoring",
            "wto",
            "geopolitic",
            "strait",
            "election",
            "关税",
            "贸易战",
            "出口管制",
            "制裁",
            "芯片",
            "半导体",
            "供应链",
            "地缘",
            "海峡",
            "大选",
        ],
    },
}

"""透镜：东南亚 10 国 + 3 条跨国议题。

每个透镜是 {label_zh: str, keywords: list[str]}。早先的类型标注写成
dict[str, dict[str, list[str]]]，等于宣称所有值都是字符串列表——
而 label_zh 本来就是字符串、supply-chain 干脆没有这个键。
标注错了两处，mypy 报了 12 个 dict-item 错误，全都指向同一个事实：
**类型契约和实际数据不符**。渲染层用 .get() 兜住了所以没炸，
但这正是类型检查存在的意义，不能靠兜底掩盖。
"""

# 东南亚 10 国 + 3 议题透镜（v1 lenses/asean3.json 语义）
ASEAN_COUNTRIES = ["sg", "my", "id", "th", "vn", "ph", "kh", "la", "mm", "bn"]
LENSES: dict[str, dict[str, Any]] = {
    "sg": {"label_zh": "新加坡", "keywords": ["singapore", "mas ", "sgd", "新加坡"]},
    "my": {"label_zh": "马来西亚", "keywords": ["malaysia", "bank negara", "myr", "马来西亚"]},
    "id": {
        "label_zh": "印尼",
        "keywords": ["indonesia", "bi rate", "rupiah", "idr", "印尼", "印度尼西亚"],
    },
    "th": {"label_zh": "泰国", "keywords": ["thailand", "bank of thailand", "thb", "泰国"]},
    "vn": {"label_zh": "越南", "keywords": ["vietnam", "sbv", "vnd", "越南"]},
    "ph": {"label_zh": "菲律宾", "keywords": ["philippines", "bsp", "php", "菲律宾"]},
    "kh": {"label_zh": "柬埔寨", "keywords": ["cambodia", "nbc", "riel", "柬埔寨"]},
    "la": {"label_zh": "老挝", "keywords": ["laos", "bol", "kip", "老挝"]},
    "mm": {"label_zh": "缅甸", "keywords": ["myanmar", "burma", "kyat", "缅甸"]},
    "bn": {"label_zh": "文莱", "keywords": ["brunei", "bnd", "文莱"]},
    # 3 条跨国议题透镜
    "supply-chain": {
        "label_zh": "供应链转移",
        "keywords": ["supply chain", "reshoring", "chip", "semiconductor", "供应链", "转移"],
    },
    "china-spillover": {
        "label_zh": "中国外溢",
        "keywords": ["china", "pboc", "yuan", "中国", "人民币"],
    },
    "us-rates": {"label_zh": "美债利率", "keywords": ["fed", "fomc", "treasury", "美联储", "国债"]},
}

# 弱词：只在官方源命中时成立（v1 watch.py 保守策略）
WEAK_WORDS = [
    "报道称",
    "据悉",
    "有消息",
    "传闻",
    "rumor",
    "reportedly",
    "sources say",
    "may ",
    "could ",
    "might ",
    "或将",
    "可能",
    "据传",
]
OFFICIAL_SOURCES = [
    "fed",
    "ecb",
    "boj",
    "pboc",
    "imf",
    "bis",
    "worldbank",
    "oecd",
    "treasury",
    "statistics",
    "mas",
    "bis",
    "bls",
    "bea",
]


def _compile(kw: str) -> re.Pattern[str]:
    return re.compile(r"(?<![a-z])" + re.escape(kw.lower()) + r"(?:s|es)?(?![a-z])")


_COMPILED: dict[Pillar, list[re.Pattern[str]]] = {
    p: [_compile(k) for k in PILLARS[p]["keywords"]]  # type: ignore[attr-defined]
    for p in PILLARS
}


def classify(text: str) -> tuple[Pillar, float]:
    """返回 (pillar, 置信度 0-1)。零命中 → offtopic。"""
    low = (text or "").lower()
    best, best_score = Pillar.OFFTOPIC, 0.0
    for pillar, pats in _COMPILED.items():
        hits = sum(1 for pat in pats if pat.search(low))
        if hits and hits > best_score:
            best, best_score = pillar, float(hits)
    if best_score == 0:
        return Pillar.OFFTOPIC, 0.0
    return best, min(1.0, best_score / 4.0)


def pillar_of(item: Item) -> Pillar:
    if item.pillar:
        try:
            return Pillar(item.pillar)
        except ValueError:
            return Pillar.OFFTOPIC
    return classify(f"{item.title} {item.summary}")[0]


def filter_lens(items: Iterable[Item], lens: str) -> list[Item]:
    spec = LENSES.get(lens)
    if not spec:
        return list(items)
    pats = [_compile(k) for k in spec["keywords"]]
    out = []
    for it in items:
        blob = f"{it.title} {it.summary} {it.region or ''}".lower()
        if any(p.search(blob) for p in pats):
            out.append(it)
    return out


def is_official(source: str) -> bool:
    s = (source or "").lower()
    return any(o in s for o in OFFICIAL_SOURCES)


def has_weak_word(text: str) -> bool:
    low = (text or "").lower()
    return any(w.lower() in low for w in WEAK_WORDS)


def sentiment_free_valid(text: str) -> bool:
    """v1「宁缺毋滥」：纯形容词堆砌、无数字无主体的句子不接受。"""
    if len((text or "").strip()) < 12:
        return False
    return bool(re.search(r"\d", text)) or bool(re.search(r"[\u4e00-\u9fff]{4,}", text))
