#!/usr/bin/env bash
# 让 v2 的历史"长在" v1 的 HEAD 上，这样在同一个仓库里能正常开 PR。
#
# 为什么需要这一步：v2 是全新仓库，与 v1 没有共同 git 历史。GitHub 建 PR 要求
# head 与 base 存在 merge base，否则返回 422 No commits between ...
#
# 做法：git replace --graft，把 v2 的根提交的父提交设成 v1 的 HEAD。
# 这是**本地视图**，不改任何历史对象，随时可撤销：
#
#     git replace -d <v2根提交>
#
# 用法：
#     bash scripts/graft_onto_v1.sh                 # 只在本仓库配置 graft
#     bash scripts/graft_onto_v1.sh --push-replace  # 额外推送 replace ref，让克隆方也看得到
set -euo pipefail

V1_REMOTE="${V1_REMOTE:-https://github.com/Greatbeing/geointel.git}"
V1_REF="${V1_REF:-main}"

cd "$(git rev-parse --show-toplevel)"

echo "==> 拉取 v1 历史（$V1_REMOTE $V1_REF）"
git fetch --quiet "$V1_REMOTE" "$V1_REF:refs/remotes/v1/$V1_REF"

v1_head=$(git rev-parse "refs/remotes/v1/$V1_REF")
root=$(git rev-list --max-parents=0 HEAD | tail -1)

echo "==> v1 HEAD    : $(git log -1 --format='%h %s' "$v1_head")"
echo "==> v2 根提交  : $(git log -1 --format='%h %s' "$root")"

if git merge-base --is-ancestor "$v1_head" HEAD 2>/dev/null; then
  echo "==> 已经连通，无需 graft"
  exit 0
fi

echo "==> 给 v2 根提交加父提交 $v1_head"
git replace --graft "$root" "$v1_head"

mb=$(git merge-base HEAD "$v1_head" || true)
if [[ "$mb" != "$v1_head" ]]; then
  echo "graft 后 merge-base 仍不对：$mb" >&2
  exit 1
fi
echo "==> merge-base 现在指向 v1 HEAD，可以正常开 PR"
echo "    区间提交数：$(git rev-list --count "$v1_head"..HEAD)"

if [[ "${1:-}" == "--push-replace" ]]; then
  echo "==> 推送 replace ref（让克隆方也能看到 graft 后的历史）"
  git push origin "refs/replace/$(git rev-parse "$root" | cut -c1-40)"
fi
