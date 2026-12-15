#!/bin/bash
# prepush_check.sh — 推 main 之前必须通过的测试闸门（云机与本机共用）。
#
# 为什么门槛落在「推送点」而不是 GitHub 分支保护：
# main 上 100/204 条提交是云机身份 geointel@local 创建的，云机是一等开发机。
# GitHub 的 required status checks / 「必须走 PR」会当场掐断云机的自动推送，
# 而给云机加 bypass 就等于对同一个 admin 身份失效——两条路都不通。
# 所以门槛放在推送前：代码要先跑过测试，才允许进 main。
#
# 实测：云机上 3 秒跑完，不联网、不写仓库。
#
# 用法：
#   ./prepush_check.sh                    # 跑真实测试套件（默认离线模式）
#   GEOINTEL_PREPUSH_CMD=false ./...      # 覆盖命令（自测用）
#   PREPUSH_SKIP=1 ./...                  # 紧急跳过（慎用，会留痕）
set -u
cd "$(dirname "$0")" || exit 1

if [ "${PREPUSH_SKIP:-0}" = "1" ]; then
  echo "prepush: PREPUSH_SKIP=1，跳过测试闸门（此推送未经测试验证）"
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

# 与 CI 同参数：离线模式保证不依赖网关，-W error::ResourceWarning 抓未关闭句柄
CMD="${GEOINTEL_PREPUSH_CMD:-$PY -W error::ResourceWarning -m unittest discover -s tests}"
LOG="${GEOINTEL_PREPUSH_LOG:-/tmp/geointel-prepush.log}"
echo "prepush: $CMD"

# shellcheck disable=SC2086
if GEOINTEL_LLM_OFFLINE=1 $CMD >"$LOG" 2>&1; then
  tail -3 "$LOG"
  exit 0
fi

echo "prepush: 测试未通过，拒绝推送 main（日志：$LOG）" >&2
tail -25 "$LOG" >&2
exit 1
