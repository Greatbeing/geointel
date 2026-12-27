#!/usr/bin/env python3
"""jsonio.py — 原子写 JSON。

实现取自 PR #68 的 core/utils.py::dump_json（先写同目录临时文件再 os.replace）。

为什么需要：本仓库有 12 处 `with open(p,"w") as f: json.dump(...)`。写大一点的
文件（scores、指标快照、翻译缓存）时若进程被杀或机器断电，会留下**截断的
JSON**——下次读直接解析失败，比没有文件更糟（没有文件会重建，坏文件会一直坏）。
os.replace 是同一文件系统上的原子操作：要么旧文件完整，要么新文件完整。

额外加了一步 fsync：这些文件一天才写几次，代价可以忽略，换来断电也不丢。
"""
import json
import os

import log


def dump_json(path, data, *, indent=1, sort_keys=False, separators=None, newline=False):
    """把 data 原子地写成 JSON 文件。

    参数与 json.dump 一致，语义保持：
    - indent：缩进（None 表示紧凑单行）
    - sort_keys：键排序（缓存类文件用，便于 diff）
    - separators：分隔符（站点索引文件用紧凑格式）
    - newline：末尾是否补换行（POSIX 文本文件惯例）

    序列化失败时抛原始异常（与 json.dump 一致），且**不触碰已有文件**。
    """
    target = os.fspath(path)
    parent = os.path.dirname(os.path.abspath(target))
    os.makedirs(parent, exist_ok=True)

    # 先序列化：这一步失败就立刻抛，不会动到旧文件
    payload = json.dumps(data, ensure_ascii=False, indent=indent,
                         sort_keys=sort_keys, separators=separators)
    if newline:
        payload += "\n"

    # 唯一临时名：同一 target 的并发写（多进程/多线程）互不覆盖对方的 tmp；
    # os.replace 是原子的，后写者胜出，中间态不会出现半截 JSON。
    import tempfile
    _dir = os.path.dirname(os.path.abspath(target))
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(target) + ".", suffix=".tmp", dir=_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, target)
    finally:
        # replace 成功后临时文件已不存在；中途失败则清掉，不留垃圾
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError as exc:  # 清理失败不影响主流程
                log.debug("jsonio.tmp_cleanup_failed", path=tmp, error=str(exc)[:200])


def load_json(path, default=None):
    """读 JSON；文件缺失或损坏返回 default（与旧代码的宽容读取一致）。"""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as exc:
        log.debug("jsonio.load_failed", path=str(path), error=str(exc)[:160])
        return default
