"""建站时的可选增强：显示层翻译、区域材料。

这些都**不是关键路径**——任何一步失败都只是页面少一块内容，绝不能让整站构建失败。
把它们从 builder.py 拿出来，是为了让「哪里会静默降级」一眼可见。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from geointel.core.models import Item
from geointel.observability.logging import get_logger

log = get_logger("render")


def load_translations(
    items: list[Item],
    client: Any,
    cache_path: Path | None,
    data_dir: Path,
) -> dict[str, str]:
    """英文标题的显示层译文。翻译不可用时退回空映射，页面显示原文。"""
    try:
        from geointel.analysis.i18n import translate_titles

        path = cache_path or (data_dir / "translations.json")
        return translate_titles([it.title for it in items], client, cache_path=path)
    except Exception as exc:  # noqa: BLE001 - 翻译永远不是关键路径
        log.warning("translate_failed", error=str(exc)[:200])
        return {}


def build_region_material(items: list[Item], memos: list[dict[str, Any]]) -> Any:
    """10+3 区域材料。筛选失败时退回空板块，其余页面照常构建。"""
    try:
        from geointel.analysis.region import amro_material

        return amro_material(items, memos)
    except Exception as exc:  # noqa: BLE001 - 板块失败不应阻断整站
        log.warning("region_material_failed", error=str(exc)[:200])
        from geointel.analysis.region import RegionalMaterial

        return RegionalMaterial()
