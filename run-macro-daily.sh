#!/bin/bash
# Daily 10+3 annual indicator refresh, macro page render, and publication.
set -uo pipefail
cd /data/workspace/geointel || exit 1
LOG=/tmp/geointel-macro-daily.log

python3 macro_collect.py 2>&1 | tee "$LOG"
collect_rc=${PIPESTATUS[0]}

# Even when a source is down, publish the retained snapshot with explicit stale marks.
python3 render.py 2>&1 | tee -a "$LOG"
render_rc=${PIPESTATUS[0]}
# render 的 3 表示「站内有死链」：那是要修的质量问题，不是拒绝发布内容的理由
# （尤其指标刚刷新，压着不发更糟）。记进 health 让它可见，然后继续发布。
python3 health.py record render "$render_rc" --note "$(tail -c 300 "$LOG" 2>/dev/null)" >/dev/null 2>&1
if [ "$render_rc" -ne 0 ] && [ "$render_rc" -ne 3 ]; then
  echo "macro daily: render failed (rc=$render_rc, collector rc=$collect_rc)" | tee -a "$LOG"
  exit "$render_rc"
fi
./publish.sh "macro-daily: $(date -u +%F)" 2>&1 | tee -a "$LOG"
publish_rc=${PIPESTATUS[0]}
if [ "$publish_rc" -ne 0 ]; then
  exit "$publish_rc"
fi
exit "$collect_rc"
