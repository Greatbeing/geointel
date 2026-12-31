#!/bin/bash
# Weekly evidence-grounded 10+3 macro report and static Pages archive.
set -uo pipefail
cd /data/workspace/geointel || exit 1
LOG=/tmp/geointel-macro-weekly.log

python3 macro_weekly_report.py 2>&1 | tee "$LOG"
report_rc=${PIPESTATUS[0]}
if [ "$report_rc" -ne 0 ]; then
  echo "macro weekly: report generation failed; no new report published" | tee -a "$LOG"
  exit "$report_rc"
fi

# English edition: written directly in English from English originals (no translation).
python3 en_macro_weekly.py 2>&1 | tee -a "$LOG"
en_rc=${PIPESTATUS[0]}
if [ "$en_rc" -ne 0 ]; then
  echo "macro weekly: English edition generation failed; Chinese report still published" | tee -a "$LOG"
fi

python3 -m render 2>&1 | tee -a "$LOG"
render_rc=${PIPESTATUS[0]}
# 同上：死链（rc=3）只告警不阻断——周报刚生成，压着不发更糟。
python3 health.py record render "$render_rc" --note "$(tail -c 300 "$LOG" 2>/dev/null)" >/dev/null 2>&1
if [ "$render_rc" -ne 0 ] && [ "$render_rc" -ne 3 ]; then
  exit "$render_rc"
fi
./publish.sh "macro-weekly: $(date -u +%F)" 2>&1 | tee -a "$LOG"
publish_rc=${PIPESTATUS[0]}
exit "$publish_rc"
