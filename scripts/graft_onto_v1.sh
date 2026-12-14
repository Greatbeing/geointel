#!/usr/bin/env bash
# 让 v2 的历史真正接在 v1 的 HEAD 上，这样在同一个仓库里能正常开 PR。
#
# 为什么需要这一步：v2 是全新仓库，与 v1 没有共同 git 历史。GitHub 建 PR 要求
# head 与 base 存在 merge base，否则返回 422 No commits between ...
#
# 为什么不能用 git replace --graft：那只是**本地视图**替换，提交对象本身没变，
# 推送出去的根提交依然没有父提交，远端算不出 merge-base（踩过这个坑）。
# 必须真正重写父提交。
#
# 做法：git filter-branch --parent-filter，给 v2 的根提交补上 v1 HEAD 作为父提交。
#   - 所有提交的 tree 完全不变（文件内容一个字节都不动）；
#   - 25 个 v2 提交会生成新的 SHA（因为父提交变了），这是重写历史的固有代价；
#   - v1 的 542 个提交成为祖先，PR 区间正好是这 25 个；
#   - 原分支保留为 feat/v2-rewrite-backup，不满意可以整个丢掉。
#
# 用法：
#     bash scripts/graft_onto_v1.sh
#     bash scripts/push_pr.sh
set -euo pipefail

V1_REMOTE="${V1_REMOTE:-https://github.com/Greatbeing/geointel.git}"
V1_REF="${V1_REF:-main}"
BRANCH="${BRANCH:-feat/v2-rewrite}"

cd "$(git rev-parse --show-toplevel)"

if [[ -n "$(git status --porcelain)" ]]; then
  echo "工作区不干净，先提交或 stash 再跑。" >&2
  exit 1
fi

current=$(git rev-parse --abbrev-ref HEAD)
if [[ "$current" != "$BRANCH" ]]; then
  echo "请先切到 $BRANCH（当前是 $current）" >&2
  exit 1
fi

echo "==> 拉取 v1 历史（$V1_REMOTE $V1_REF）"
git fetch --quiet "$V1_REMOTE" "$V1_REF:refs/remotes/v1/$V1_REF"
v1_head=$(git rev-parse "refs/remotes/v1/$V1_REF")

if git merge-base --is-ancestor "$v1_head" HEAD 2>/dev/null; then
  echo "==> 已经接上了，无需重写"
  exit 0
fi

tree_before=$(git rev-parse HEAD^{tree})
echo "==> v1 HEAD   : $(git log -1 --format='%h %s' "$v1_head")"
echo "==> 改写前 tree: $tree_before"

# 备份原分支，重写后 SHA 会变，留条退路
backup="${BRANCH}-prebackport"
git branch -f "$backup" HEAD
echo "==> 原分支已备份为 $backup"

echo "==> 重写父提交（只改父指针，不动任何文件内容）"
FILTER_BRANCH_SQUELCH_WARNING=1 git filter-branch -f \
  --parent-filter "sed \"s/^\$/-p $v1_head/\"" HEAD >/dev/null

# 用远端视角校验：禁用 replace refs，确认真的连通了
tree_after=$(git rev-parse HEAD^{tree})
if [[ "$tree_before" != "$tree_after" ]]; then
  echo "文件内容变了，中止：$tree_before -> $tree_after" >&2
  git reset --hard "$backup" >/dev/null
  exit 1
fi

mb=$(GIT_NO_REPLACE_OBJECTS=1 git merge-base HEAD "$v1_head")
if [[ "$mb" != "$v1_head" ]]; then
  echo "merge-base 不对：$mb（应为 $v1_head）" >&2
  exit 1
fi

echo "==> 完成"
echo "    tree 未变（$tree_after）"
echo "    merge-base 指向 v1 HEAD"
echo "    PR 区间提交数：$(GIT_NO_REPLACE_OBJECTS=1 git rev-list --count "$v1_head"..HEAD)"
echo
echo "撤销：git reset --hard $backup"
