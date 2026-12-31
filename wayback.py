#!/usr/bin/env python3
"""wayback.py — 材料链接 Wayback Machine 存档（P3 优化）。

问题：备忘录引用的材料 6 个月后相当一部分会变成死链（付费墙、删除、改写），
     整个可溯源性就崩了。

解法：在 decide.py 生成备忘录后，对材料链接异步提交 Wayback Save 请求。
     失败不阻断主流程（Wayback 本身有可用性波动）；结果记进 meta。

原则：
  - 零新依赖：只用标准库。
  - 失败不阻断：单个链接存档失败只记 warn，不抛异常。
  - 防重复：同一 URL 本轮生成里只提交一次。
  - 离线/CI 友好：GEOINTEL_WAYBACK_ENABLED 不为 "1" 时直接跳过。
  - 有速率限制：Wayback Save API 有较严格的频率上限，每个链接间隔 1.5s。

用法（在 decide.py 里调用）：
  import wayback
  archived = wayback.archive_many(links, timeout=10)
  # archived: {url: wb_url_or_None}

用法（命令行调试）：
  python3 wayback.py <url> [<url2> ...]
"""
import os
import sys
import time
import urllib.error
import urllib.request

ENABLED = os.environ.get("GEOINTEL_WAYBACK_ENABLED", "0").strip() == "1"
SAVE_BASE = "https://web.archive.org/save/"
# Wayback Save API 文档建议 1 秒以上间隔；保守取 1.5s
REQUEST_INTERVAL = float(os.environ.get("GEOINTEL_WAYBACK_INTERVAL", "1.5"))

try:
    import log
    def _warn(msg, **kw): log.warn(msg, **kw)  # noqa: E704
    def _info(msg, **kw): log.info(msg, **kw)  # noqa: E704
except ImportError:
    import logging as log  # type: ignore[no-redef]
    def _warn(msg, **kw): log.warning(str(msg))  # noqa: E704
    def _info(msg, **kw): log.info(str(msg))  # noqa: E704


def archive_one(url, timeout=10):
    """提交单个 URL 到 Wayback Save。

    返回存档 URL（str），或 None（失败/跳过）。
    不抛异常。
    """
    if not url or not url.startswith("http"):
        return None
    save_url = SAVE_BASE + url
    try:
        req = urllib.request.Request(
            save_url,
            headers={"User-Agent": "geointel-archiver/1.0 (https://github.com/Greatbeing/geointel)"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            # Wayback 在成功时返回 200/302；Location header 是存档 URL
            loc = resp.geturl()  # 跟随重定向后的最终 URL
            wb_url = loc if "web.archive.org" in loc else None
            if wb_url:
                _info("wayback.archived", url=url[:80], wb=wb_url[:80])
            else:
                # 返回了 200 但 URL 不含 web.archive.org —— 罕见，记下来
                _warn("wayback.unexpected_url", url=url[:80], got=loc[:80])
            return wb_url
    except urllib.error.HTTPError as e:
        # 429 Too Many Requests 或 523（Wayback 过载）：只记 warn，不重试
        log.warn("wayback.http_error", url=url[:80], status=e.code)
        return None
    except Exception as e:  # noqa: BLE001
        log.warn("wayback.failed", url=url[:80], error=type(e).__name__)
        return None


def archive_many(urls, timeout=10, interval=None):
    """批量提交，返回 {url: wb_url_or_None}。

    跳过重复 URL（本次调用内去重）。
    未启用时立即返回空 dict。
    """
    if not ENABLED:
        return {}
    if interval is None:
        interval = REQUEST_INTERVAL
    seen = set()
    result = {}
    for url in urls:
        if not url or url in seen:
            continue
        seen.add(url)
        wb = archive_one(url, timeout=timeout)
        result[url] = wb
        if interval > 0:
            time.sleep(interval)
    return result


def archive_materials(materials, timeout=10):
    """从 decide.py meta['materials'] 列表中提取 link 并批量存档。

    返回存档映射 {url: wb_url_or_None}；写回 meta 请调用方处理。
    """
    links = [m.get("link") for m in (materials or []) if m.get("link")]
    return archive_many(links, timeout=timeout)


def main(argv=None):
    args = (argv or sys.argv)[1:]
    if not args:
        print("用法：python3 wayback.py <url> [<url2> ...]", file=sys.stderr)
        return 1
    # 命令行用途：强制启用（不看环境变量）
    orig = os.environ.get("GEOINTEL_WAYBACK_ENABLED")
    os.environ["GEOINTEL_WAYBACK_ENABLED"] = "1"
    # 重新导入常量不起作用，直接调用底层
    for url in args:
        wb = archive_one(url, timeout=15)
        if wb:
            print(f"OK  {url}\n    -> {wb}")
        else:
            print(f"FAIL {url}")
    if orig is None:
        os.environ.pop("GEOINTEL_WAYBACK_ENABLED", None)
    else:
        os.environ["GEOINTEL_WAYBACK_ENABLED"] = orig
    return 0


if __name__ == "__main__":
    sys.exit(main())
