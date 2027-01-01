#!/bin/bash
# prepush_check.sh — 推 main 之前必须通过的检查（云机与本机共用）。
#
# 为什么门槛落在「推送点」而不是 GitHub 分支保护：
# main 上 100/204 条提交是云机身份 geointel@local 创建的，云机是一等开发机。
# GitHub 的 required status checks / 「必须走 PR」会当场掐断云机的自动推送，
# 而给云机加 bypass 就等于对同一个 admin 身份失效——两条路都不通。
# 所以门槛放在推送前：代码要先过检查，才允许进 main。
#
# 检查项与 CI 对齐，但**按可用性分级**：
#   1. ruff      —— 对齐 CI 版本 ruff==0.15.11（见 .github/workflows/test.yml）；
#                   未安装 → stderr 明示警告后跳过（云机没装，不能卡死自动推送）；
#                   版本不符 → stderr 警告 + 日志留痕后照跑（本机 1.20.1 vs CI 2.4.1
#                   不能把用户自己的推送拦住），结果仅供参照 CI
#   2. mypy      —— 同上，对齐 mypy==2.4.1
#   3. 单元测试  —— 必过（云机实测 3 秒，不联网、不写仓库）
# CI 还有一项站点一致性门禁（bench.py），留在 CI：它依赖 artifacts 分支上的
# docs/，而死链在 render 侧已经会让退出码变 3、publish.sh 会拒绝发布。
#
# 用法：
#   ./prepush_check.sh                    # 跑检查（默认离线模式）
#   GEOINTEL_PREPUSH_CMD=false ./...      # 只跑指定命令（自测用，跳过分级逻辑）
#   PREPUSH_SKIP=1 ./...                  # 紧急跳过（会追加一行留痕到 $SKIP_LOG）
set -u
cd "$(dirname "$0")" || exit 1

LOG="${GEOINTEL_PREPUSH_LOG:-/tmp/geointel-prepush.log}"
SKIP_LOG="${GEOINTEL_PREPUSH_SKIP_LOG:-/tmp/geointel-prepush-skip.log}"
export GEOINTEL_LLM_OFFLINE=1

if [ "${PREPUSH_SKIP:-0}" = "1" ]; then
  _ts=$(date -u +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || echo unknown)
  _head=$(git rev-parse --short HEAD 2>/dev/null || echo unknown)
  _branch=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo unknown)
  _who="${USER:-${USERNAME:-unknown}}"
  if printf '%s PREPUSH_SKIP=1 user=%s branch=%s head=%s\n' \
       "$_ts" "$_who" "$_branch" "$_head" >>"$SKIP_LOG" 2>/dev/null; then
    echo "prepush: PREPUSH_SKIP=1，跳过检查（此推送未经测试验证；已留痕：$SKIP_LOG）"
  else
    echo "prepush: PREPUSH_SKIP=1，跳过检查（此推送未经测试验证；警告：留痕文件 $SKIP_LOG 写入失败）" >&2
  fi
  exit 0
fi

refuse() {
  echo "prepush: 检查未通过，拒绝推送 main（日志：$LOG）" >&2
  tail -25 "$LOG" >&2
  exit 1
}

# 覆盖模式：单测靠它验证「失败必须拦住」，不跑真实套件（否则递归）
if [ -n "${GEOINTEL_PREPUSH_CMD:-}" ]; then
  echo "prepush: $GEOINTEL_PREPUSH_CMD（覆盖模式）"
  eval "$GEOINTEL_PREPUSH_CMD" >"$LOG" 2>&1 || refuse
  tail -3 "$LOG"
  exit 0
fi

# 解释器解析：Windows 上 `python3` 常指向 Microsoft Store 的桩（跑起来直接失败），
# 所以要**探测可用性**再选，而不是盲信命令名存在。
PY="${GEOINTEL_PYTHON:-}"
if [ -z "$PY" ]; then
  for cand in python3 python; do
    if command -v "$cand" >/dev/null 2>&1 && "$cand" -c "import sys" >/dev/null 2>&1; then
      PY="$cand"
      break
    fi
  done
fi
if [ -z "$PY" ]; then
  echo "prepush: 找不到可用的 python（可用 GEOINTEL_PYTHON 指定）" >&2
  exit 1
fi

: >"$LOG"
fail=0

step() {  # $1=名称 $2=可用性探测 $3=实际命令 [$4=CI 锁定版本（如 ruff==0.15.11）]
  local name="$1" probe="$2" cmd="$3" pin="${4:-}" out got
  if ! out=$(eval "$probe" 2>&1); then
    if [ -n "$pin" ]; then
      echo "prepush: 警告 $name 未安装（CI 锁定 $pin）—— 本机跳过该项，不代表 CI 会通过" >&2
      echo "prepush: WARN 跳过 $name（未安装，CI 锁定 $pin）" >>"$LOG"
    else
      echo "prepush: 跳过 $name（本机未安装）"
    fi
    return 0
  fi
  if [ -n "$pin" ]; then
    got=$(printf '%s\n' "$out" | grep -oE '[0-9]+\.[0-9]+(\.[0-9]+)?' | head -1)
    if [ "$name==$got" != "$pin" ]; then
      echo "prepush: 警告 $name 版本 ${got:-未知} ≠ CI 锁定 $pin（结果可能不代表 CI；" \
           "对齐请装：$PY -m pip install --user $pin）" >&2
      echo "prepush: WARN $name version=${got:-unknown} want=$pin（版本不符，仍执行）" >>"$LOG"
    fi
  fi
  echo "prepush: $name${pin:+ (${got:-$pin})}"
  if ! eval "$cmd" >>"$LOG" 2>&1; then
    echo "prepush: $name 未通过" >&2
    fail=1
  fi
}

# 版本与 .github/workflows/test.yml 保持一致（test_prepush_gate.py 会校验两边不漂移）。
step "ruff"  "$PY -m ruff --version"  "$PY -m ruff check ." "ruff==0.15.11"
step "mypy"  "$PY -m mypy --version"  "$PY -m mypy ."        "mypy==2.4.1"
step "tests" "$PY -c 'import unittest'" \
     "$PY -W error::ResourceWarning -m unittest discover -s tests"

[ "$fail" -eq 0 ] || refuse
tail -3 "$LOG"
exit 0
