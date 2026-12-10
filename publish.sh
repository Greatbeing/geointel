#!/bin/bash
# publish.sh — 把 out/ 与 site/ 推到私有仓库；没有变化就静默退出。
set +e
cd /data/workspace/geointel || exit 1

# rebase 掉行时可能丢掉 scores 行（-X ours 取远端），提交前补登回来，幂等
python3 score.py --backfill-missing >/dev/null 2>&1
git add -A 2>/dev/null
if git diff --cached --quiet; then
  echo "publish: nothing to commit"
  python3 health.py record publish 0 --note "nothing to commit" >/dev/null 2>&1
  exit 0
fi
git -c user.name="geointel" -c user.email="geointel@local" commit -q -m "${1:-update}" || exit 0
for i in 1 2 3; do
  # 2026-12-10 事故教训：pull --rebase 冲突后无人处理，仓库卡死在 rebase 中间态，
  # 后续所有 git 操作（含每日 digest 的推送）全部失败。两条防线：
  # 1) -X ours：docs/ 再生成页面的冲突自动取远端版本（本地反正马上重渲染）；
  # 2) pull 失败立即 abort，绝不把 rebase 中间态留给下一轮。
  if ! git pull --rebase --autostash -q -X ours >/dev/null 2>&1; then
    git rebase --abort >/dev/null 2>&1
    git merge --abort >/dev/null 2>&1
  fi
  if [ -d .git/rebase-merge ] || [ -d .git/rebase-apply ]; then
    git rebase --abort >/dev/null 2>&1
  fi
  if git push -q origin main >/dev/null 2>&1; then
    echo "publish: pushed $(git rev-parse --short HEAD)"
    python3 health.py record publish 0 >/dev/null 2>&1
    exit 0
  fi
  sleep 3
done
echo "publish: push failed"
python3 health.py record publish 1 --note "git push failed 3x" >/dev/null 2>&1
exit 1
