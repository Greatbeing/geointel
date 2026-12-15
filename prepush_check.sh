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
#   1. ruff      —— 有就跑（云机未安装 → 明示跳过，不能因此卡死自动推送）
#   2. mypy      —— 同上
#   3. 单元测试  —— 必过（云机实测 3 秒，不联网、不写仓库）
# CI 还有一项站点一致性门禁（bench.py），留在 CI：它依赖 artifacts 分支上的
# docs/，而死链在 render 侧已经会让退出码变 3、publish.sh 会拒绝发布。
#
# 用法：
#   ./prepush_check.sh                    # 跑检查（默认离线模式）
#   GEOINTEL_PREPUSH_CMD=false ./...      # 只跑指定命令（自测用，跳过分级逻辑）
#   PREPUSH_SKIP=1 ./...                  # 紧急跳过（会留痕）
set -u
cd "$(dirname "$0")" || exit 1

if [ "${PREPUSH_SKIP:-0}" = "1" ]; then
  echo "prepush: PREPUSH_SKIP=1，跳过检查（此推送未经测试验证）"
  exit 0
fi

LOG="${GEOINTEL_PREPUSH_LOG:-/tmp/geointel-prepush.log}"
export GEOINTEL_LLM_OFFLINE=1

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

step() {  # $1=名称 $2=可用性探测 $3=实际命令
  local name="$1" probe="$2" cmd="$3"
  if ! eval "$probe" >/dev/null 2>&1; then
    echo "prepush: 跳过 $name（本机未安装）"
    return 0
  fi
  echo "prepush: $name"
  if ! eval "$cmd" >>"$LOG" 2>&1; then
    echo "prepush: $name 未通过" >&2
    fail=1
  fi
}

step "ruff"  "$PY -m ruff --version"  "$PY -m ruff check ."
step "mypy"  "$PY -m mypy --version"  "$PY -m mypy ."
step "tests" "$PY -c 'import unittest'" \
     "$PY -W error::ResourceWarning -m unittest discover -s tests"

[ "$fail" -eq 0 ] || refuse
tail -3 "$LOG"
exit 0
