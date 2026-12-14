#!/bin/bash
# Daily 10+3 annual indicator refresh, macro page render, and publication.
set -uo pipefail
cd /data/workspace/geointel || exit 1
LOG=/tmp/geointel-macro-daily.log

# 与 publish.sh 共用 flock：render 与发布段必须串行。
LOCK_FILE="${GEOINTEL_LOCK_FILE:-$PWD/.geointel-publish.lock}"
exec 9>"$LOCK_FILE" || exit 1
if ! flock -w "${GEOINTEL_LOCK_WAIT:-1800}" 9; then
  echo "run-macro-daily: publish lock timeout" >&2
  exit 75
fi
export GEOINTEL_PUBLISH_LOCK_HELD=1

python3 macro_collect.py 2>&1 | tee "$LOG"
collect_rc=${PIPESTATUS[0]}

# Even when a source is down, publish the retained snapshot with explicit stale marks.
python3 render.py 2>&1 | tee -a "$LOG"
render_rc=${PIPESTATUS[0]}
if [ "$render_rc" -ne 0 ]; then
  echo "macro daily: render failed (collector rc=$collect_rc)" | tee -a "$LOG"
  exit "$render_rc"
fi
./publish.sh "macro-daily: $(date -u +%F)" 2>&1 | tee -a "$LOG"
publish_rc=${PIPESTATUS[0]}
if [ "$publish_rc" -ne 0 ]; then
  exit "$publish_rc"
fi
exit "$collect_rc"
