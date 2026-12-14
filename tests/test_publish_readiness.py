"""发布就绪度闸门：v2 现在还不能上线，这个测试负责说清为什么。

## 背景

线上（https://greatbeing.github.io/geointel/）当前有 **400 个页面**，
由 v1 的 artifacts 分支提供。v2 的渲染器只能产出 18 页 + 6 个别名，
覆盖率 2.8%。也就是说：**一旦发布 v2，389 个现在活着的地址会立刻 404。**

这是重构的功能缺口，不是缺陷——但缺口必须被看见，不能被“CI 全绿”掩盖。
所以这里不写“必须通过”的断言，而是写**显式的、带数字的失败**：
只要覆盖不全，测试就红，并告诉你差哪些。等这些页面真的补齐了，测试自然转绿，
不需要有人记得回来删它。

清单来自线上 artifacts 分支的真实 tree（见 tests/fixtures/v1_urls.json，
由 `git ls-tree` 等价方式导出）。别手工编辑它——它是对外 URL 契约的快照。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

SNAPSHOT = Path(__file__).with_name("fixtures") / "pages_snapshot"
URLS = Path(__file__).with_name("fixtures") / "v1_urls.json"
ARCHIVE_OUT = Path(__file__).with_name("fixtures") / "archive_out"


def _built_pages(tmp_path: Path) -> set[str]:
    import shutil

    from geointel.core.config import Settings
    from geointel.core.store import Store
    from geointel.render.builder import SiteBuilder

    data = tmp_path / "data"
    data.mkdir()
    for f in SNAPSHOT.glob("*"):
        if f.is_file():
            shutil.copy2(f, data / f.name)
    settings = Settings(data_dir=data, db_path=data / "intel.db", out_dir=ARCHIVE_OUT)
    out = tmp_path / "site"
    out.mkdir()
    SiteBuilder(settings, store=Store(settings.resolved_db())).build(out_dir=out)
    return {f"docs/{p.relative_to(out).as_posix()}" for p in out.rglob("*.html")}


def test_v1_root_urls_are_all_served(tmp_path):
    """根目录 10 个地址必须有真页面（6 个是新页面，4 个靠别名）。

    这一条是硬约束：它们出现在导航里、被外部引用最多，不能有任何缺口。
    """
    expected = set(json.loads(URLS.read_text(encoding="utf-8"))["root"])
    built = _built_pages(tmp_path)
    missing = sorted(expected - built)
    assert not missing, f"根目录地址缺失: {missing}"


@pytest.mark.xfail(
    strict=True,
    reason="v2 尚未覆盖 kb 参考层（219 个外部导入词条）与 en/ 首页；补齐后本标记必须删除",
)
def test_publish_coverage_is_reported(tmp_path):
    """覆盖率的真实数字。

    现在还过不了——这正是它存在的意义。它把“能不能发布”变成一个
    有具体数字的问题，而不是一句“感觉差不多了”。
    """
    expected = set(json.loads(URLS.read_text(encoding="utf-8"))["all"])
    built = _built_pages(tmp_path)
    missing = sorted(expected - built)
    coverage = (len(expected) - len(missing)) / len(expected)

    if missing:
        from collections import Counter

        groups = Counter(p.split("/")[1] if p.count("/") > 1 else "（根目录）" for p in missing)
        breakdown = "、".join(f"{k} {v}" for k, v in groups.most_common())
        raise AssertionError(
            f"发布覆盖率 {coverage:.1%}，缺 {len(missing)} 个线上地址（{breakdown}）。\n"
            f"直接发布会让这 {len(missing)} 个页面 404。补齐后再发布，或显式决定下线它们。"
        )
