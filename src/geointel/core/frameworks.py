"""框架卡片：8 条主线的机制 / 变量 / 领先指标 / 常见误区。

v1 frameworks.py + frameworks/pillars.json 的语义：先框架后判断。
v2：数据与代码分离（pillars.json 可在不改进程的情况下热更新），
带校验（缺字段直接报 ConfigError，而不是渲染出空卡片）。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from geointel.core.config import settings
from geointel.core.errors import ConfigError
from geointel.core.models import Pillar
from geointel.core.utils import load_json

REQUIRED_FIELDS = ("question_zh", "mechanism", "variables", "leading", "traps")


@dataclass(frozen=True)
class Framework:
    pillar: str
    question_zh: str
    mechanism: str
    variables: tuple[str, ...]
    leading: tuple[str, ...]
    traps: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "pillar": self.pillar,
            "question_zh": self.question_zh,
            "mechanism": self.mechanism,
            "variables": list(self.variables),
            "leading": list(self.leading),
            "traps": list(self.traps),
        }


def load_frameworks(path: str | Path | None = None) -> dict[str, Framework]:
    p = Path(path) if path else settings.repo_root / "pillars.json"
    raw = load_json(p, default=None)
    if not isinstance(raw, dict) or "pillars" not in raw:
        raise ConfigError(f"pillars.json 缺失或格式错误：{p}")
    out: dict[str, Framework] = {}
    for key, data in raw["pillars"].items():
        if not isinstance(data, dict):
            raise ConfigError(f"pillar {key} 应为对象")
        missing = [f for f in REQUIRED_FIELDS if f not in data]
        if missing:
            raise ConfigError(f"pillar {key} 缺少字段：{', '.join(missing)}")
        if key not in {p.value for p in Pillar}:
            raise ConfigError(f"pillar {key} 不在 Pillar 枚举内")
        out[key] = Framework(
            pillar=key,
            question_zh=str(data["question_zh"]),
            mechanism=str(data["mechanism"]),
            variables=tuple(data["variables"]),
            leading=tuple(data["leading"]),
            traps=tuple(data["traps"]),
        )
    return out


def coverage() -> dict[str, Any]:
    """8 条主线是否都有框架卡片（bench/health 用）。"""
    fw = load_frameworks()
    expected = {p.value for p in Pillar if p is not Pillar.OFFTOPIC}
    return {
        "expected": sorted(expected),
        "present": sorted(fw),
        "missing": sorted(expected - set(fw)),
    }
