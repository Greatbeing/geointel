#!/bin/bash
# run-collect.sh — 抓取一轮，然后评估决策触发条件；有变化才发布。
# 配置了 GEOINTEL_ALERT_WEBHOOK 时，watch.py 会把「新触发」的告警实时推飞书
# （活跃告警去重，见 data/alert-state.json）；没配就保持纯站点报告。
set +e
cd /data/workspace/geointel || exit 1

# 与 publish.sh 共用 flock：collect/watch 内部会 render，重叠时不能并发写 docs。
LOCK_FILE="${GEOINTEL_LOCK_FILE:-$PWD/.geointel-publish.lock}"
exec 9>"$LOCK_FILE" || exit 1
if ! flock -w "${GEOINTEL_LOCK_WAIT:-1800}" 9; then
  echo "run-collect: publish lock timeout" >&2
  exit 75
fi
export GEOINTEL_PUBLISH_LOCK_HELD=1

python3 collect.py "$@" 2>&1 | tee /tmp/geointel-collect.log
rc=${PIPESTATUS[0]}
python3 health.py record collect $rc --note "$(tail -c 400 /tmp/geointel-collect.log 2>/dev/null)" >/dev/null 2>&1

# 触发条件是纯 SQLite 统计，没有 LLM 成本，跟着每次抓取一起跑
WATCH_SEND=()
[ -n "$GEOINTEL_ALERT_WEBHOOK" ] && WATCH_SEND=(--send)
python3 watch.py --hours 24 --questions questions.json --llm-verify "${WATCH_SEND[@]}"
if [ $? -eq 0 ]; then
  ./publish.sh "collect+watch: $(date -u +%F)"
fi
exit $rc
