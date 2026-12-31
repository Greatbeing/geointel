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

# 互斥锁：7 个 run-*.sh 都会调本脚本，多个 timer 可能同时触发。
#
# 实测证据：2026-12-15 云机上 geointel-market 与 geointel-macro-daily 都在
# 00:23:39 启动（Persistent=true 的补跑让它们撞在一起），重叠 68 秒，两者都会
# 走 rm -rf "$ART/docs" → cp -a → git add -A。后果是 A 的产物被 B 的 rm 清掉、
# 提交出残缺站点，或在 $ART 的 rebase 中间态里互相污染。
#
# flock -n：拿不到锁就**跳过本次发布**（不排队）。生成物下轮会重新同步，
# 而排队会让 timer 堆叠；health 记 rc=0 表示「没坏，只是这轮让别人发」。
LOCK="${GEOINTEL_PUBLISH_LOCK:-$PWD/.publish.lock}"
if command -v flock >/dev/null 2>&1; then
  exec 9>"$LOCK" || { echo "publish: 无法创建锁 $LOCK"; exit 1; }
  if ! flock -n 9; then
    echo "publish: 另一个 publish 正在运行，跳过本轮（锁：$LOCK）"
    exit 0
  fi
else
  echo "publish: 未找到 flock，跳过互斥保护（并发发布有风险）" >&2
fi

# 生成物分支：带防线地 rebase 后推送。2026-12-10 事故教训——pull --rebase 冲突后
# 无人处理，仓库卡死在 rebase 中间态，后续所有推送全部失败。两条防线：
# 1) -X ours：生成物冲突自动取远端（本地反正马上重渲染覆盖）；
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

