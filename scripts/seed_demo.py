"""生成演示数据：让 v2 在无网络、无 LLM 的情况下也能跑出完整站点。

用法：PYTHONPATH=src python3 scripts/seed_demo.py
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from geointel.core.config import Settings
from geointel.core.models import Item, MarketPoint
from geointel.core.store import Store, canonical_id

DEMO_ITEMS = [
    (
        "Fed signals slower pace of cuts as core PCE stays sticky",
        "Federal Reserve",
        "us",
        "official",
    ),
    ("ECB holds deposit rate at 2.0%, flags downside growth risks", "ECB", "eu", "official"),
    ("10-year Treasury yield rises to 4.32% as term premium rebuilds", "Reuters", "us", "finance"),
    ("人民币中间价连续三日下调，央行加大逆回购投放", "PBOC", "cn", "official"),
    ("OPEC+ extends voluntary cuts through Q1 2027", "OPEC", "global", "macro_policy"),
    ("Singapore MAS keeps SGD NEER band, warns on trade spillovers", "MAS", "sg", "asean3"),
    ("Bank Indonesia cuts BI rate 25bp to 5.25%", "Bank Indonesia", "id", "asean3"),
    ("High-yield credit spreads widen 40bp as refinancing wall looms", "FT", "us", "finance"),
    ("US imposes new export controls on advanced chip tooling", "BIS", "us", "official"),
    ("Copper hits record high on supply chain and grid demand", "Bloomberg", "global", "finance"),
    ("BOJ keeps policy rate, yen weakens past 155", "BOJ", "jp", "official"),
    ("Malaysia budget deficit target widened to 3.8% of GDP", "The Edge", "my", "asean3"),
    ("Vietnam FDI approvals up 18% year on year", "VnExpress", "vn", "asean3"),
    ("Philippines inflation accelerates to 4.1% on food prices", "BSP", "ph", "asean3"),
    ("Thailand household debt tops 90% of GDP", "Bangkok Post", "th", "asean3"),
    ("IMF warns on sovereign refinancing costs in frontier markets", "IMF", "global", "ifi"),
    # AMRO 自有产出（category=amro）：不过研究词门槛，直接进 10+3 板块前半
    ("AMRO Regional Economic Outlook: growth steady at 4.3% in 2027", "AMRO", "asean3", "amro"),
    ("AMRO assesses CMIM regional liquidity backstop capacity", "AMRO", "asean3", "amro"),
]

AMRO_MEMO = {
    "slug": "asean-fiscal-90d",
    "question": "未来 90 天东盟主要经济体的财政赤字与债务路径是否会因美元融资成本与出口放缓而恶化？",
    "memo_date": "2026-12-14",
    "review_date": "2027-03-14",
    "horizon_days": 90,
    "confidence": "medium",
    "pillar": "fiscal_sovereign",
    "scenarios": [
        {"name": "赤字小幅扩大但融资无忧（区域本币债需求稳）", "prob": 50},
        {"name": "赤字显著扩大且外币融资成本抬升", "prob": 35},
        {"name": "财政整固提前（出口超预期）", "prob": 15},
    ],
    "triggers": [
        {
            "id": "t-debt",
            "description": "泰国或马来西亚家庭/政府债务占 GDP 比重再升 2 个百分点",
            "keywords": ["household debt", "deficit"],
            "action": "上调恶化情景概率",
        },
    ],
    "forecasts": [
        {
            "question": "2027-03-01 前马来西亚财政赤字占 GDP 不低于 3.5%",
            "prob": 60,
            "resolution": {"series": "MY_DEFICIT", "op": ">=", "value": 3.5, "date": "2027-03-01"},
        },
    ],
    "invalidation": "若东盟整体出口同比连续两月回升且本币债收益率下行 30bp 以上，则恶化判断失效。",
    "items_used": 8,
    "body": """## 机制

区域财政空间取决于三条链：**出口收入 → 税收 → 赤字**，**美元利率 → 外币债成本 → 偿付负担**，**本币债需求 → 期限溢价 → 滚动风险**。

## 判断

给 **35%** 的「赤字显著扩大且外币融资成本抬升」情景：美元仍在限制性区间，出口放缓已经体现在泰国与马来西亚的制造业 PMI 上 [2]。区域本币债需求是本轮最大的缓冲，因此主情景仍是赤字小幅扩大但不失控。

## 可证伪条件

