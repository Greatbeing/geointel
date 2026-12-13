#!/bin/bash
# install-geointel.sh — 在云端机部署 geointel（全球宏观判断账本）
#
# 用法（在云机上）：
#   bash install-geointel.sh            # 首次安装：clone 仓库、装全部定时器、跑首轮采集
#   bash install-geointel.sh --refresh  # 只重装定时器单元（代码更新后用）
#
# 设计：
# - 代码一律来自 GitHub 仓库（main 分支），不再从 /tmp 拷贝零散文件——
#   旧版拷贝方式装出的机器缺模块、缺定时器，跑不起来。
# - 定时器单元文件全部在仓库里（geointel-*.service / *.timer），按文件自动发现安装，
#   新增定时器只需把单元文件提交进仓库。
# - 生成物（docs/、out/、*.jsonl）由 publish.sh 同步到 artifacts 分支，不进 main。
set +e
ROOT="${GEOINTEL_ROOT:-/data/workspace/geointel}"
REPO="${GEOINTEL_REPO:-https://github.com/Greatbeing/geointel.git}"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
REFRESH=0
[ "$1" = "--refresh" ] && REFRESH=1

echo "=== 1. 代码 ==="
if [ ! -d "$ROOT/.git" ]; then
  mkdir -p "$(dirname "$ROOT")"
  git clone -q -b main "$REPO" "$ROOT" || { echo "clone failed"; exit 1; }
else
  git -C "$ROOT" pull --ff-only -q origin main
fi
cd "$ROOT" || exit 1
mkdir -p "$ROOT"/{data,out/digest,out/decisions,out/alerts,logs}
chmod +x "$ROOT"/*.sh
echo "HEAD: $(git rev-parse --short HEAD)"

echo ""
echo "=== 2. 语法与自检 ==="
python3 -m compileall -q "$ROOT" >/dev/null 2>&1 && echo "python OK" || { echo "PYTHON SYNTAX FAIL"; exit 1; }
for f in "$ROOT"/*.sh; do bash -n "$f" || { echo "SYNTAX FAIL $f"; exit 1; }; done
echo "bash OK"
if [ "$REFRESH" -eq 0 ]; then
  python3 -m unittest discover -s tests 2>&1 | tail -2
fi
python3 -c "import sqlite3; c=sqlite3.connect(':memory:'); c.execute('CREATE VIRTUAL TABLE t USING fts5(a)'); print('sqlite FTS5 OK')" \
  || echo "WARN: SQLite 没有 FTS5，检索会失败"

echo ""
echo "=== 3. 定时器 ==="
mkdir -p "$UNIT_DIR"
units=""
for f in "$ROOT"/geointel-*.service "$ROOT"/geointel-*.timer; do
  [ -f "$f" ] || continue
  cp "$f" "$UNIT_DIR/"
  case "$f" in *.timer) units="$units $(basename "$f" .timer)";; esac
done
systemctl --user daemon-reload
# shellcheck disable=SC2086
systemctl --user enable --now $units 2>&1 | tail -3
systemctl --user list-timers 'geointel-*' --all --no-pager 2>/dev/null | head -12

if [ "$REFRESH" -eq 1 ]; then
  echo "=== DONE (units refreshed) ==="
  exit 0
fi

echo ""
echo "=== 4. 首轮采集 ==="
timeout 900 "$ROOT/run-collect.sh" 2>&1 | tail -15
timeout 600 "$ROOT/run-market-collect.sh" 2>&1 | tail -8
echo "--- 库存 ---"
python3 - <<'PY'
import os, sys
sys.path.insert(0, os.environ.get("GEOINTEL_ROOT", "/data/workspace/geointel"))
import store
print(store.stats())
PY
echo ""
echo "提示：首次运行后配置发布用的 GitHub 凭据；LLM 需要本机网关 127.0.0.1:3425（见 llm.py）。"
echo "=== DONE ==="
