#!/usr/bin/env python3
"""log.py — 零依赖结构化日志。

设计取舍（为什么不是简单的 logging.basicConfig）：

1. **写 stderr，绝不写 stdout。** 本仓库的 stdout 是「命令结果」而非「日志」：
   `collect.py` 的失败汇总块、`deliver.py` 的 memo 正文都被调用方和测试按格式
   解析（`out.split("done:")`）。日志混进 stdout 会直接破坏这些契约。

2. **一行一条，带 run_id。** 线上排查的核心问题是「这条错误属于哪一轮任务」。
   同一轮 collect→digest→decide→render 用同一个 run_id，日志可串成链路。

3. **自身永不抛异常。** 日志失败绝不能把采集/渲染带崩，所有入口都包 try。

4. **零第三方依赖。** 与全仓一致，只用标准库。

环境变量：
  GEOINTEL_LOG_LEVEL   debug/info/warn/error/off，默认 info；off 完全静默
  GEOINTEL_LOG_JSON    1 时输出 JSON（便于喂给日志系统），默认 plain
  GEOINTEL_RUN_ID      外部注入的 run_id（systemd 里可固定），默认随机 8 位
"""
import json
import os
import sys
import time
import uuid

_LEVELS = {"debug": 10, "info": 20, "warn": 30, "error": 40, "off": 100}
_RUN_ID = None


def run_id():
    """本轮任务的 run_id；首次调用时确定，之后进程内恒定。"""
    global _RUN_ID
    if _RUN_ID is None:
        _RUN_ID = (os.environ.get("GEOINTEL_RUN_ID") or "").strip() or uuid.uuid4().hex[:8]
    return _RUN_ID


def set_run_id(value):
    """显式设置 run_id（多进程场景由父进程下发）；返回设置后的值。"""
    global _RUN_ID
    _RUN_ID = (value or "").strip() or uuid.uuid4().hex[:8]
    return _RUN_ID


def reset():
    """测试用：清空 run_id，让下次调用重新生成。"""
    global _RUN_ID
    _RUN_ID = None


def _threshold():
    raw = (os.environ.get("GEOINTEL_LOG_LEVEL") or "info").strip().lower()
    return _LEVELS.get(raw, _LEVELS["info"])


def _json_mode():
    return (os.environ.get("GEOINTEL_LOG_JSON") or "").strip() in ("1", "true", "yes")


def _timestamp():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _format_plain(level, msg, fields):
    parts = [_timestamp(), level.upper().ljust(5), "run=" + run_id(), msg]
    for key in sorted(fields):
        value = fields[key]
        text = str(value)
        if any(ch in text for ch in " \"\n"):
            text = json.dumps(text, ensure_ascii=False)
        parts.append("%s=%s" % (key, text))
    return " ".join(parts)


def _format_json(level, msg, fields):
    payload = {"ts": _timestamp(), "level": level, "run": run_id(), "msg": msg}
    payload.update(fields)
    return json.dumps(payload, ensure_ascii=False, default=str)


def emit(level, msg, **fields):
    """输出一条日志。级别不够则静默返回；任何失败都被吞掉（日志不能带崩任务）。"""
    try:
        if _LEVELS.get(level, 20) < _threshold():
            return
        line = _format_json(level, msg, fields) if _json_mode() else _format_plain(level, msg, fields)
        sys.stderr.write(line + "\n")
        sys.stderr.flush()
    except Exception:  # noqa: BLE001 — 日志失败绝不影响主流程
        pass


def debug(msg, **fields):
    emit("debug", msg, **fields)


def info(msg, **fields):
    emit("info", msg, **fields)


def warn(msg, **fields):
    emit("warn", msg, **fields)


def error(msg, **fields):
    emit("error", msg, **fields)
