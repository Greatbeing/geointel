#!/bin/bash
# Weekly evidence-grounded ASEAN+3 macro report and static Pages archive.
set -uo pipefail
cd /data/workspace/geointel || exit 1
LOG=/tmp/geointel-macro-weekly.log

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
