#!/bin/bash
# Weekly evidence-grounded 10+3 macro report and static Pages archive.
set -uo pipefail
cd /data/workspace/geointel || exit 1
LOG=/tmp/geointel-macro-weekly.log

# 与 publish.sh 共用 flock：render 与发布段必须串行。
LOCK_FILE="${GEOINTEL_LOCK_FILE:-$PWD/.geointel-publish.lock}"
exec 9>"$LOCK_FILE" || exit 1
if ! flock -w "${GEOINTEL_LOCK_WAIT:-1800}" 9; then
  echo "run-macro-weekly: publish lock timeout" >&2
  exit 75
fi
export GEOINTEL_PUBLISH_LOCK_HELD=1

python3 macro_weekly_report.py 2>&1 | tee "$LOG"
report_rc=${PIPESTATUS[0]}
if [ "$report_rc" -ne 0 ]; then
  echo "macro weekly: report generation failed; no new report published" | tee -a "$LOG"
  exit "$report_rc"
fi

python3 render.py 2>&1 | tee -a "$LOG"
render_rc=${PIPESTATUS[0]}
if [ "$render_rc" -ne 0 ]; then
  exit "$render_rc"
fi
./publish.sh "macro-weekly: $(date -u +%F)" 2>&1 | tee -a "$LOG"
publish_rc=${PIPESTATUS[0]}
exit "$publish_rc"
