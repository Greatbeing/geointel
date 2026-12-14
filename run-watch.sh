#!/bin/bash
# run-watch.sh — 评估触发条件并发布
set +e
cd /data/workspace/geointel || exit 1

# 与 publish.sh 共用 flock：watch 内部会 render，发布段必须串行。
LOCK_FILE="${GEOINTEL_LOCK_FILE:-$PWD/.geointel-publish.lock}"
exec 9>"$LOCK_FILE" || exit 1
if ! flock -w "${GEOINTEL_LOCK_WAIT:-1800}" 9; then
  echo "run-watch: publish lock timeout" >&2
  exit 75
fi
export GEOINTEL_PUBLISH_LOCK_HELD=1

# LLM 语义复核默认关闭（README 口径）：需要时显式传入复核开关或设
# GEOINTEL_WATCH_LLM_VERIFY=1，不要在脚本里硬编码开启。
python3 watch.py --questions questions.json "$@" 2>&1 | tee /tmp/geointel-watch.log
rc=${PIPESTATUS[0]}
python3 health.py record watch $rc --note "$(tail -c 400 /tmp/geointel-watch.log 2>/dev/null)" >/dev/null 2>&1
[ $rc -eq 0 ] && ./publish.sh "watch: $(date -u +%F)"
exit $rc
