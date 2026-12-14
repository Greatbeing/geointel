"""页面冻结基线：主站 Pages 的输出不得变化。

用户明确要求「主 pages 一点也不要动，只优化底层代码和项目逻辑」。这条约束
没法靠自觉遵守——重构渲染层时顺手改一个类名或文案，页面就变了。所以这里把
每个页面正文的 sha256 固定下来：只要渲染结果有一个字节不同，测试立刻失败。

刷新基线（仅在确认页面变更是有意的之后）：
    UPDATE_PAGE_BASELINE=1 PYTHONPATH=src python3 -m pytest tests/test_pages_frozen.py
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from pathlib import Path

import pytest

BASELINE = Path(__file__).with_name("page_baseline.json")
SNAPSHOT = Path(__file__).with_name("fixtures") / "pages_snapshot"


def _snapshot_data() -> Path:
    """页面基线用的固定数据快照。

    为什么不直接用 data/：每天的采集都会让首页、区域页、校准页的**内容**变化，
    那不是我们想守的东西。基线要守的是「同样的数据，渲染结果不变」。
    数据变化导致的页面变化是正常的、也不需要 REVIEW。
    """
    return SNAPSHOT


def _render(tmp_path: Path) -> dict[str, str]:
    """用固定快照渲染一次完整站点，不碰仓库里的 docs/。"""
    from geointel.core.config import Settings
    from geointel.core.store import Store
    from geointel.render.builder import SiteBuilder

    data = tmp_path / "data"
    data.mkdir()
    for f in _snapshot_data().glob("*"):
        if f.is_file():
            shutil.copy2(f, data / f.name)

    settings = Settings(data_dir=data, db_path=data / "intel.db")
    out = tmp_path / "site"
    out.mkdir()
    builder = SiteBuilder(settings, store=Store(settings.resolved_db()))
    builder.build(out_dir=out)
    return {
        p.name: hashlib.sha256(_normalize(p.read_text(encoding="utf-8")).encode()).hexdigest()
        for p in sorted(out.glob("*.html"))
    }


# 页脚的「12 月 14 日 02:00 UTC 更新」每次构建都不同，属于噪声，归一化后再比。
_TS = re.compile(r"\d{1,2} 月 \d{1,2} 日 \d{2}:\d{2} UTC 更新")


def _normalize(html: str) -> str:
    return _TS.sub("<TS> UTC 更新", html)


def test_pages_unchanged(tmp_path):
    actual = _render(tmp_path)

    if os.environ.get("UPDATE_PAGE_BASELINE") == "1" or not BASELINE.exists():
        BASELINE.write_text(json.dumps(actual, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        pytest.skip("基线已写入/更新")

    expected = json.loads(BASELINE.read_text(encoding="utf-8"))
    changed = sorted(k for k in expected.keys() & actual.keys() if expected[k] != actual[k])
    added = sorted(actual.keys() - expected.keys())
    removed = sorted(expected.keys() - actual.keys())

    problems = []
    if changed:
        problems.append(f"内容变了的页面: {changed}")
    if added:
        problems.append(f"新增页面: {added}")
    if removed:
        problems.append(f"消失的页面: {removed}")
    assert not problems, "页面输出发生变化（用户要求页面保持不变）：" + "；".join(problems)
