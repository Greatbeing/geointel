"""10+3 区域透镜的配置：常量与加载器。

单独成文件的原因：这批常量每一条都来自实际踩坑（词边界、出版方剥离、礼节新闻、
弱宏观词分级……），需要能被单独审阅与替换；筛选逻辑在 `region.py`。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from geointel.core.config import settings
from geointel.core.utils import load_json

INSTITUTION_CATEGORIES = ("amro", "asean3")
INSTITUTION_TERMS = (
    "report",
    "outlook",
    "survey",
    "assessment",
    "bulletin",
    "review",
    "study",
    "paper",
    "analysis",
    "statistics",
    "index",
    "data",
    "inflation",
    "growth",
    "gdp",
    "fiscal",
    "monetary",
    "budget",
    "debt",
    "economy",
    "economic",
    "financial",
    "trade",
    "investment",
    "forecast",
    "projection",
    "annual",
    "quarterly",
    "consultation",
    "connectivity",
)
JUNK_TERMS = (
    "template",
    " - data.",
    "cookie",
    "subscribe",
    "newsletter",
    "privacy policy",
    "terms of use",
    "home -",
    "- data",
    "data - ",
    "index of",
    "site map",
    "404",
    "property details",
    "annual report - ",
    "quarterly - ",
    " - department of",
    # 礼节性外事报道：命中宏观词纯属巧合（如代表团里有 Growth Lab）
    "received a delegation",
    "welcomed a delegation",
    "courtesy call",
    "courtesy visit",
    "paid a visit",
    "meets with",
    "meeting with",
    "award ceremony",
    "opening ceremony",
    "annual dinner",
)
COUNTRY_CODES = {
    "id": "Indonesia",
    "th": "Thailand",
    "my": "Malaysia",
    "sg": "Singapore",
    "ph": "Philippines",
    "vn": "Vietnam",
    "bn": "Brunei",
    "kh": "Cambodia",
    "la": "Laos",
    "mm": "Myanmar",
    "cn": "China",
    "hk": "Hong Kong",
    "jp": "Japan",
    "kr": "Korea",
}
COUNTRY_NAMES_ZH = {
    "bn": "文莱",
    "kh": "柬埔寨",
    "id": "印度尼西亚",
    "la": "老挝",
    "my": "马来西亚",
    "mm": "缅甸",
    "ph": "菲律宾",
    "sg": "新加坡",
    "th": "泰国",
    "vn": "越南",
    "cn": "中国内地",
    "hk": "中国香港",
    "jp": "日本",
    "kr": "韩国",
}
REGION_GROUP_TO_CODE = {
    "indonesia": "id",
    "thailand": "th",
    "malaysia": "my",
    "singapore": "sg",
    "philippines": "ph",
    "vietnam": "vn",
    "viet nam": "vn",
    "brunei": "bn",
    "cambodia": "kh",
    "laos": "la",
    "lao pdr": "la",
    "myanmar": "mm",
    "china": "cn",
    "mainland china": "cn",
    "china mainland": "cn",
    "hong kong": "hk",
    "hong kong sar": "hk",
    "hong kong, china": "hk",
    "hong kong sar, china": "hk",
    "japan": "jp",
    "korea": "kr",
}
REGION_TERMS = (
    "asean",
    "asean+3",
    "asean3",
    "cmim",
    "chiang mai",
    "aftn",
    "indonesia",
    "vietnam",
    "viet nam",
    "thailand",
    "philippines",
    "malaysia",
    "singapore",
    "cambodia",
    "laos",
    "lao pdr",
    "myanmar",
    "brunei",
    "hong kong sar, china",
    "hong kong, china",
    "hong kong",
    "hong kong sar",
    "japan",
    "korea",
    "mainland china",
    "china",
)
CORE_MACRO_TERMS = (
    "fiscal",
    "budget",
    "debt",
    "deficit",
    "spending",
    "subsidy",
    "growth",
    "gdp",
    "output",
    "recession",
    "stimulus",
    "productivity",
    "inflation",
    "cpi",
    "ppi",
    "deflation",
    "prices",
    "monetary",
    "interest rate",
    "policy rate",
    "central bank",
    "rate cut",
    "rate hike",
    "liquidity",
    "credit",
    "loan",
    "lending",
    "financing",
    "bond",
    "yield",
    "rating",
    "spread",
    "currency",
    "exchange rate",
    "capital flow",
    "reserves",
    "current account",
    "export",
    "import",
    "unemployment",
    "labour",
    "wage",
    "consumption",
    "retail sales",
    "industrial production",
    "manufacturing",
    "pmi",
)
WEAK_MACRO_TERMS = (
    "tax",
    "trade",
    "tariff",
    "surplus",
    "investment",
    "infrastructure",
    "housing",
    "property",
    "index",
    "indicator",
    "statistics",
    "outlook",
    "forecast",
    "estimates",
    "survey",
    "quarterly",
    "annual report",
    "fiscal year",
    "data",
)
DECISION_TERMS = (
    "东盟",
    "asean",
    "amro",
    "cmim",
    "财政",
    "主权",
    "债务",
    "外债",
    "汇率",
    "利率",
    "世界银行",
    "亚行",
    "亚投行",
    "国际金融组织",
    "多边开发银行",
)
REGIONAL_CATEGORIES = ("official", "finance", "ifi", "macro_policy", "policy", "trade")
# 全球主干信源不进 10+3 板块（v1 taxonomy.GLOBAL_ONLY_SOURCES）
GLOBAL_ONLY_SOURCES = frozenset(
    {
        "ecb-blog",
        "fed-speeches",
        "gn-china-macro",
        "gn-commod",
        "gn-em",
        "gn-eurozone",
        "gn-iea",
        "gn-oecd",
        "gn-opec",
        "gn-pboc",
        "gn-reuters-macro",
    }
)

_TITLE_MIN_LEN = 15
_PUBLISHER_MAX_WORDS = 6


# ---------------------------------------------------------------- 配置加载
@dataclass(frozen=True)
class LensConfig:
    lens_id: str = "asean3"
    name_zh: str = "10+3 区域"
    institution_categories: tuple[str, ...] = INSTITUTION_CATEGORIES
    institution_terms: tuple[str, ...] = INSTITUTION_TERMS
    junk_terms: tuple[str, ...] = JUNK_TERMS
    region_terms: tuple[str, ...] = REGION_TERMS
    core_macro_terms: tuple[str, ...] = CORE_MACRO_TERMS
    weak_macro_terms: tuple[str, ...] = WEAK_MACRO_TERMS
    decision_terms: tuple[str, ...] = DECISION_TERMS
    regional_categories: tuple[str, ...] = REGIONAL_CATEGORIES
    global_only_sources: frozenset[str] = GLOBAL_ONLY_SOURCES
    country_codes: dict[str, str] = field(default_factory=lambda: dict(COUNTRY_CODES))
    country_names_zh: dict[str, str] = field(default_factory=lambda: dict(COUNTRY_NAMES_ZH))
    region_group_to_code: dict[str, str] = field(default_factory=lambda: dict(REGION_GROUP_TO_CODE))


def load_lens(path: Any = None, lens_id: str = "asean3") -> LensConfig:
    """读 lenses/<id>.json；任何缺失/损坏都退回内置常量，绝不让渲染失败。"""
    p = path
    if p is None:
        p = settings.repo_root / "lenses" / f"{lens_id}.json"
    raw = load_json(p, default=None)
    if not isinstance(raw, dict):
        return LensConfig(lens_id=lens_id)
    c = raw.get("constants") or {}

    def tup(key: str, default: tuple[str, ...]) -> tuple[str, ...]:
        val = c.get(key)
        if isinstance(val, list) and val:
            return tuple(str(x) for x in val)
        return default

    def mapping(key: str, default: dict[str, str]) -> dict[str, str]:
        val = c.get(key)
        if isinstance(val, dict) and val:
            return {str(k): str(v) for k, v in val.items()}
        return dict(default)

    return LensConfig(
        lens_id=str(raw.get("id") or lens_id),
        name_zh=str(raw.get("name_zh") or "10+3 区域"),
        institution_categories=tup("INSTITUTION_CATEGORIES", INSTITUTION_CATEGORIES),
        institution_terms=tup("INSTITUTION_TERMS", INSTITUTION_TERMS),
        junk_terms=tup("JUNK_TERMS", JUNK_TERMS),
        region_terms=tup("REGION_TERMS", REGION_TERMS),
        core_macro_terms=tup("CORE_MACRO_TERMS", CORE_MACRO_TERMS),
        weak_macro_terms=tup("WEAK_MACRO_TERMS", WEAK_MACRO_TERMS),
        decision_terms=tup("DECISION_TERMS", DECISION_TERMS),
        regional_categories=tup("AMRO_REGIONAL_CATEGORIES", REGIONAL_CATEGORIES),
        global_only_sources=frozenset(c.get("GLOBAL_ONLY_SOURCES") or GLOBAL_ONLY_SOURCES),
        country_codes=mapping("COUNTRY_CODES", COUNTRY_CODES),
        country_names_zh=mapping("COUNTRY_NAMES_ZH", COUNTRY_NAMES_ZH),
        region_group_to_code=mapping("REGION_GROUP_TO_CODE", REGION_GROUP_TO_CODE),
    )