# 代码分支：**不能**用 -X ours。
#
# 为什么单独一个函数：代码分支和生成物分支的冲突语义完全不同。生成物冲突取远端
# 是安全的（下一轮重渲染就覆盖了）；代码冲突取任一侧都会**静默丢改动**——
# 取 ours 丢远端别人的提交，取 theirs 丢本地刚写的代码，两种都不会报错。
# 所以代码分支遇到冲突必须停下来让人看，宁可这次发布失败（health 会告警）。
push_branch_strict() {
  local br="$1"
  for i in 1 2 3; do
    if [ -d .git/rebase-merge ] || [ -d .git/rebase-apply ]; then
      git rebase --abort >/dev/null 2>&1
    fi
    if ! git pull --rebase --autostash -q >/dev/null 2>&1; then
      echo "publish: 代码分支 rebase 冲突，已中止并保留现场——需人工处理（不自动取一侧）"
      git rebase --abort >/dev/null 2>&1
      git merge --abort >/dev/null 2>&1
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

# 数目录下的 html 文件数。用 bash globstar 而不是 find：
# Windows 的 Git Bash 里 `find` 可能解析到 C:\Windows\System32\find.exe，
# 那条命令完全不认 `-name`，会静默返回 0——校验于是永远「不通过」。
count_html() {
  local d="$1" pattern="${2:-**/*.html}"
  (
    cd "$d" 2>/dev/null || { echo 0; exit 0; }
    shopt -s globstar nullglob dotglob
    local arr=($pattern)
    echo "${#arr[@]}"
  )
}

# 发布前校验：docs/ 必须看起来是**完整的一次渲染**。
#
# 为什么需要：原来直接 rm -rf "$ART/docs" 再 cp -a docs。而本脚本是 set +e，
# render 中途失败也会继续往下跑——于是线上站点被换成一份残缺产物，
# 页面数从几百掉到几十，且全程没有任何报错。
# 下限取当前实际规模（约 400 页 / 305 词条页）的三分之二：太低等于没校验，
# 太高会把有意精简也拦下。可用 MIN_PAGES / MIN_KB 覆盖。
validate_docs() {
  local d="$1" n kb
  [ -d "$d" ] || { echo "publish: 拒绝发布——docs/ 不存在（先跑 python3 -m render）"; return 1; }
  [ -f "$d/index.html" ] || { echo "publish: 拒绝发布——docs/index.html 缺失（渲染未完成？）"; return 1; }
  [ -f "$d/search.json" ] || { echo "publish: 拒绝发布——docs/search.json 缺失"; return 1; }
  n=$(count_html "$d")
  kb=$(count_html "$d" "kb/**/*.html")
  if [ "$n" -lt "${MIN_PAGES:-260}" ]; then
    echo "publish: 拒绝发布——docs 只有 $n 个 html 页（下限 ${MIN_PAGES:-260}），像是渲染残缺"
    return 1
  fi
  if [ "$kb" -lt "${MIN_KB:-180}" ]; then
    echo "publish: 拒绝发布——docs/kb 只有 $kb 个词条页（下限 ${MIN_KB:-180}），像是数据缺失"
    return 1
  fi
  echo "publish: docs 校验通过（$n 页 / $kb 词条页）"
  return 0
}

# --check：只做校验不发布。定时任务发布前可先自检，也让校验逻辑可测。
if [ "${1:-}" = "--check" ]; then
  validate_docs "${GEOINTEL_DOCS:-docs}"
  exit $?
fi

rc=0

# 0) 日志自轮转：云机上没有 logrotate，而 service 用 StandardOutput=append:
#    会无限增长（collect 每 2 小时一次，实测 35 天已到 588KB）。这里每次发布
#    顺手把超过 2MB 的日志截到最近 2MB。
#    必须用 `cat > 同一文件` 而不是 mv：mv 会换 inode，正在写日志的进程
#    仍指向旧 inode，后续输出会静默丢失。
for f in logs/*.out logs/*.err; do
  [ -f "$f" ] || continue
  size=$(wc -c < "$f" 2>/dev/null || echo 0)
  if [ "${size:-0}" -gt 2097152 ]; then
    if tail -c 2097152 "$f" > "$f.trim" 2>/dev/null && cat "$f.trim" > "$f"; then
      echo "publish: 日志已截断 $f（$size → 2MB）"
    fi
    rm -f "$f.trim"
  fi
done

# 1) rebase 掉行时可能丢掉 scores 行（-X ours 取远端），同步前补登，幂等
python3 score.py --backfill-missing >/dev/null 2>&1

# 2) 生成物同步到 artifacts 分支
# $ART 护栏：下面有 rm -rf "$ART/docs"，环境变量误设（例如指到代码仓库本身）
# 会连正在渲染的 docs/ 与不可再生的 out/decisions 一起删掉。
if [ -d "$ART" ]; then
  ART_REAL=$(cd "$ART" && pwd -P) || ART_REAL=""
  REPO_REAL=$(pwd -P)
  if [ "$ART_REAL" = "$REPO_REAL" ]; then
    echo "publish: 拒绝——ART 指向代码仓库自身（$ART_REAL）" >&2
    exit 1
  fi
  case "$ART_REAL" in
    "$REPO_REAL"/*) echo "publish: 拒绝——ART 在代码仓库内部（$ART_REAL）" >&2; exit 1;;
  esac
fi

if [ ! -d "$ART/.git" ]; then
  git clone -q -b artifacts --single-branch "$(git remote get-url origin)" "$ART" 2>/dev/null
fi
if [ -d "$ART/.git" ]; then
  if validate_docs docs; then
    rm -rf "$ART/docs" "$ART/out"
    cp -a docs "$ART/docs"
    # 白名单复制 out/，不再整块 cp -a。
    #
    # 原因（实测）：整块复制把 out/translations.json.bak-20261215T015019Z
    # 一起推进了 artifacts 分支——备份文件、调试转储、将来任何临时产物都会
    # 顺着这条无过滤通道公开出去（Pages 只发 docs/，但 artifacts 分支人人可 clone）。
    # 白名单之外的东西**不复制但大声报出来**，避免「新加的目录被静默漏发」。
    if [ -d out ]; then
      mkdir -p "$ART/out"
      for d in digest decisions alerts macro macro-weekly quarterly review-rehearsal reviews; do
        [ -d "out/$d" ] && cp -a "out/$d" "$ART/out/$d"
      done
      for f in translations.json; do
        [ -f "out/$f" ] && cp -a "out/$f" "$ART/out/$f"
      done
      for entry in out/*; do
        base=$(basename "$entry")
        case "$base" in
          digest|decisions|alerts|macro|macro-weekly|quarterly|review-rehearsal|reviews|translations.json) ;;
          *) echo "publish: 跳过 out/$base（不在发布白名单；如需发布请加进 publish.sh）" >&2 ;;
        esac
      done
    fi
    for f in scores.jsonl forecasts.jsonl questions.json.state.json; do
      [ -f "$f" ] && cp -a "$f" "$ART/$f"
    done
    # 已废弃的页面：rm -rf "$ART/docs" 后 cp -a 只覆盖不删除，旧文件会一直留在
    # artifacts 分支上（CI 检出它做门禁，导航唯一性就会因为旧页面里的过期导航而失败）。
    # 这里显式删掉已下线的入口页。
    for stale in "$ART/docs/quarterly.html"; do
      [ -e "$stale" ] && rm -f "$stale" && echo "publish: 删除已下线页面 $stale"
    done
    # jsonio 先写 .tmp 再 rename；万一有残留，不能当正式文件发上去
    ( cd "$ART" && shopt -s globstar nullglob
      rm -f docs/**/*.tmp out/**/*.tmp 2>/dev/null )
    ( cd "$ART" && git add -A 2>/dev/null )
    if ( cd "$ART" && git diff --cached --quiet ); then
      echo "publish: artifacts nothing to commit"
    else
      ( cd "$ART" && git -c user.name="geointel" -c user.email="geointel@local" commit -q -m "$MSG" )
      ( cd "$ART" && push_branch artifacts ) || rc=1
    fi
  else
    echo "publish: artifacts 同步已跳过（校验未通过），线上保持原样"
    rc=1
  fi
