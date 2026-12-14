#!/bin/bash
# run-decide.sh — 生成决策备忘录并发布
# 用法：
#   run-decide.sh "问题" [--days 30] [--horizon 90] [--slug x]
#   run-decide.sh --questions questions.json
set +e
cd /data/workspace/geointel || exit 1

# 与 publish.sh 共用 flock：decide 内部会 render，发布段必须串行。
LOCK_FILE="${GEOINTEL_LOCK_FILE:-$PWD/.geointel-publish.lock}"
exec 9>"$LOCK_FILE" || exit 1
if ! flock -w "${GEOINTEL_LOCK_WAIT:-1800}" 9; then
  echo "run-decide: publish lock timeout" >&2
  exit 75
fi
export GEOINTEL_PUBLISH_LOCK_HELD=1

if [ "$1" = "--questions" ]; then
  QFILE="$2"
  shift 2
  python3 decide.py --questions "$QFILE" "$@" 2>&1 | tee /tmp/geointel-decide.log
  rc=${PIPESTATUS[0]}
  python3 health.py record decide $rc --note "$(tail -c 400 /tmp/geointel-decide.log 2>/dev/null)" >/dev/null 2>&1

  count=$(python3 -c "import json,sys;d=json.load(open(sys.argv[1]));print(len(d.get('questions',[])) if isinstance(d,dict) else len(d))" "$QFILE" 2>/dev/null)
  # 知识库：从当天条目与备忘录增量维护词条（失败不影响发布），再重建站点
  python3 kb.py update --max-new 10 > /tmp/geointel-kb.log 2>&1
  kbrc=$?
  tail -3 /tmp/geointel-kb.log
  python3 health.py record kb $kbrc --note "$(tail -c 300 /tmp/geointel-kb.log 2>/dev/null)" >/dev/null 2>&1
  # 失败关闭：render 失败时 docs 可能不完整，不能发布；已写出的备忘录留在 out/，
  # 下一轮修复后重建即可。render 成功才发布，publish 失败也返回非零。
  python3 render.py > /tmp/geointel-render.log 2>&1
  render_rc=$?
  python3 health.py record render $render_rc --note "$(tail -c 300 /tmp/geointel-render.log 2>/dev/null)" >/dev/null 2>&1
  if [ "$render_rc" -ne 0 ]; then
    echo "decide: render failed (rc=$render_rc); skip publish" >&2
    [ "$rc" -eq 0 ] && rc=$render_rc
  else
    # 部分问题失败也要发布已写出的备忘录；rc 仍返回给 systemd 标记失败。
    ./publish.sh "decisions: ${count:-?} questions"
    publish_rc=$?
    [ "$rc" -eq 0 ] && rc=$publish_rc
  fi
  exit $rc
fi

python3 decide.py "$@"
rc=$?
./publish.sh "decision: $1"
publish_rc=$?
[ "$rc" -eq 0 ] && rc=$publish_rc
exit $rc
