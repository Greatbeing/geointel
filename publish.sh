#!/bin/bash
# publish.sh — 代码走 main，生成物走 artifacts 分支；没有变化就静默退出。
#
# 生成物（docs/、out/、scores.jsonl、forecasts.jsonl、questions.json.state.json）
# 已被 .gitignore 排除，不再进 main。改由同级目录的 geointel-artifacts 克隆
# 同步到 artifacts 分支，GitHub Pages 从 artifacts:/docs 发布。
# artifacts 目录可用 GEOINTEL_ARTIFACTS_DIR 覆盖；不存在时自动 clone 引导。
set +e
cd "$(dirname "$0")" || exit 1

MSG="${1:-update}"
ART="${GEOINTEL_ARTIFACTS_DIR:-$(dirname "$PWD")/geointel-artifacts}"

# 在当前仓库带防线地 rebase 后推送：2026-12-10 事故教训——pull --rebase 冲突后
# 无人处理，仓库卡死在 rebase 中间态，后续所有推送全部失败。两条防线：
# 1) -X ours：再生成页面的冲突自动取远端版本（本地反正马上重渲染）；
# 2) pull 失败立即 abort，绝不把 rebase 中间态留给下一轮。
push_branch() {
  local br="$1"
  for i in 1 2 3; do
    if ! git pull --rebase --autostash -q -X ours >/dev/null 2>&1; then
      git rebase --abort >/dev/null 2>&1
      git merge --abort >/dev/null 2>&1
    fi
    if [ -d .git/rebase-merge ] || [ -d .git/rebase-apply ]; then
      git rebase --abort >/dev/null 2>&1
    fi
    if git push -q origin "$br" >/dev/null 2>&1; then
      echo "publish: pushed $br $(git rev-parse --short HEAD)"
      return 0
    fi
    sleep 3
  done
  return 1
}

rc=0

# 1) rebase 掉行时可能丢掉 scores 行（-X ours 取远端），同步前补登，幂等
python3 score.py --backfill-missing >/dev/null 2>&1

# 2) 生成物同步到 artifacts 分支
if [ ! -d "$ART/.git" ]; then
  git clone -q -b artifacts --single-branch "$(git remote get-url origin)" "$ART" 2>/dev/null
fi
if [ -d "$ART/.git" ]; then
  rm -rf "$ART/docs" "$ART/out"
  [ -d docs ] && cp -a docs "$ART/docs"
  [ -d out ] && cp -a out "$ART/out"
  for f in scores.jsonl forecasts.jsonl questions.json.state.json; do
    [ -f "$f" ] && cp -a "$f" "$ART/$f"
  done
  ( cd "$ART" && git add -A 2>/dev/null )
  if ( cd "$ART" && git diff --cached --quiet ); then
    echo "publish: artifacts nothing to commit"
  else
    ( cd "$ART" && git -c user.name="geointel" -c user.email="geointel@local" commit -q -m "$MSG" )
    ( cd "$ART" && push_branch artifacts ) || rc=1
  fi
else
  echo "publish: artifacts clone failed ($ART)"
  rc=1
fi

# 3) 代码改动仍走 main（生成物已被 .gitignore 排除，不会误入）
git add -A 2>/dev/null
if git diff --cached --quiet; then
  echo "publish: main nothing to commit"
else
  git -c user.name="geointel" -c user.email="geointel@local" commit -q -m "$MSG" || rc=1
  push_branch main || rc=1
fi

if [ "$rc" -eq 0 ]; then
  python3 health.py record publish 0 >/dev/null 2>&1
else
  python3 health.py record publish 1 --note "git push failed 3x" >/dev/null 2>&1
fi
exit $rc
