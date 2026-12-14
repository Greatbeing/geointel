#!/bin/bash
# run-digest.sh — 生成当日简报并发布
set +e
cd /data/workspace/geointel || exit 1

# 与 publish.sh 共用 flock：digest 内部会 render，发布段必须串行。
LOCK_FILE="${GEOINTEL_LOCK_FILE:-$PWD/.geointel-publish.lock}"
exec 9>"$LOCK_FILE" || exit 1
if ! flock -w "${GEOINTEL_LOCK_WAIT:-1800}" 9; then
  echo "run-digest: publish lock timeout" >&2
  exit 75
fi
export GEOINTEL_PUBLISH_LOCK_HELD=1

python3 digest.py "$@" 2>&1 | tee /tmp/geointel-digest.log
rc=${PIPESTATUS[0]}
python3 health.py record digest $rc --note "$(tail -c 400 /tmp/geointel-digest.log 2>/dev/null)" >/dev/null 2>&1
# 到期复盘草稿（只建议，不计分；已有草稿跳过，所以每天跑也只推一次）
python3 review_draft.py --ahead 3 --send 2>&1 | tail -5
[ $rc -eq 0 ] && ./publish.sh "digest: $(date -u +%F)"
exit $rc
