#!/usr/bin/env bash
# 推送 v2 重构分支并开 PR。
#
# 沙箱里没有你的 GitHub 凭据，所以这一步必须由你来跑。
# Token 只从环境变量读，不接受命令行参数（避免落进 shell 历史和进程列表）。
#
#   export GITHUB_TOKEN=ghp_xxx
#   bash scripts/push_pr.sh
#
# Token 需要的权限：对 github.com/Greatbeing/geointel 有 Contents: write + Pull requests: write。
set -euo pipefail

OWNER_REPO="${OWNER_REPO:-Greatbeing/geointel}"
BRANCH="${BRANCH:-feat/v2-rewrite}"
BASE="${BASE:-main}"

if [[ -z "${GITHUB_TOKEN:-}" ]]; then
  cat >&2 <<'MSG'
缺少 GITHUB_TOKEN。

在 https://github.com/settings/tokens 建一个 token（勾 repo 或 Contents+PR 写权限），然后：

    export GITHUB_TOKEN=ghp_xxxx
    bash scripts/push_pr.sh

MSG
  exit 2
fi

cd "$(git rev-parse --show-toplevel)"

echo "==> 远端：$OWNER_REPO"
echo "==> 分支：$BRANCH → $BASE"

# 用 token 走 https，凭据只在本次命令的环境中存在，不写进 .git/config
remote_url="https://x-access-token:${GITHUB_TOKEN}@github.com/${OWNER_REPO}.git"

echo "==> 推送分支"
git push "$remote_url" "$BRANCH"

echo "==> 创建/更新 PR"
body_file="PULL_REQUEST.md"
[[ -f "$body_file" ]] || { echo "缺少 $body_file" >&2; exit 1; }

# 用 GitHub API 建 PR。用 python 拼 JSON，避免 shell 转义中文正文出错
python3 - "$OWNER_REPO" "$BRANCH" "$BASE" "$body_file" <<'PY'
import json, os, sys, urllib.error, urllib.request

repo, head, base, body_path = sys.argv[1:5]
token = os.environ["GITHUB_TOKEN"]
title = "geointel v2：系统重构（行为不变，66 项差分可验）"
payload = {
    "title": title,
    "head": head,
    "base": base,
    "body": open(body_path, encoding="utf-8").read(),
}

def call(url, data=None, method="GET"):
    req = urllib.request.Request(
        url,
        data=json.dumps(data).encode() if data else None,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": "geointel-push-script",
        },
    )
    return urllib.request.urlopen(req, timeout=30)

try:
    with call(f"https://api.github.com/repos/{repo}/pulls", payload, "POST") as r:
        pr = json.load(r)
    print("已创建 PR：", pr["html_url"])
except urllib.error.HTTPError as e:
    body = e.read().decode(errors="replace")
    if e.code == 422 and "already exists" in body:
        print("该分支已有打开的 PR，转到网页更新描述：")
        print(f"  https://github.com/{repo}/pulls")
    else:
        print(f"建 PR 失败 HTTP {e.code}：{body[:500]}", file=sys.stderr)
        print("分支已经推上去了，可以手动开 PR：", file=sys.stderr)
        print(f"  https://github.com/{repo}/compare/{base}...{head}?expand=1", file=sys.stderr)
        sys.exit(1)
PY

echo "==> 完成"
