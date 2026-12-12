#!/usr/bin/env python3
"""taxonomy.py — 全球宏观主线（pillar）与区域透镜（lens）的统一口径（G0）。

不改库表、不迁移老数据：pillar / lens 在读取时由 category、region、source 推导。
旧 category 继续存在，所有现有逻辑（AMRO 板块、digest 分组）行为不变。
"""

PILLARS = {
    "monetary": "货币政策",
    "rates": "利率与曲线",
    "fx": "美元与外汇",
    "growth_inflation": "增长与通胀",
    "commodities": "商品与能源",
    "credit": "信用与金融条件",
    "fiscal_sovereign": "财政与主权",
    "trade_geo": "贸易与地缘",
    "offtopic": "非宏观",
}

# 旧 category → 主线（粗映射；信源级覆盖见 SOURCE_PILLAR）
CATEGORY_PILLAR = {
    "macro_policy": "monetary",
    "finance": "credit",
    "ifi": "fiscal_sovereign",
    "official": "growth_inflation",
    "amro": "growth_inflation",
    "asean3": "growth_inflation",
    "policy": "trade_geo",
    "trade": "trade_geo",
    "security": "trade_geo",
    "world": "trade_geo",
    "tech": "offtopic",
    "science": "offtopic",
}

# 信源级覆盖：同为 finance，美联储是货币政策，EIA 是能源
SOURCE_PILLAR = {
    "fed": "monetary", "ecb": "monetary", "boj": "monetary", "boe": "monetary",
    "bis-speeches": "monetary",
    "eia": "commodities", "gn-energy": "commodities",
    "gn-china-econ": "growth_inflation",
    "gn-trade": "trade_geo", "wto": "trade_geo",
    # G2 新增 / 调整
    "fed-speeches": "monetary", "ecb-blog": "monetary", "gn-pboc": "monetary",
    "gn-iea": "commodities", "gn-opec": "commodities", "gn-commod": "commodities",
    "gn-china-macro": "growth_inflation", "gn-eurozone": "growth_inflation",
    "gn-oecd": "growth_inflation", "gn-em": "fx", "gn-reuters-macro": "rates",
    "gn-chips": "trade_geo", "gn-ai-reg": "trade_geo",
}

# G2 新增的全球主干信源：只进 global，不进 10+3 透镜（保证区域页面与改造前一致）
GLOBAL_ONLY_SOURCES = frozenset({
    "fed-speeches", "ecb-blog", "gn-pboc", "gn-iea", "gn-opec", "gn-china-macro",
    "gn-eurozone", "gn-em", "gn-commod", "gn-reuters-macro", "gn-oecd",
})

# 区域透镜：asean3 = 东盟十国 + 中日韩 + 中国香港（原 AMRO 板块口径）
LENSES = {
    "global": "全球主干",
    "asean3": "10+3 区域",
}
ASEAN3_CODES = {"id", "th", "my", "sg", "ph", "vn", "bn", "kh", "la", "mm",
                "cn", "hk", "jp", "kr"}
# 中、日属全球主干经济体，同时也在 10+3 透镜里
GLOBAL_CODES = {"cn", "jp", "us", "ea", "de", "gb"}


def pillar_of(item):
    """条目所属主线。优先级：信源覆盖 > 条目自带 pillar > 旧 category 映射；未知返回 None，不猜。"""
    if not isinstance(item, dict):
        return None
    src = item.get("source") or ""
    if src in SOURCE_PILLAR:
        return SOURCE_PILLAR[src]
    if item.get("pillar") in PILLARS:
        return item["pillar"]
    return CATEGORY_PILLAR.get(item.get("category") or "")


def lenses_of(item):
    """条目属于哪些透镜（可多个）。宏观非主题条目不进任何透镜。"""
    if not isinstance(item, dict) or pillar_of(item) == "offtopic":
        return ()
    if item.get("source") in GLOBAL_ONLY_SOURCES:
        return ("global",)
    region = (item.get("region") or "").lower()
    cat = item.get("category") or ""
    out = []
    if region in ASEAN3_CODES or region == "asean3" or cat in ("amro", "asean3"):
        out.append("asean3")
    if region not in ASEAN3_CODES or region in GLOBAL_CODES:
        if cat not in ("amro", "asean3"):
            out.insert(0, "global")
    return tuple(out)


def tag(item):
    """返回带 pillar / lenses 的浅拷贝，不改原对象。"""
    d = dict(item)
    d["pillar"] = pillar_of(item)
    d["lenses"] = lenses_of(item)
    return d
