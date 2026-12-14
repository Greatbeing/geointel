"""领域模型：全部 dataclass + 类型注解（v1 为 0% 类型覆盖）。

对应 v1 的 dict 结构（store items / memo JSON / forecasts），
v2 用类型化模型，mypy --strict 可跑。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal


class Pillar(StrEnum):
    MONETARY = "monetary"
    RATES = "rates"
    FX = "fx"
    GROWTH_INFLATION = "growth_inflation"
    COMMODITIES = "commodities"
    CREDIT = "credit"
    FISCAL_SOVEREIGN = "fiscal_sovereign"
    TRADE_GEO = "trade_geo"
    OFFTOPIC = "offtopic"


class Confidence(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


@dataclass
class Item:
    """一条情报（对应 store.items 一行）。"""

    id: str
    source: str
    title: str
    region: str = ""
    category: str = ""
    link: str = ""
    summary: str = ""
    published: str = ""
    fetched: str = ""
    weight: float = 1.0
    pillar: str | None = None
    matched: bool = True  # False = 补位材料（v1 store 语义保留）

    def to_row(self) -> tuple[Any, ...]:
        return (
            self.id,
            self.source,
            self.region,
            self.category,
            self.title,
            self.link,
            self.summary,
            self.published,
            self.fetched,
            self.weight,
        )


@dataclass
class Scenario:
    name: str
    prob: float  # 0-100

    def __post_init__(self) -> None:
        if not 0 <= self.prob <= 100:
            raise ValueError(f"prob out of range: {self.prob}")


@dataclass
class Trigger:
    id: str
    description: str = ""
    keywords: list[str] = field(default_factory=list)
    keyword_groups: list[list[str]] = field(default_factory=list)
    exclude_keywords: list[str] = field(default_factory=list)
    threshold: int = 1
    type: Literal["count", "value"] = "count"
    action: str = ""
    series: str = ""
    op: str = ">="
    window: int = 1


@dataclass
class Forecast:
    """可自动结算的二元子预测（对应 forecast.normalize 输出）。"""

    id: str
    question: str
    prob: float
    series: str
    op: str
    value: float
    date: str  # YYYY-MM-DD
    # 这条子预测出自哪篇备忘。结算后按它把结果归回台账，比从 id 猜可靠。
    memo_slug: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "question": self.question,
            "prob": self.prob,
            "resolution": {
                "series": self.series,
                "op": self.op,
                "value": self.value,
                "date": self.date,
            },
        }


@dataclass
class Memo:
    """决策备忘录（对应 decide.py 输出的 .md + .json）。"""

    slug: str
    question: str
    memo_date: str
    horizon_days: int = 90
    items_used: int = 0
    confidence: Confidence = Confidence.MEDIUM
    review_date: str = ""
    scenarios: list[Scenario] = field(default_factory=list)
    triggers: list[Trigger] = field(default_factory=list)
    forecasts: list[Forecast] = field(default_factory=list)
    thesis: dict[str, Any] = field(default_factory=dict)
    body: str = ""
    pillar: str | None = None

    @property
    def scenario_prob_sum(self) -> float:
        return sum(s.prob for s in self.scenarios)


@dataclass
class MarketPoint:
    series: str
    date: str
    value: float
    source: str = ""
    fetched_at: str = ""


@dataclass
class LLMCallRecord:
    """每次 LLM 调用的成本/延迟记录（v1 无，v2 新增）。"""

    ts: datetime
    provider: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    ok: bool = True
    error: str = ""

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens
