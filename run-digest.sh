#!/bin/bash
# run-digest.sh — 生成当日简报并发布
set +e
cd /data/workspace/geointel || exit 1
# 信号记分卡：到期 watch_rule 按市场序列自动判定（纯代码，零 LLM；失败不阻断）
# 必须放在 digest 之前：digest 末尾会 render.build()，这样当轮发布的
# calibration.html 就带最新记分卡；当日新信号 merge 后再判也不迟（rule 未到期）。
python3 signals.py --score > /tmp/geointel-signals-score.log 2>&1
scrc=$?
tail -3 /tmp/geointel-signals-score.log
python3 health.py record signals-score "$scrc" --note "$(tail -c 300 /tmp/geointel-signals-score.log 2>/dev/null)" >/dev/null 2>&1
# 台账休眠：last_seen 超过 21 天仍 open → dormant（纯代码，零 LLM；失败不阻断）
python3 signals.py --close-stale > /tmp/geointel-signals-stale.log 2>&1
stale_rc=$?
tail -3 /tmp/geointel-signals-stale.log
python3 health.py record signals-stale "$stale_rc" --note "$(tail -c 300 /tmp/geointel-signals-stale.log 2>/dev/null)" >/dev/null 2>&1
python3 digest.py "$@" 2>&1 | tee /tmp/geointel-digest.log
rc=${PIPESTATUS[0]}
python3 health.py record digest $rc --note "$(tail -c 400 /tmp/geointel-digest.log 2>/dev/null)" >/dev/null 2>&1
# 到期复盘草稿（只建议，不计分；已有草稿跳过，所以每天跑也只推一次）
python3 review_draft.py --ahead 3 --send > /tmp/geointel-review.log 2>&1
rdrc=$?
tail -5 /tmp/geointel-review.log
python3 health.py record review "$rdrc" --note "$(tail -c 300 /tmp/geointel-review.log 2>/dev/null)" >/dev/null 2>&1
[ $rc -eq 0 ] && ./publish.sh "digest: $(date -u +%F)"
exit $rc
