#!/bin/bash
# run-market-collect.sh — 抓一轮市场硬数据写 market_series；库不在 git 里，不用发布。
set +e
cd /data/workspace/geointel || exit 1

# 与 publish.sh 共用 flock：结算后的发布不能与其他任务的 git/docs 写操作重叠。
LOCK_FILE="${GEOINTEL_LOCK_FILE:-$PWD/.geointel-publish.lock}"
exec 9>"$LOCK_FILE" || exit 1
if ! flock -w "${GEOINTEL_LOCK_WAIT:-1800}" 9; then
  echo "run-market-collect: publish lock timeout" >&2
  exit 75
fi
export GEOINTEL_PUBLISH_LOCK_HELD=1

python3 market_collect.py "$@" 2>&1 | tee /tmp/geointel-market.log
rc=${PIPESTATUS[0]}
python3 health.py record market $rc --note "$(tail -c 400 /tmp/geointel-market.log 2>/dev/null)" >/dev/null 2>&1
# 市场数据刚更新：结算到期的子预测（forecasts.jsonl 随下一次 publish 发布）
python3 forecast.py --settle 2>&1 | tee -a /tmp/geointel-market.log
python3 health.py record forecast ${PIPESTATUS[0]} >/dev/null 2>&1
# 结算结果（forecasts.jsonl）要随本轮发布上线，不能等到下一个任务：
# 行情任务 00:10 UTC 早于简报 00:20，不发布的话新结算的子预测最长会晚一轮才可见。
if [ -n "$(git -C "$(dirname "$PWD")/geointel-artifacts" status --porcelain 2>/dev/null)" ] \
   || [ -f forecasts.jsonl ]; then
  ./publish.sh "market+settle: $(date -u +%F)" >/dev/null 2>&1
fi
# 健康检查（任务失败 / 市场数据断更）跟着每日市场任务跑；状态变化时才推飞书
python3 health.py check --send
exit $rc
