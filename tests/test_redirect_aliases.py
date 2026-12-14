"""旧 URL 契约：v1 已经发出去的地址，重构后必须继续可达。

这是对外契约，不是内部实现细节——读者书签、外部引用、搜索引擎索引都指着
这些地址。所以不靠“记得别删”，而是每次构建都断言一遍。

同时守住一条反面：跳转目标必须真实存在。生成一个把人送到 404 的跳转页，
比不生成更糟。
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from geointel.render.aliases import LEGACY_ALIASES, render_alias, write_aliases

SNAPSHOT = Path(__file__).with_name("fixtures") / "pages_snapshot"
# 归档测试要有 out/ 的输入。不能依赖仓库里的 out/（被 .gitignore 排除，
# CI 检出后根本没有），所以用固定 fixture。
ARCHIVE_OUT = Path(__file__).with_name("fixtures") / "archive_out"

# v1 线上真实存在的页面（2026-12 核对 https://greatbeing.github.io/geointel/）。
# 新增条目时先确认旧站确实有这个地址，否则就是凭空发明一个 URL。
V1_LIVE_URLS = {
    "index.html",
    "alerts.html",
    "calibration.html",
    "decisions.html",
    "macro.html",
    "macro-weekly/index.html",
    "methodology.html",
    "pillars.html",
    "search.html",
    "track-record.html",
}


def _build(tmp_path: Path) -> Path:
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
    return out


def test_every_v1_url_still_resolves(tmp_path):
    """v1 的 10 个地址，v2 站点里一个都不能少。"""
    out = _build(tmp_path)
    missing = sorted(u for u in V1_LIVE_URLS if not (out / u).exists())
    assert not missing, f"重构后丢失的旧地址: {missing}"


@pytest.mark.parametrize(("old", "new"), sorted(LEGACY_ALIASES.items()))
def test_alias_points_at_existing_page(tmp_path, old, new):
    """跳转页的目标必须真实存在（否则等于把人送到 404）。"""
    out = _build(tmp_path)
    assert (out / new).exists(), f"{old} 指向的 {new} 不存在"
    html = (out / old).read_text(encoding="utf-8")
    assert f'href="../{new}"' in html or f'href="{new}"' in html


@pytest.mark.parametrize(("old", "new"), sorted(LEGACY_ALIASES.items()))
def test_alias_uses_relative_target(old, new):
    """站点发布在 /geointel/ 子目录下，绝对路径 /foo.html 会跑到域名根上去。"""
    html = render_alias(old, new)
    up = "../" * old.count("/")
    assert f'content="1;url={up}{new}"' in html
    assert not re.search(rf'(href|url)="/{re.escape(new)}"', html)


def test_alias_declares_canonical():
    """canonical 让搜索引擎合并权重，别再让新旧地址各算一份。"""
    html = render_alias("calibration.html", "forecasts.html")
    assert 'rel="canonical" href="https://greatbeing.github.io/geointel/forecasts.html"' in html
    assert 'name="robots" content="noindex,follow"' in html


def test_macro_weekly_is_a_real_page_not_a_redirect(tmp_path):
    """macro-weekly/index.html 是真实归档页，不能被跳转页覆盖。

    曾经它是别名（指向首页），而归档渲染又往同一个路径写目录页——
    别名先写、归档后写，谁在后面谁赢，线上归档入口就这么消失过一次。
    现在别名表里没有它，并且 write_aliases 见到已存在的真实页面会直接报错。
    """
    out = _build(tmp_path)
    assert "macro-weekly/index.html" not in LEGACY_ALIASES
    html = (out / "macro-weekly" / "index.html").read_text(encoding="utf-8")
    assert "页面已迁移" not in html


def test_missing_target_fails_loudly(tmp_path):
    """目标不存在时必须构建期报错，不能静默产出坏跳转页。"""
    out = tmp_path / "site"
    out.mkdir()
    with pytest.raises(FileNotFoundError, match="不存在的页面"):
        write_aliases(out)


def test_alias_never_overwrites_a_real_page(tmp_path):
    """别名不许覆盖真实页面——一个地址只能有一个主人。"""
    out = tmp_path / "site"
    out.mkdir()
    # 目标齐备；本次构建的真实页面占用了 decisions.html 这个旧地址
    for target in LEGACY_ALIASES.values():
        (out / target).write_text("real\n", encoding="utf-8")
    with pytest.raises(FileExistsError, match="覆盖本次构建的真实页面"):
        write_aliases(out, real_pages={"decisions.html"})


def test_alias_not_counted_as_real_page(tmp_path):
    """别名页不计入 pages 数：报告里 should 是 18 页 + 6 个别名。"""
    from geointel.core.config import Settings
    from geointel.core.store import Store
    from geointel.render.builder import SiteBuilder

    data = tmp_path / "data"
    data.mkdir()
    for f in SNAPSHOT.glob("*"):
        if f.is_file():
            shutil.copy2(f, data / f.name)
    settings = Settings(data_dir=data, db_path=data / "intel.db")
    out = tmp_path / "site"
    out.mkdir()
    report = SiteBuilder(settings, store=Store(settings.resolved_db())).build(out_dir=out)
    assert len(report.aliases) == len(LEGACY_ALIASES)
    assert not set(report.aliases) & set(report.pages)


def test_rebuild_in_same_dir_is_idempotent(tmp_path):
    """同一目录连建两次不能炸。

    真踩过：第一次构建留下别名页，第二次构建把它当成「真实页面」拦住，
    FileExistsError。别名页带身份标记，自己的旧产物允许覆盖。
    """
    out = tmp_path / "site"
    out.mkdir()
    for target in LEGACY_ALIASES.values():
        (out / target).write_text("real\n", encoding="utf-8")
    real = set(LEGACY_ALIASES.values())
    write_aliases(out, real_pages=real)
    first = (out / "calibration.html").read_text(encoding="utf-8")
    write_aliases(out, real_pages=real)  # 再来一次
    assert (out / "calibration.html").read_text(encoding="utf-8") == first