若 AMRO 的区域监测报告连续两期上调区域内需假设，则本判断需要重估。
""",
}

MEMO = {
    "slug": "fed-path-90d",
    "question": "未来 90 天美联储是否会再降息一次？",
    "memo_date": "2026-12-14",
    "review_date": "2027-03-14",
    "horizon_days": 90,
    "confidence": "medium",
    "pillar": "monetary",
    "scenarios": [
        {"name": "再降 25bp（通胀继续回落，就业走弱）", "prob": 55},
        {"name": "按兵不动（核心 PCE 黏在 2.8% 以上）", "prob": 35},
        {"name": "转鹰甚至讨论加息（通胀反弹）", "prob": 10},
    ],
    "triggers": [
        {
            "id": "t-cpi",
            "description": "核心 PCE 环比折年低于 2.5% 连续两月",
            "keywords": ["core pce"],
            "action": "上调降息概率",
        },
        {
            "id": "t-jobless",
            "description": "初请失业金四周均值升破 26 万",
            "keywords": ["jobless claims"],
            "action": "上调降息概率",
        },
    ],
    "forecasts": [
        {
            "question": "2027-03-01 前 10 年期美债收益率不低于 4.0%",
            "prob": 65,
            "resolution": {"series": "DGS10", "op": ">=", "value": 4.0, "date": "2027-03-01"},
        },
        {
            "question": "联邦基金有效利率在 2027-03-01 前低于 3.75%",
            "prob": 55,
            "resolution": {"series": "DFF", "op": "<", "value": 3.75, "date": "2027-03-01"},
        },
        {
            "question": "美元广义指数在 2027-03-01 高于 120",
            "prob": 40,
            "resolution": {"series": "DTWEXBGS", "op": ">", "value": 120, "date": "2027-03-01"},
        },
    ],
    "invalidation": "若核心 PCE 同比连续两月高于 3.2%，或失业率回落至 3.8% 以下，则降息路径判断失效。",
    "items_used": 12,
    "body": """## 机制

政策利率调整的传导链条是：**实际利率上行 → 银行负债成本抬升 → 信用创造放缓 → 总需求降温 → 核心通胀回落**，时滞通常在 2 到 4 个季度 [1]。

当前有三个关键观察点：

1. **实际利率位置**：10 年期名义收益率 4.32%，对应 5y5y 通胀预期约 2.3%，实际利率约 2.0%，处于限制性区间但已不如 2024 年紧 [3]。
2. **期限溢价重建**：10Y-2Y 利差回到 +18bp，说明市场不再定价衰退式降息，而是定价「财政供给 + 通胀不确定性」的补偿 [3]。
3. **信用条件**：高收益债利差走阔 40bp 至 380bp，再融资墙集中在 2027 年上半年 [8]。这是降息的支持证据，但幅度尚不足以触发紧急降息。

## 数据

| 指标 | 最新 | 方向 |
|---|---|---|
| 核心 PCE 同比 | 2.8% | 横盘 |
| 失业率 | 4.3% | 缓慢上行 |
| 10Y 收益率 | 4.32% | 上行 |
| HY 利差 | 380bp | 走阔 |

## 判断

给 **55%** 的「再降一次」概率，理由是通胀回落速度足以让联储在明年一季度前再动一次，但期限溢价重建与财政供给会限制降息幅度。**35%** 的按兵不动情景权重来自核心 PCE 的黏性——过去三个月的三个月折年增速都在 2.8% 以上 [2]。剩下 **10%** 留给通胀反弹导致的鹰派转向，这一情景概率低但尾部风险大。

## 与其他主线的耦合

- **利率主线**：期限溢价重建意味着即使降息，长端也可能不跟随，收益率曲线陡峭化 [3]。
- **汇率主线**：利差收窄对美元是逆风，但若欧洲与日本同步转弱，美元指数仍可能维持强势 [11]。
- **信用主线**：再融资墙是最大的非线性风险，若 HY 利差突破 500bp，降息路径会被迫提前 [8]。
""",
}


def main() -> int:
    settings = Settings()
    store = Store(settings.resolved_db())
    now = datetime.now(UTC)

    items = []
    for i, (title, source, region, category) in enumerate(DEMO_ITEMS):
        pub = (now - timedelta(hours=3 * i)).strftime("%Y-%m-%dT%H:%M:%SZ")
        items.append(
            Item(
                id=canonical_id(f"https://demo.geointel.local/{i}"),
                source=source,
                title=title,
                region=region,
                category=category,
                link=f"https://demo.geointel.local/{i}",
                summary=(
                    f"{title}。这是演示用摘要，用于验证渲染与检索链路，包含数字 4.32% 与机制说明。"
                ),
                published=pub,
                fetched=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                weight=1.0 if category != "official" else 1.5,
            )
        )
    new = store.upsert_items(items)

    # 市场序列：给结算用（DGS10 最近值 4.32）
    points = []
    for d in range(40, 0, -1):
        day = (now - timedelta(days=d)).strftime("%Y-%m-%d")
        points.append(MarketPoint("DGS10", day, 4.10 + (40 - d) * 0.006, "FRED"))
        points.append(MarketPoint("DFF", day, 3.625, "FRED"))
        points.append(MarketPoint("DTWEXBGS", day, 121.4 - (40 - d) * 0.01, "FRED"))
        points.append(MarketPoint("T10Y2Y", day, 0.18, "FRED"))
    store.upsert_market(points)

    data = settings.resolved_data()
    data.mkdir(parents=True, exist_ok=True)
    for memo in (MEMO, AMRO_MEMO):
        (data / f"memo-{memo['slug']}.json").write_text(
            json.dumps(memo, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (data / f"memo-{memo['slug']}.md").write_text(memo["body"], encoding="utf-8")
    (data / "calendar.json").write_text(
        json.dumps(
            [
                {"date": "2026-12-18", "title": "日本央行政策会议", "region": "jp"},
                {"date": "2026-12-19", "title": "美国核心 PCE 发布", "region": "us"},
                {"date": "2027-01-28", "title": "FOMC 议息", "region": "us"},
                {"date": "2027-03-14", "title": "本备忘复核日", "region": "global"},
            ],
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    print(f"seeded: {new} items, {len(points)} market points, 2 memos")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
