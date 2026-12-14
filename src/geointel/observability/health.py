"""健康检查：DB / 采集新鲜度 / LLM 网关 / 磁盘，状态机 + 问题集合变化才告警。

v1 health.py 记录/检查分离、问题集合变化才推送——语义保留。
v2：状态机（ok/degraded/down）、HTTP 探测可注入、结构化报告。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from geointel.core.config import Settings
from geointel.core.store import Store
from geointel.core.utils import dump_json, load_json, utcnow
from geointel.observability.logging import get_logger

log = get_logger("health")


@dataclass
class Check:
    name: str
    status: str  # ok | degraded | down
    detail: str = ""

    @property
    def healthy(self) -> bool:
        return self.status == "ok"


@dataclass
class HealthReport:
    checks: list[Check] = field(default_factory=list)
    generated_at: str = ""

    @property
    def status(self) -> str:
        if any(c.status == "down" for c in self.checks):
            return "down"
        if any(c.status == "degraded" for c in self.checks):
            return "degraded"
        return "ok"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "generated_at": self.generated_at,
            "checks": [
                {"name": c.name, "status": c.status, "detail": c.detail} for c in self.checks
            ],
        }


def check_db(store: Store) -> Check:
    try:
        store.connect().execute("SELECT 1").fetchone()
        n = store.connect().execute("SELECT COUNT(*) FROM items").fetchone()[0]
        return Check("db", "ok", f"{n} items")
    except Exception as exc:
        return Check("db", "down", str(exc)[:200])


def check_freshness(store: Store, hours: int = 30) -> Check:
    """各源最近成功抓取时间是否新鲜。

    优先用采集水位里的 last_ok：它是「这个源最近一次成功拉取」的直接证据。
    只看 items 的 fetched/MAX 会被数据本身误导——一个停了 30 天的源，只要历史
    条目在窗口内出现过，就会算成 fresh；反过来说，回填老数据也会把它算成 fresh。
    水位缺失（例如刚部署还没采集过）时才回落到条目聚合。
    """
    watermarks = store.all_watermarks()
    health = store.source_health(days=2)
    if watermarks:
        health = {
            name: {
                "count": health.get(name, {}).get("count", 0),
                "last_fetched": wm.get("last_ok") or wm.get("last_fetched") or "",
            }
            for name, wm in watermarks.items()
        }
    if not health:
        return Check("freshness", "degraded", "no items in 2 days")
    cutoff = utcnow() - timedelta(hours=hours)
    fresh = 0
    for info in health.values():
        lf = info.get("last_fetched") or ""
        try:
            if datetime.fromisoformat(lf.replace("Z", "+00:00")) >= cutoff:
                fresh += 1
        except ValueError:
            continue
    ratio = fresh / len(health)
    status = "ok" if ratio >= 0.7 else ("degraded" if ratio >= 0.3 else "down")
    return Check("freshness", status, f"{fresh}/{len(health)} sources fresh in {hours}h")


def check_gateway(url: str, probe: Callable[[str], bool] | None = None) -> Check:
    """网关可达性（不消耗生成配额：只探 /v1/models 或根路径）。"""
    if probe is None:

        def probe(u: str) -> bool:  # noqa: D401
            import urllib.error
            import urllib.request

            for path in ("/v1/models", "/healthz", "/"):
                try:
                    with urllib.request.urlopen(u.rstrip("/") + path, timeout=5) as r:
                        return 200 <= int(r.status) < 500
                except urllib.error.HTTPError as exc:
                    if exc.code < 500:
                        return True
                except Exception as exc:  # noqa: BLE001 - 探活失败按不可达处理
                    log.debug("gateway_probe_failed", path=path, error=str(exc))
                    continue
            return False

    try:
        ok = probe(url)
        return Check("llm_gateway", "ok" if ok else "degraded", url)
    except Exception as exc:
        return Check("llm_gateway", "down", str(exc)[:200])


def check_disk(path: Path, min_gb: float = 1.0) -> Check:
    import shutil

    try:
        free = shutil.disk_usage(path).free / (1024**3)
        status = "ok" if free >= min_gb else "degraded"
        return Check("disk", status, f"{free:.1f} GB free")
    except Exception as exc:
        return Check("disk", "down", str(exc)[:200])


def run_checks(
    settings: Settings, store: Store | None = None, probe: Callable[[str], bool] | None = None
) -> HealthReport:
    store = store or Store(settings.resolved_db())
    checks = [check_db(store), check_freshness(store), check_disk(settings.resolved_data().parent)]
    if settings.llm_gateway:
        checks.append(check_gateway(settings.llm_gateway, probe))
    report = HealthReport(checks, utcnow().isoformat(timespec="seconds"))
    log.info(
        "health_checked", status=report.status, problems=[c.name for c in checks if not c.healthy]
    )
    return report


def diff_problems(previous_path: Path, report: HealthReport) -> list[str]:
    """问题集合变化才推送（v1 语义）。返回新增问题描述。"""
    prev = load_json(previous_path, default={}) or {}
    prev_set = set(prev.get("problems", []))
    cur_set = {f"{c.name}:{c.status}" for c in report.checks if not c.healthy}
    dump_json(previous_path, {"problems": sorted(cur_set), "at": report.generated_at})
    return sorted(cur_set - prev_set)
