#!/bin/bash
# publish.sh — 代码走 main，生成物走 artifacts 分支；没有变化就静默退出。
#
# 生成物（docs/、out/、scores.jsonl、forecasts.jsonl、questions.json.state.json）
# 已被 .gitignore 排除，不再进 main。改由同级目录的 geointel-artifacts 克隆
# 同步到 artifacts 分支，GitHub Pages 从 artifacts:/docs 发布。
# artifacts 目录可用 GEOINTEL_ARTIFACTS_DIR 覆盖；不存在时自动 clone 引导。
#
# 发布纪律（评审第一阶段）：
# - 失败关闭：publish_guard.py 先校验 docs/index.html、页面数、search.json、
#   kb.html、en/index.html、scoring-rubric.md；不达标直接中止，artifacts 原状保留。
# - 原子替换：先在 artifacts 内临时目录构建完整副本，再逐项原子换入。
# - flock：与各 run-*.sh 共用 .geointel-publish.lock，串行化 render / publish / git。
set +e
cd "$(dirname "$0")" || exit 1

MSG="${1:-update}"
ART="${GEOINTEL_ARTIFACTS_DIR:-$(dirname "$PWD")/geointel-artifacts}"
MIN_PAGES="${GEOINTEL_MIN_PAGES:-8}"
LOCK_FILE="${GEOINTEL_LOCK_FILE:-$PWD/.geointel-publish.lock}"
LOCK_WAIT="${GEOINTEL_LOCK_WAIT:-1800}"

# run-*.sh 已经持有同一把锁时（GEOINTEL_PUBLISH_LOCK_HELD=1），这里不再重复加锁，
# 否则 publish.sh 会在自己父进程的锁上死等。直接调用 publish.sh 时自行加锁。
if [ "${GEOINTEL_PUBLISH_LOCK_HELD:-0}" != "1" ]; then
  exec 9>"$LOCK_FILE" || { echo "publish: cannot open lock $LOCK_FILE" >&2; exit 1; }
  if ! flock -w "$LOCK_WAIT" 9; then
    echo "publish: lock timeout after ${LOCK_WAIT}s ($LOCK_FILE)" >&2
    python3 health.py record publish 1 --note "publish lock timeout" >/dev/null 2>&1
    exit 1
  fi
  export GEOINTEL_PUBLISH_LOCK_HELD=1
fi

# 在当前仓库带防线地 rebase 后推送：2026-12-10 事故教训——pull --rebase 冲突后
# 无人处理，仓库卡死在 rebase 中间态，后续所有推送全部失败。
# - artifacts 是生成物分支，冲突取远端后本地会重建（strategy=ours）；
# - main 是代码分支，绝不 -X ours：冲突直接失败，避免静默覆盖本地改动。
push_branch() {
  local br="$1" strategy="${2:-plain}"
  local i
  for i in 1 2 3; do
    if [ "$strategy" = "ours" ]; then
      git pull --rebase --autostash -q -X ours >/dev/null 2>&1
    else
      git pull --rebase --autostash -q >/dev/null 2>&1
    fi
    if [ $? -ne 0 ]; then
      if [ -d .git/rebase-merge ] || [ -d .git/rebase-apply ]; then
        git rebase --abort >/dev/null 2>&1
      fi
      git merge --abort >/dev/null 2>&1
      echo "publish: rebase failed on $br; leaving branch untouched" >&2
      return 1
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
abort=0

# 1) rebase 掉行时可能丢掉 scores 行（-X ours 取远端），同步前补登，幂等。
# 补登失败说明台账/备忘录有问题：不能静默吞掉，否则会带着缺行的校准页继续发布。
backfill_log="$(mktemp)"
if ! python3 score.py --backfill-missing >"$backfill_log" 2>&1; then
  echo "publish: score.py --backfill-missing failed; abort before touching artifacts" >&2
  sed 's/^/  /' "$backfill_log" >&2
  rm -f "$backfill_log"
  python3 health.py record publish 1 --note "score backfill failed" >/dev/null 2>&1
  exit 1
fi
# 补登本身成功，但台账里被跳过的坏行也要留痕（score.py 打到 stderr）
if [ -s "$backfill_log" ]; then
  echo "publish: score backfill warnings:" >&2
  sed 's/^/  /' "$backfill_log" >&2
fi
rm -f "$backfill_log"

# 2) 生成物先过闸门，再同步到 artifacts 分支
# 先做一次只读校验：不达标时连 clone/复制都不碰，artifacts 保持原状。
python3 publish_guard.py --source-root . --check-only --min-pages "$MIN_PAGES"
if [ $? -ne 0 ]; then
  echo "publish: site validation failed; abort before touching artifacts" >&2
  abort=1
fi

if [ "$abort" -eq 0 ] && [ ! -d "$ART/.git" ]; then
  git clone -q -b artifacts --single-branch "$(git remote get-url origin)" "$ART" 2>/dev/null
fi
if [ "$abort" -eq 0 ] && [ -d "$ART/.git" ]; then
  python3 publish_guard.py --source-root . --art "$ART" --min-pages "$MIN_PAGES"
  guard_rc=$?
  if [ "$guard_rc" -ne 0 ]; then
    echo "publish: site validation failed; artifacts left untouched" >&2
    abort=1
  else
    add_paths=()
    for p in docs out scores.jsonl forecasts.jsonl questions.json.state.json; do
      [ -e "$ART/$p" ] && add_paths+=("$p")
    done
    if [ ${#add_paths[@]} -gt 0 ]; then
      # 生成物分支上 docs/ 可能被 .gitignore 排除；这里只加已通过闸门的显式路径，
      # 用 -f 保证新增的 en/、scoring-rubric.md 等入口不会因忽略规则漏提交。
      ( cd "$ART" && git add -f -- "${add_paths[@]}" 2>/dev/null )
    fi
    if ( cd "$ART" && git diff --cached --quiet ); then
      echo "publish: artifacts nothing to commit"
    else
      ( cd "$ART" && git -c user.name="geointel" -c user.email="geointel@local" commit -q -m "$MSG" )
      ( cd "$ART" && push_branch artifacts ours ) || rc=1
    fi
  fi
elif [ "$abort" -eq 0 ]; then
  echo "publish: artifacts clone failed ($ART)"
  rc=1
fi

# 3) 代码改动仍走 main（生成物已被 .gitignore 排除，不会误入）。
# 站点校验失败时整次发布中止，连 main 也不动，避免把有问题的版本继续扩散。
if [ "$abort" -eq 0 ]; then
  main_paths=()
  for p in *.py *.sh questions.json sources.json *.md *.toml *.yml *.yaml \
           *.service *.timer .gitignore .gitattributes .github frameworks lenses tests; do
    [ -e "$p" ] && main_paths+=("$p")
  done
  if [ ${#main_paths[@]} -gt 0 ]; then
    git add -- "${main_paths[@]}" 2>/dev/null
  fi
  if git diff --cached --quiet; then
    echo "publish: main nothing to commit"
  else
    git -c user.name="geointel" -c user.email="geointel@local" commit -q -m "$MSG" || rc=1
    push_branch main || rc=1
  fi
fi

if [ "$rc" -eq 0 ] && [ "$abort" -eq 0 ]; then
  python3 health.py record publish 0 >/dev/null 2>&1
else
  note="publish aborted: site validation failed"
  [ "$abort" -eq 0 ] && note="git push failed 3x"
  python3 health.py record publish 1 --note "$note" >/dev/null 2>&1
  [ "$rc" -eq 0 ] && rc=1
fi
exit $rc
