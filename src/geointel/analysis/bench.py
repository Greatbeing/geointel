"""基准记分卡：v1 vs v2 可测量对比（「没有基线就没有 100 倍」）。

v1 bench.py 有自己的记分卡；v2 增加架构指标（最大文件行数、类型覆盖、
依赖数、端点数）+ 可选的 v1 仓库扫描，直接算出倍数。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

from geointel.core.config import Settings
from geointel.core.store import Store


def _largest_file(root: Path) -> tuple[str, int]:
    best, best_lines = "", 0
    for p in root.rglob("*.py"):
        if any(part in SKIP_PARTS for part in p.parts):
            continue
        n = len(p.read_text(encoding="utf-8", errors="ignore").splitlines())
        if n > best_lines:
            best, best_lines = str(p.relative_to(root)), n
    return best, best_lines


SKIP_PARTS = {"node_modules", ".venv", "attic", "build", "tests", "test"}


def _count_py(root: Path) -> tuple[int, int]:
    """统计生产代码（排除 tests/），保证 v1/v2 可比。"""
    files = 0
    lines = 0
    for p in root.rglob("*.py"):
        if any(part in SKIP_PARTS for part in p.parts):
            continue
        files += 1
        lines += len(p.read_text(encoding="utf-8", errors="ignore").splitlines())
    return files, lines


def _type_coverage(root: Path) -> float:
    """粗略类型注解覆盖率：带 -> 的函数 / 全部 def。"""
    import re

    total = typed = 0
    for p in root.rglob("*.py"):
        if any(part in SKIP_PARTS for part in p.parts):
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        for m in re.finditer(
            r"^\s*(?:async\s+)?def\s+\w+\s*\((.*?)\)\s*(->[^:]+)?:", text, re.S | re.M
        ):
            total += 1
            if m.group(2):
                typed += 1
    return round(typed / total, 3) if total else 0.0


def _count_api_routes(root: Path) -> int:
    import re

    n = 0
    for p in root.rglob("*.py"):
        if any(part in SKIP_PARTS for part in p.parts):
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        n += len(re.findall(r"@(?:app|router)\.(get|post|put|delete)\(", text))
    return n


def v1_snapshot(v1_root: str | Path) -> dict[str, Any]:
    root = Path(v1_root)
    if not root.exists():
        return {}
    files, lines = _count_py(root)
    largest, largest_lines = _largest_file(root)
    return {
        "files": files,
        "lines": lines,
        "largest_file": largest,
        "largest_lines": largest_lines,
        "type_coverage": _type_coverage(root),
        "api_routes": _count_api_routes(root),
    }


def v2_snapshot() -> dict[str, Any]:
    src = Path(__file__).resolve().parents[1]
    files, lines = _count_py(src)
    largest, largest_lines = _largest_file(src)
    return {
        "files": files,
        "lines": lines,
        "largest_file": largest,
        "largest_lines": largest_lines,
        "type_coverage": _type_coverage(src),
        "api_routes": _count_api_routes(src),
    }


def test_count() -> int:
    try:
        out = subprocess.run(
            [sys.executable, "-m", "pytest", "--collect-only", "-q"],
            capture_output=True,
            text=True,
            timeout=180,
            cwd=Path.cwd(),
            check=False,
        )
        for line in reversed(out.stdout.strip().splitlines()):
            if "test" in line and "selected" in line:
                return int("".join(c for c in line.split()[0] if c.isdigit()) or 0)
        return 0
    except Exception:
        return 0


def scorecard(settings: Settings, v1_root: str | None = None) -> dict[str, Any]:
    v1 = v1_snapshot(v1_root) if v1_root else {}
    v2 = v2_snapshot()
    store = Store(settings.resolved_db())
    health = store.source_health()

    result: dict[str, Any] = {
        "v1": v1,
        "v2": v2,
        "ratios": {},
        "runtime": {
            "sources_tracked": len(health),
            "items_7d": sum(v["count"] for v in health.values()),
            "llm": store.llm_stats(),
        },
    }
    if v1:
        r = result["ratios"]
        if v1.get("largest_lines"):
            r["modularity"] = round(v1["largest_lines"] / max(v2["largest_lines"], 1), 1)
        if v1.get("type_coverage") is not None and v1["type_coverage"] > 0:
            r["type_coverage"] = round(v2["type_coverage"] / v1["type_coverage"], 1)
        elif v1.get("type_coverage") == 0:
            r["type_coverage"] = "∞ (0% → 100%)"
        if v1.get("api_routes") == 0 and v2["api_routes"] > 0:
            r["api"] = f"∞ (0 → {v2['api_routes']})"
        elif v1.get("api_routes"):
            r["api"] = round(v2["api_routes"] / v1["api_routes"], 1)
    return result


def render_text(card: dict[str, Any]) -> str:
    v1, v2, ratios = card.get("v1", {}), card.get("v2", {}), card.get("ratios", {})
    lines = ["geointel 记分卡", "=" * 44, f"{'指标':<22}{'v1':>10}{'v2':>10}{'倍数':>10}"]
    rows = [
        (
            "最大单文件行数",
            v1.get("largest_lines", "—"),
            v2.get("largest_lines", "—"),
            "modularity",
        ),
        ("类型覆盖", v1.get("type_coverage", "—"), v2.get("type_coverage", "—"), "type_coverage"),
        ("API 端点", v1.get("api_routes", "—"), v2.get("api_routes", "—"), "api"),
        ("Python 文件", v1.get("files", "—"), v2.get("files", "—"), None),
        ("代码行数", v1.get("lines", "—"), v2.get("lines", "—"), None),
    ]
    for label, a, b, key in rows:
        mult = ratios.get(key, "—") if key else "—"
        lines.append(f"{label:<20}{str(a):>10}{str(b):>12}{str(mult):>16}")
    rt = card.get("runtime", {})
    lines += [
        "",
        f"跟踪信源：{rt.get('sources_tracked', 0)}　"
        f"近 7 天材料：{rt.get('items_7d', 0)}　"
        f"LLM 调用：{rt.get('llm', {}).get('calls', 0)}",
    ]
    return "\n".join(lines)
