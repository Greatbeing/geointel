"""指标：Prometheus 文本格式（零依赖）。

v1 无任何指标，排障靠 tail 日志。v2 暴露：
- 采集：源成功/失败计数、耗时
- LLM：调用数/失败数/tokens/延迟
- 渲染：构建耗时、页面数、死链数
"""

from __future__ import annotations

import threading
from typing import Any

_LOCK = threading.Lock()
_COUNTERS: dict[str, float] = {}
_LABELS: dict[str, dict[str, str]] = {}


def inc(name: str, value: float = 1.0, **labels: str) -> None:
    key = _key(name, labels)
    with _LOCK:
        _COUNTERS[key] = _COUNTERS.get(key, 0.0) + value
        _LABELS[key] = labels


def observe(name: str, value: float, **labels: str) -> None:
    """简单累加（sum/count 由 Prometheus 侧算均值）。"""
    inc(f"{name}_sum", value, **labels)
    inc(f"{name}_count", 1, **labels)


def _key(name: str, labels: dict[str, str]) -> str:
    if not labels:
        return name
    inner = ",".join(f'{k}="{v}"' for k, v in sorted(labels.items()))
    return f"{name}{{{inner}}}"


def snapshot() -> dict[str, float]:
    with _LOCK:
        return dict(_COUNTERS)


def reset() -> None:
    with _LOCK:
        _COUNTERS.clear()
        _LABELS.clear()


def prometheus_text(extra: dict[str, Any] | None = None) -> str:
    lines: list[str] = []
    with _LOCK:
        for key, value in sorted(_COUNTERS.items()):
            lines.append(f"geointel_{key} {value:g}")
    for key, value in (extra or {}).items():
        lines.append(f"geointel_{key} {value}")
    return "\n".join(lines) + "\n"
