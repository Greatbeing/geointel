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
# 归档页来自 out/。冻结基线只锁 18 个真实页面，但构建过程会读 out/，
# 固定它才能保证不同机器上构建出同样的站点。
ARCHIVE_OUT = Path(__file__).with_name("fixtures") / "archive_out"


def _snapshot_data() -> Path:
    """页面基线用的固定数据快照。

    为什么不直接用 data/：每天的采集都会让首页、区域页、校准页的**内容**变化，
    那不是我们想守的东西。基线要守的是「同样的数据，渲染结果不变」。
    数据变化导致的页面变化是正常的、也不需要 REVIEW。
    """
    return SNAPSHOT


def _render(tmp_path: Path) -> tuple[dict[str, str], set[str]]:
    """用固定快照渲染一次完整站点，不碰仓库里的 docs/。

    返回 (真实页面哈希, 站点里全部 HTML 文件名)。别名跳转页不算真实页面——
    它们的内容由 tests/test_redirect_aliases.py 按契约断言，而不是按哈希锁住
    （跳转页将来加一个样式就会变，不该触发“页面变了”的警报）。
    """
    from geointel.core.config import Settings
    from geointel.core.store import Store
    from geointel.render.aliases import LEGACY_ALIASES
    from geointel.render.builder import SiteBuilder

    data = tmp_path / "data"
    data.mkdir()
    for f in _snapshot_data().glob("*"):
        if f.is_file():
            shutil.copy2(f, data / f.name)

    settings = Settings(data_dir=data, db_path=data / "intel.db", out_dir=ARCHIVE_OUT)
    out = tmp_path / "site"
    out.mkdir()
    builder = SiteBuilder(settings, store=Store(settings.resolved_db()))
    builder.build(out_dir=out)

    aliases = {name for name in LEGACY_ALIASES if "/" not in name}
    all_pages = {p.relative_to(out).as_posix() for p in out.rglob("*.html")}
    # 键用相对路径，不只文件名：kb/<slug>.html 移进子目录后，用文件名会和
    # 根目录的老名字撞车（kb-美联储.html vs 美联储.html 看不出层次差异）。
    hashes = {
        p.relative_to(out).as_posix(): hashlib.sha256(
            _normalize(p.read_text(encoding="utf-8")).encode()
        ).hexdigest()
        for p in sorted(out.rglob("*.html"))
        if p.name not in aliases
    }
    return hashes, all_pages


# 页脚的「12 月 14 日 02:00 UTC 更新」每次构建都不同，属于噪声，归一化后再比。
_TS = re.compile(r"\d{1,2} 月 \d{1,2} 日 \d{2}:\d{2} UTC 更新")


def _normalize(html: str) -> str:
    return _TS.sub("<TS> UTC 更新", html)


def test_pages_unchanged(tmp_path):
    actual, _on_disk = _render(tmp_path)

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


def test_legacy_urls_exist_on_disk(tmp_path):
    """v1 的旧地址必须真的坐在构建产物里——哈希基线不覆盖别名页，这里补上。"""
    from geointel.render.aliases import LEGACY_ALIASES

    _hashes, on_disk = _render(tmp_path)
    missing = sorted(u for u in LEGACY_ALIASES if u not in on_disk)
    assert not missing, f"旧地址的跳转页没有生成: {missing}"