else
  echo "publish: artifacts clone failed ($ART)"
  rc=1
fi

# 3) 代码改动走 main（生成物已被 .gitignore 排除，不会误入）
git add -A 2>/dev/null
if ! git diff --cached --quiet; then
  git -c user.name="geointel" -c user.email="geointel@local" commit -q -m "$MSG" || rc=1
fi

# 推 main 之前先过测试闸门：main 上不能留跑不过 CI 的提交。
#
# 闸门为什么放这里、而不放 GitHub 分支保护：main 上 100/204 条提交是云机
# 身份 geointel@local 创建的，云机是一等开发机。required status checks /
# 「必须走 PR」会当场掐断它的自动推送，而给云机加 bypass 又等于对同一个
# admin 身份失效。所以门槛只能落在推送点上。
#
# 判断「有没有未推送的提交」而不是「这一轮有没有新提交」：被闸门拒绝过的
# 提交会留在本地，下一轮 git diff --cached 是空的，只按新提交判断就永远推不出去。
git fetch -q origin main 2>/dev/null
if git rev-parse --verify -q origin/main >/dev/null; then
  ahead=$(git rev-list --count origin/main..HEAD 2>/dev/null || echo 0)
else
  ahead=1   # 还没有 origin/main（首次发布）：直接推
fi
if [ "${ahead:-0}" -gt 0 ]; then
  if ./prepush_check.sh; then
    push_branch_strict main || rc=1
  else
    echo "publish: 测试未通过，main 未推送（本地领先 ${ahead} 条；生成物已按前面步骤同步）"
    rc=1
  fi
else
  echo "publish: main nothing to push"
fi

if [ "$rc" -eq 0 ]; then
  python3 health.py record publish 0 >/dev/null 2>&1
else
  python3 health.py record publish 1 --note "publish failed (see stderr)" >/dev/null 2>&1
fi
exit $rc
