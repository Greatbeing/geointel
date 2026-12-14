"""发布流程：生成物走 artifacts，代码走代码分支。

这个模块的风险不是“功能不对”，而是**把仓库搞坏**。2026-12-10 那次事故：
`pull --rebase` 冲突后没人处理，仓库卡在 rebase 中间态，之后所有推送都失败，
而且报错看起来像网络问题。所以这里用真 git 仓库测，不打桩。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from geointel.core.config import Settings
from geointel.release.publish import (
    _in_rebase,
    ensure_artifacts_clone,
    publish,
    push_branch,
)


def _run(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """一个带 origin（裸仓库）和 artifacts 分支的最小仓库。"""
    origin = tmp_path / "origin.git"
    origin.mkdir()
    _run(origin, "init", "-q", "--bare", "-b", "main")

    work = tmp_path / "work"
    work.mkdir()
    _run(work, "init", "-q", "-b", "main")
    _run(work, "config", "user.email", "t@t")
    _run(work, "config", "user.name", "t")
    (work / "README.md").write_text("hello\n", encoding="utf-8")
    _run(work, "add", "-A")
    _run(work, "commit", "-q", "-m", "init")
    _run(work, "remote", "add", "origin", str(origin))
    _run(work, "push", "-q", "-u", "origin", "main")

    # artifacts 分支：线上站点就在它的 docs/ 下
    _run(work, "checkout", "-q", "-b", "artifacts")
    (work / "docs").mkdir()
    (work / "docs" / "index.html").write_text("<html>v1</html>\n", encoding="utf-8")
    _run(work, "add", "-A")
    _run(work, "commit", "-q", "-m", "artifacts init")
    _run(work, "push", "-q", "-u", "origin", "artifacts")
    _run(work, "checkout", "-q", "main")
    return work


def _settings(repo: Path, artifacts_dir: Path) -> Settings:
    return Settings(repo_root=repo, docs_dir=repo / "docs", artifacts_dir=artifacts_dir)


def test_publish_syncs_docs_to_artifacts(repo, tmp_path):
    """渲染产物应被同步到 artifacts 分支的 docs/，而不是留在主分支。"""
    docs = repo / "docs"
    docs.mkdir(exist_ok=True)
    (docs / "index.html").write_text("<html>v2</html>\n", encoding="utf-8")
    (docs / "about.html").write_text("<html>about</html>\n", encoding="utf-8")

    s = _settings(repo, tmp_path / "art")
    report = publish(s, message="render v2")

    assert report.artifacts_pushed, report.notes
    published = (tmp_path / "art" / "docs" / "index.html").read_text(encoding="utf-8")
    assert "v2" in published
    # 主分支不能出现生成物
    tracked = _run(repo, "ls-files").stdout
    assert "docs/index.html" not in tracked


def test_stale_pages_are_removed(repo, tmp_path):
    """已下线的页面必须从 artifacts 里消失，否则线上一份过期内容会长存。"""
    art = tmp_path / "art"
    assert ensure_artifacts_clone(_settings(repo, art)) is not None
    (art / "docs" / "gone.html").write_text("<html>old</html>\n", encoding="utf-8")
    _run(art, "add", "-A")
    _run(art, "commit", "-q", "-m", "stale")

    docs = repo / "docs"
    docs.mkdir(exist_ok=True)
    (docs / "index.html").write_text("<html>v2</html>\n", encoding="utf-8")

    publish(_settings(repo, art), message="clean")
    assert not (art / "docs" / "gone.html").exists()


def test_no_change_is_noop(repo, tmp_path):
    """没有变化时不该产生空提交。"""
    docs = repo / "docs"
    docs.mkdir(exist_ok=True)
    (docs / "index.html").write_text("<html>same</html>\n", encoding="utf-8")
    s = _settings(repo, tmp_path / "art")

    publish(s, message="first")
    second = publish(s, message="second")
    assert second.artifacts_noop, second.notes
    # artifacts 分支上只有一次 docs 提交
    log = _run(tmp_path / "art", "log", "--oneline", "--", "docs").stdout
    assert len(log.strip().splitlines()) == 2  # init + first


def test_dry_run_changes_nothing(repo, tmp_path):
    docs = repo / "docs"
    docs.mkdir(exist_ok=True)
    (docs / "index.html").write_text("<html>new</html>\n", encoding="utf-8")
    before = _run(repo, "rev-parse", "HEAD").stdout

    report = publish(_settings(repo, tmp_path / "art"), dry_run=True)
    assert report.artifacts_noop is False
    assert _run(repo, "rev-parse", "HEAD").stdout == before


def test_conflict_does_not_leave_rebase_state(repo, tmp_path):
    """核心防线：远端有冲突改动时，本地绝不能停在 rebase 中间态。"""
    art = tmp_path / "art"
    ensure_artifacts_clone(_settings(repo, art))

    # 在 origin 侧制造一个会和本地冲突的提交
    other = tmp_path / "other"
    _run(tmp_path, "clone", "-q", "-b", "artifacts", str(tmp_path / "origin.git"), str(other))
    _run(other, "config", "user.email", "o@o")
    _run(other, "config", "user.name", "o")
    (other / "docs" / "index.html").write_text("<html>remote wins</html>\n", encoding="utf-8")
    _run(other, "add", "-A")
    _run(other, "commit", "-q", "-m", "remote change")
    _run(other, "push", "-q", "origin", "artifacts")

    # 本地也改同一行
    (art / "docs" / "index.html").write_text("<html>local wins</html>\n", encoding="utf-8")
    _run(art, "add", "-A")
    _run(art, "commit", "-q", "-m", "local change")

    push_branch(art, "artifacts")
    assert not _in_rebase(art), "推送失败后仓库停在 rebase 中间态——这正是那次事故"


def test_missing_docs_dir_is_reported(repo, tmp_path):
    report = publish(_settings(repo, tmp_path / "art"))
    assert any("产物目录不存在" in n for n in report.notes)


def test_artifacts_clone_failure_is_explicit(tmp_path):
    """没有 origin 时不能静默成功。"""
    bare = tmp_path / "lonely"
    bare.mkdir()
    _run(bare, "init", "-q")
    assert ensure_artifacts_clone(_settings(bare, tmp_path / "nope")) is None


def test_generated_files_never_enter_code_branch_even_without_gitignore(repo, tmp_path):
    """这条不变量不能押在 .gitignore 上。

    写测试时真踩到了：仓库少了 ignore 规则，`git add -A` 就把渲染产物
    提交进了代码分支。配置文件是人为可改的，代码不能依赖它。
    """
    docs = repo / "docs"
    docs.mkdir(exist_ok=True)
    (docs / "index.html").write_text("<html>generated</html>\n", encoding="utf-8")
    (docs / "feed.xml").write_text("<rss/>\n", encoding="utf-8")
    # 故意不写 .gitignore

    publish(_settings(repo, tmp_path / "art"))
    tracked = _run(repo, "ls-files", "docs").stdout.strip()
    assert tracked == "", f"生成物混进了代码分支: {tracked}"


def test_code_changes_still_get_committed(repo, tmp_path):
    """剔除生成物不能连正常代码改动一起丢掉。"""
    docs = repo / "docs"
    docs.mkdir(exist_ok=True)
    (docs / "index.html").write_text("<html>x</html>\n", encoding="utf-8")
    (repo / "notes.py").write_text("print('hi')\n", encoding="utf-8")

    report = publish(_settings(repo, tmp_path / "art"))
    assert report.code_pushed, report.notes
    assert "notes.py" in _run(repo, "ls-files").stdout


def test_dry_run_does_not_touch_index(repo, tmp_path):
    """dry-run 必须只读：不能在索引里留下暂存物（第一次实现就踩了这个坑）。"""
    docs = repo / "docs"
    docs.mkdir(exist_ok=True)
    (docs / "index.html").write_text("<html>x</html>\n", encoding="utf-8")
    (repo / "new.py").write_text("x = 1\n", encoding="utf-8")

    publish(_settings(repo, tmp_path / "art"), dry_run=True)
    staged = _run(repo, "diff", "--cached", "--name-only").stdout.strip()
    assert staged == "", f"dry-run 弄脏了索引: {staged}"


def test_artifacts_failure_makes_publish_fail(repo, tmp_path):
    """生成物没发出去，就不算发布成功——哪怕代码推上去了。"""
    docs = repo / "docs"
    docs.mkdir(exist_ok=True)
    (docs / "index.html").write_text("<html>x</html>\n", encoding="utf-8")
    _run(repo, "remote", "remove", "origin")  # 无法克隆 artifacts

    report = publish(_settings(repo, tmp_path / "art"))
    assert "artifacts 克隆失败" in " ".join(report.notes)
    assert not report.ok, "生成物没发布却报告成功"


def test_refuses_to_wipe_vanished_subdirectories(repo, tmp_path):
    """本地渲染不全时，绝不能把线上子目录清空。

    v1 的现场记录：某次对全新数据库跑 render，kb_names 为空，
    245 个已提交的词条页被集体删除。本实现在 publish 里也会整目录同步，
    所以同样的坑必须挡住——子目录整块消失 = 渲染不完整，拒绝发布。
    """
    art = tmp_path / "art"
    ensure_artifacts_clone(_settings(repo, art))
    (art / "docs" / "kb").mkdir()
    (art / "docs" / "kb" / "aiib.html").write_text("<html>aiib</html>\n", encoding="utf-8")
    _run(art, "add", "-A")
    _run(art, "commit", "-q", "-m", "kb pages")

    docs = repo / "docs"
    docs.mkdir(exist_ok=True)
    (docs / "index.html").write_text("<html>no kb</html>\n", encoding="utf-8")

    report = publish(_settings(repo, art))
    assert not report.ok, "渲染不完整却报告发布成功"
    assert any("拒绝发布" in n for n in report.notes), report.notes
    assert (art / "docs" / "kb" / "aiib.html").exists(), "线上词条页被清空了"


def test_removes_only_actually_delisted_pages(repo, tmp_path):
    """子目录还在，只是少了个别页面——那是真的下线，应该删。"""
    art = tmp_path / "art"
    ensure_artifacts_clone(_settings(repo, art))
    (art / "docs" / "kb").mkdir()
    for n in ("a.html", "b.html"):
        (art / "docs" / "kb" / n).write_text("x\n", encoding="utf-8")
    _run(art, "add", "-A")
    _run(art, "commit", "-q", "-m", "two pages")

    docs = repo / "docs"
    (docs / "kb").mkdir(parents=True, exist_ok=True)
    (docs / "index.html").write_text("root\n", encoding="utf-8")
    (docs / "kb" / "a.html").write_text("a\n", encoding="utf-8")

    report = publish(_settings(repo, art))
    assert report.ok, report.notes
    assert (art / "docs" / "kb" / "a.html").exists()
    assert not (art / "docs" / "kb" / "b.html").exists()
