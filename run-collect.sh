#!/bin/bash
# run-collect.sh — 抓取一轮，然后评估决策触发条件；有变化才发布。
# 配置了 GEOINTEL_ALERT_WEBHOOK 时，watch.py 会把「新触发」的告警实时推飞书
# （活跃告警去重，见 data/alert-state.json）；没配就保持纯站点报告。
set +e
cd /data/workspace/geointel || exit 1
python3 collect.py "$@" 2>&1 | tee /tmp/geointel-collect.log
rc=${PIPESTATUS[0]}
python3 health.py record collect $rc --note "$(tail -c 400 /tmp/geointel-collect.log 2>/dev/null)" >/dev/null 2>&1

# 每日一次状态备份：data/ 与 out/decisions 既不进 git 也不进 artifacts，
# 磁盘坏了就真丢（intel.db 62MB 可部分重建，决策备忘录是 LLM 产物、不可再生）。
# backup.py 自带幂等：当天已有备份就直接跳过，所以每 2 小时跑一次也只做一次。
python3 backup.py > /tmp/geointel-backup.log 2>&1
brc=$?
[ "$brc" -ne 0 ] && tail -3 /tmp/geointel-backup.log
python3 health.py record backup "$brc" --note "$(tail -c 300 /tmp/geointel-backup.log 2>/dev/null)" >/dev/null 2>&1

# 触发条件是纯 SQLite 统计，没有 LLM 成本，跟着每次抓取一起跑
WATCH_SEND=()
[ -n "$GEOINTEL_ALERT_WEBHOOK" ] && WATCH_SEND=(--send)
python3 watch.py --hours 24 --questions questions.json --llm-verify "${WATCH_SEND[@]}" 2>&1 \
  | tee -a /tmp/geointel-collect.log
wrc=${PIPESTATUS[0]}
# 原来这里用 `if [ $? -eq 0 ]` 直接判断 watch 的退出码，但失败完全不留痕：
# health 里看不到 watch，出问题时只能翻 /tmp 日志。补上记录。
python3 health.py record watch $wrc --note "$(tail -c 300 /tmp/geointel-collect.log 2>/dev/null)" >/dev/null 2>&1
if [ $wrc -eq 0 ]; then
  ./publish.sh "collect+watch: $(date -u +%F)"
fi
exit $rc
