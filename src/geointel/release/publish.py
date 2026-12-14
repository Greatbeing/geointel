"""发布：代码走代码分支，生成物走 artifacts 分支。

这是 v1 `publish.sh` 的迁移。它看着像“只是个 git 脚本”，但它是整个项目
**唯一**把渲染产物送上线的路径。v2 重构时漏掉了它，结果是：渲染得再好，
也没有任何命令能把站点发出去——而 GitHub Pages 配的正是 `artifacts:/docs`。

## 为什么生成物不进主分支

`docs/*.html` 是构建产物，每天重生成一遍。让它进主分支有两个后果：
一是 diff 被几十万行 HTML 淹没，代码评审失效；二是合并冲突出现在
生成物上，无法有意义地解决。所以 v1 就把两者彻底分开了，v2 沿用。

## 2026-12-10 事故与两条防线

那次 `pull --rebase` 冲突后没人处理，仓库卡在 rebase 中间态，之后**所有**
推送全部失败，而且失败信息看起来像网络问题。`publish.sh` 因此加了两道防线：

1. `-X ours`：生成物冲突自动取远端版本——本地反正马上重渲染覆盖；
2. `pull` 失败立刻 `rebase --abort`，绝不把中间态留给下一轮。

v2 里改成用 `git pull --rebase` 的退出码判断 + 显式 abort，
并在推送前检查 `.git/rebase-merge` / `rebase-apply` 残留目录。
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from geointel.core.config import Settings
from geointel.observability.logging import get_logger

log = get_logger(__name__)

# 除 docs/ 之外，v1 还会把这几样一起发上去（记分卡、预测台账、问答状态）。
# 缺了它们，线上页面的“判断账本”和“复盘”区块会读到空数据。
EXTRA_ARTIFACTS = ("scores.jsonl", "forecasts.jsonl", "questions.json.state.json")


@dataclass
class PublishReport:
    ok: bool = False
    artifacts_commit: str = ""
    artifacts_pushed: bool = False
    artifacts_noop: bool = True
    code_commit: str = ""
    code_pushed: bool = False
    code_noop: bool = True
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "artifacts_pushed": self.artifacts_pushed,
            "artifacts_commit": self.artifacts_commit[:8],
            "artifacts_noop": self.artifacts_noop,
            "code_pushed": self.code_pushed,
            "code_commit": self.code_commit[:8],
            "code_noop": self.code_noop,
            "notes": self.notes,
        }


def _git(repo: Path, *args: str, check: bool = False) -> subprocess.CompletedProcess:
    # 参数全部来自本模块内部的常量与 git 自身输出，不接受外部拼接的命令串
    return subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607 - git 由 PATH 解析，与 v1 publish.sh 行为一致
        cwd=repo,
        capture_output=True,
        text=True,
        check=check,
        timeout=180,
    )


def _has_staged_changes(repo: Path) -> bool:
    return _git(repo, "diff", "--cached", "--quiet").returncode != 0


# 生成物：它们的归宿只有 artifacts 分支。这条规则由代码强制，不依赖 .gitignore——
# 写测试时就踩到了：仓库少了对应 ignore 规则，`git add -A` 直接把渲染产物
# 提交进了代码分支。配置文件是人为可改的，不变量不能押在它上面。
GENERATED_PATTERNS = ("docs/*.html", "docs/*.xml", "docs/render_manifest.json", "docs/search.json")


def _stage_code_changes(repo: Path) -> tuple[bool, list[str]]:
    """暂存代码改动，并把误入的生成物踢出去。返回 (有无改动, 被剔除的路径)。"""
    _git(repo, "add", "-A")
    stripped: list[str] = []
    for pattern in GENERATED_PATTERNS:
        listed = _git(repo, "diff", "--cached", "--name-only", "--", pattern)
        paths = [x for x in listed.stdout.split("\n") if x.strip()]
        if paths:
            _git(repo, "reset", "-q", "HEAD", "--", *paths)
            stripped.extend(paths)
    return _has_staged_changes(repo), stripped


def _short_head(repo: Path) -> str:
    r = _git(repo, "rev-parse", "HEAD")
    return r.stdout.strip() if r.returncode == 0 else ""


def _in_rebase(repo: Path) -> bool:
    return (repo / ".git" / "rebase-merge").exists() or (repo / ".git" / "rebase-apply").exists()


def _abort_rebase(repo: Path) -> None:
    if _in_rebase(repo):
        _git(repo, "rebase", "--abort")
        _git(repo, "merge", "--abort")


def push_branch(repo: Path, branch: str, attempts: int = 3) -> bool:
    """带防线地推送一个分支。

    失败重试三次；任何一次 rebase 冲突都立即 abort，避免重演 2026-12-10
    那种“仓库卡死、后续所有推送都失败”的状态。
    """
    for i in range(attempts):
        pulled = _git(repo, "pull", "--rebase", "--autostash", "-q", "-X", "ours")
        if pulled.returncode != 0:
            _abort_rebase(repo)
        if _in_rebase(repo):
            _abort_rebase(repo)
        if _git(repo, "push", "-q", "origin", branch).returncode == 0:
            return True
        log.warning("push_retry", branch=branch, attempt=i + 1)
    return False


def ensure_artifacts_clone(settings: Settings) -> Path | None:
    """artifacts 分支的本地克隆；不存在就引导克隆一次。"""
    art = Path(settings.artifacts_dir)
    if (art / ".git").exists():
        return art
    origin = _git(Path(settings.repo_root), "remote", "get-url", "origin")
    if origin.returncode != 0:
        return None
    art.parent.mkdir(parents=True, exist_ok=True)
    cloned = subprocess.run(  # noqa: S603
        [  # noqa: S607
            "git",
            "clone",
            "-q",
            "-b",
            "artifacts",
            "--single-branch",
            origin.stdout.strip(),
            str(art),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    return art if cloned.returncode == 0 else None


def sync_docs(src: Path, dst: Path, notes: list[str]) -> None:
    """把渲染产物同步到 artifacts/docs。

    `src` 想删的文件，`dst` 里跟着删；但**子目录整块消失**是本地渲染不完整
    的信号（比如数据库里没有 kb 数据），这种情况拒绝执行而不是清空线上。
    v1 曾因此丢掉 245 个已提交的词条页。
    """
    dst.mkdir(parents=True, exist_ok=True)

    src_subdirs = {p.name for p in src.iterdir() if p.is_dir()}
    dst_subdirs = {p.name for p in dst.iterdir() if p.is_dir()}
    vanished = sorted(dst_subdirs - src_subdirs)
    if vanished:
        raise RuntimeError(
            "拒绝发布：本地产物里没有这些线上目录 "
            + "、".join(vanished)
            + "。这几乎总是渲染不完整（数据缺失），而不是整批下线。"
            "若确实要下线，请先手工删除 artifacts 里的对应目录。"
        )

    # 逐文件覆盖
    for f in src.rglob("*"):
        if f.is_file():
            target = dst / f.relative_to(src)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, target)

    # 删除源里已经没有、目标里还留着的页面（真正的下线）
    for f in sorted(dst.rglob("*"), reverse=True):
        if f.is_file() and not (src / f.relative_to(dst)).exists():
            f.unlink()
            notes.append(f"artifacts 移除已下线文件：{f.relative_to(dst)}")


def publish(settings: Settings, message: str = "update", dry_run: bool = False) -> PublishReport:
    repo = Path(settings.repo_root)
    report = PublishReport()

    # 1) 生成物同步到 artifacts 分支
    art = ensure_artifacts_clone(settings)
    if art is None:
        report.notes.append("artifacts 克隆失败，生成物未发布")
    else:
        docs = Path(settings.docs_dir)
        src_docs = docs if docs.is_absolute() else repo / docs
        if not src_docs.exists():
            report.notes.append(f"产物目录不存在：{src_docs}（先跑 geointel render）")
        else:
            # 同步而不是整目录替换。v1 为这件事栽过两次：
            #   - 整目录保留：已下线的页面一直挂着一份过期内容；
            #   - 整目录清空：本地渲染不全时，线上页面被集体删光。
            #     render.py 里那句「kb_names 为空曾把 245 个已提交的词条页清空」
            #     就是第二次事故的现场记录。
            # 折中做法：按源目录逐文件覆盖，再多一条保护——**子目录整块消失**
            # 视为本地渲染不完整，拒绝执行（宁可发不出去，也不清空线上）。
            try:
                sync_docs(src_docs, art / "docs", report.notes)
            except RuntimeError as exc:
                report.notes.append(str(exc))
                report.ok = False
                log.error("publish_refused", reason=str(exc))
                return report
            for name in EXTRA_ARTIFACTS:
                for base in (repo, repo / "data"):
                    candidate = base / name
                    if candidate.is_file():
                        shutil.copy2(candidate, art / name)
                        break
            _git(art, "add", "-A")
            if _has_staged_changes(art):
                if dry_run:
                    report.artifacts_noop = False
                    report.notes.append("dry-run：artifacts 有变更未提交")
                else:
                    c = _git(
                        art,
                        "-c",
                        "user.name=geointel",
                        "-c",
                        "user.email=geointel@local",
                        "commit",
                        "-q",
                        "-m",
                        message,
                    )
                    if c.returncode != 0:
                        report.notes.append(f"artifacts 提交失败：{c.stderr.strip()}")
                    else:
                        report.artifacts_noop = False
                        report.artifacts_commit = _short_head(art)
                        report.artifacts_pushed = push_branch(art, "artifacts")
            else:
                report.notes.append("artifacts 无变化")

    # 2) 代码改动走当前分支（生成物已被 .gitignore 排除，不会误入）
    branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() or "main"
    if dry_run:
        # dry-run 必须只读。这里只数「有没有东西要发」，不执行 git add——
        # 否则会在用户的工作区留下暂存物，一个检查动作不该有副作用。
        pending = _git(repo, "status", "--porcelain").stdout.strip()
        report.code_noop = not pending
        if pending:
            report.notes.append(f"dry-run：{branch} 有变更未提交")
        report.ok = art is not None
        log.info("published", **_kv(report))
        return report

    has_code, stripped = _stage_code_changes(repo)
    if stripped:
        report.notes.append(f"已剔除 {len(stripped)} 个生成物，它们只属于 artifacts 分支")
    if has_code:
        c = _git(
            repo,
            "-c",
            "user.name=geointel",
            "-c",
            "user.email=geointel@local",
            "commit",
            "-q",
            "-m",
            message,
        )
        if c.returncode != 0:
            report.notes.append(f"代码提交失败：{c.stderr.strip()}")
        else:
            report.code_noop = False
            report.code_commit = _short_head(repo)
            report.code_pushed = push_branch(repo, branch)
    else:
        report.notes.append(f"{branch} 无变化")

    # artifacts 是站点上线的唯一通道：它失败就是发布失败，哪怕代码推上去了。
    # 反过来（代码没推成功）也一样。只有 dry-run 允许「有待发布内容」当成功。
    artifacts_ok = report.artifacts_pushed or (report.artifacts_noop and art is not None)
    code_ok = report.code_pushed or report.code_noop
    report.ok = bool(artifacts_ok and code_ok)
    log.info("published", **_kv(report))
    return report


def _kv(r: PublishReport) -> dict:
    return {
        "ok": r.ok,
        "artifacts_pushed": r.artifacts_pushed,
        "code_pushed": r.code_pushed,
        "noop": r.artifacts_noop and r.code_noop,
    }
