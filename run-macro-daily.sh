#!/bin/bash
# Daily ASEAN+3 annual indicator refresh, macro page render, and publication.
set -uo pipefail
cd /data/workspace/geointel || exit 1
LOG=/tmp/geointel-macro-daily.log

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
