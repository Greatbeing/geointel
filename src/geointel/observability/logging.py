"""结构化日志：JSON 行格式，trace_id 全链路（v1 为 print）。

用法：
    log = get_logger("collect")
    log.info("source_done", source="fed", items=12)   # 允许任意结构化字段
"""

from __future__ import annotations

import json
import logging
import sys
import uuid
from datetime import UTC, datetime
from typing import Any

_RESERVED = {
    "name",
    "msg",
    "args",
    "levelname",
    "levelno",
    "pathname",
    "filename",
    "module",
    "exc_info",
    "exc_text",
    "stack_info",
    "lineno",
    "funcName",
    "created",
    "msecs",
    "relativeCreated",
    "thread",
    "threadName",
    "processName",
    "process",
    "message",
    "asctime",
    "taskName",
}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        structured = getattr(record, "data", None)
        if isinstance(structured, dict):
            payload.update(structured)
        for k, v in record.__dict__.items():
            if k not in _RESERVED and k != "data" and not k.startswith("_"):
                payload[k] = v
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


class StructuredLogger(logging.LoggerAdapter):
    """LoggerAdapter 派生：把 kwargs 变成 `extra={"data": {...}}`。"""

    def process(self, msg: Any, kwargs: Any) -> tuple[Any, Any]:
        extra_fields = {
            k: kwargs.pop(k)
            for k in list(kwargs)
            if k not in ("exc_info", "stack_info", "stacklevel", "extra")
        }
        base = dict(kwargs.pop("extra", {}) or {})
        data = dict(base.pop("data", {}) or {})
        data.update(extra_fields)
        kwargs["extra"] = {"data": data, **base}
        return msg, kwargs


def new_trace_id() -> str:
    return uuid.uuid4().hex[:12]


def get_logger(name: str, level: int = logging.INFO) -> StructuredLogger:
    base = logging.getLogger(f"geointel.{name}")
    if not base.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        base.addHandler(handler)
        base.setLevel(level)
        base.propagate = False
    return StructuredLogger(base, {})


def configure(level: int = logging.INFO) -> None:
    logging.basicConfig(level=level, force=True)
