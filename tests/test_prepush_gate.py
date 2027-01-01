"""推 main 前的测试闸门：hooks/pre-push + prepush_check.sh。

为什么需要它：main 上 100/204 条提交是云机身份创建的，云机是一等开发机。
GitHub 的 required status checks 会掐断云机的自动推送，给云机加 bypass 又
等于对同一个 admin 身份失效——所以 CI 门槛只能落在**推送点**上。
这条测试守住那个门槛真的在拦。
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(ROOT, "hooks", "pre-push")
SCRIPT = os.path.join(ROOT, "prepush_check.sh")
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "test.yml")
ZERO = "0" * 40

# 假 python：只回应 prepush_check.sh 的探测/命令，不跑真实测试（避免递归）。
FAKE_PY = """#!/bin/bash
case "$*" in
  *"ruff --version"*) [ "{ruff}" = MISSING ] && exit 1; echo "ruff {ruff}"; exit 0 ;;
  *"mypy --version"*) [ "{mypy}" = MISSING ] && exit 1; echo "mypy {mypy} (compiled: yes)"; exit 0 ;;
  *"ruff check ."*) exit 0 ;;
  *"mypy ."*) exit 0 ;;
  *"unittest discover"*) exit 0 ;;
  *"import sys"*) exit 0 ;;
  *"import unittest"*) exit 0 ;;
esac
exit 0
"""


def _fake_python(ruff="0.15.11", mypy="2.4.1"):
    d = tempfile.mkdtemp(prefix="geointel-fakepy-")
    p = os.path.join(d, "python.sh")
    with open(p, "w", newline="\n", encoding="utf-8") as fh:
        fh.write(FAKE_PY.replace("{ruff}", ruff).replace("{mypy}", mypy))
    # Linux 上 open(..., "w") 建出的文件是 0644，GEOINTEL_PYTHON 会被直接 exec，
    # 缺执行位会让探测报「未安装」（Windows/Git Bash 不查执行位，故本地不复现）
    os.chmod(p, 0o755)
    # eval 会吃掉反斜杠，给 bash 的路径必须用正斜杠
    return p.replace("\\", "/")


def _head():
    out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                         capture_output=True, text=True, encoding="utf-8", errors="replace")
    return out.stdout.strip() or ZERO


# 注意：单测里一律用 GEOINTEL_PREPUSH_CMD 覆盖命令，绝不跑真实测试套件——
# 否则 prepush_check.sh 会重新 discover 到本文件，无限递归。
@unittest.skipUnless(shutil.which("bash") and shutil.which("git"), "需要 bash 与 git")
class PrePushGateTest(unittest.TestCase):
    """钩子只从 stdin 读引用，不会真的推送——所以可以在单测里安全跑。"""

    def run_hook(self, remote_ref, **env):
        payload = "refs/heads/x %s %s %s\n" % (_head(), remote_ref, ZERO)
        base = dict(os.environ)
        base.pop("PREPUSH_SKIP", None)
        base["GEOINTEL_PREPUSH_LOG"] = os.path.join(
            base.get("TMPDIR") or base.get("TEMP") or "/tmp", "geointel-prepush-test.log")
        base.update(env)
        return subprocess.run(["bash", HOOK], cwd=ROOT, input=payload,
                              capture_output=True, text=True, encoding="utf-8", errors="replace", env=base)

    def test_failing_suite_blocks_main(self):
        r = self.run_hook("refs/heads/main", GEOINTEL_PREPUSH_CMD="false")
        self.assertEqual(r.returncode, 1, r.stderr[-500:])
        self.assertIn("拒绝推送 main", r.stderr)

    def test_passing_suite_allows_main(self):
        r = self.run_hook("refs/heads/main", GEOINTEL_PREPUSH_CMD="true")
        self.assertEqual(r.returncode, 0, r.stderr[-500:])

    def test_generated_branch_is_not_gated(self):
        # artifacts 承载可再生的生成物，云机每两小时推一次：卡它等于让站点停更
        r = self.run_hook("refs/heads/artifacts", GEOINTEL_PREPUSH_CMD="false")
        self.assertEqual(r.returncode, 0, r.stderr[-500:])

    def test_tag_push_is_not_gated(self):
        r = self.run_hook("refs/tags/v1", GEOINTEL_PREPUSH_CMD="false")
        self.assertEqual(r.returncode, 0, r.stderr[-500:])

    def test_skip_switch_is_explicit_and_loud(self):
        skip_log = os.path.join(tempfile.mkdtemp(prefix="geointel-skip-"), "skips.log")
        r = self.run_hook("refs/heads/main", GEOINTEL_PREPUSH_CMD="false",
                          PREPUSH_SKIP="1", GEOINTEL_PREPUSH_SKIP_LOG=skip_log)
        self.assertEqual(r.returncode, 0)
        self.assertIn("跳过检查", r.stdout)
        # 「会留痕」必须是真的：追加一行可审计记录，含时间、分支、HEAD
        with open(skip_log, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("PREPUSH_SKIP=1", lines[0])
        self.assertIn("branch=", lines[0])
        self.assertIn("head=", lines[0])

    def run_script(self, **env):
        base = dict(os.environ)
        base.pop("PREPUSH_SKIP", None)
        base.pop("GEOINTEL_PREPUSH_CMD", None)
        base["GEOINTEL_PREPUSH_LOG"] = os.path.join(
            base.get("TMPDIR") or base.get("TEMP") or "/tmp", "geointel-prepush-test.log")
        base.update(env)
        return subprocess.run(["bash", SCRIPT], cwd=ROOT, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", env=base)

    def test_pinned_versions_match_ci_workflow(self):
        with open(WORKFLOW, encoding="utf-8") as fh:
            wf = fh.read()
        with open(SCRIPT, encoding="utf-8") as fh:
            sh = fh.read()
        for tool in ("ruff", "mypy"):
            m = re.search(r"%s==([0-9][0-9.]*)" % tool, wf)
            self.assertIsNotNone(m, "CI 工作流里找不到 %s==x.y.z" % tool)
            self.assertIn('"%s==%s"' % (tool, m.group(1)), sh,
                          "prepush_check.sh 的 %s 版本未对齐 CI %s" % (tool, m.group(1)))

    def test_missing_lint_tools_warn_loudly_but_do_not_block(self):
        # 云机没装 ruff/mypy：可以跳过，但不能静默——stderr 必须明示警告与 CI 锁定版本
        r = self.run_script(GEOINTEL_PYTHON=_fake_python(ruff="MISSING", mypy="MISSING"))
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        self.assertIn("警告 ruff 未安装", r.stderr)
        self.assertIn("ruff==0.15.11", r.stderr)
        self.assertIn("警告 mypy 未安装", r.stderr)
        self.assertIn("mypy==2.4.1", r.stderr)

    def test_mismatched_lint_version_warns_but_does_not_block(self):
        # 本机 mypy 1.20.1 vs CI 2.4.1：版本不符要大声警告并留痕，但不能拦用户自己的推送
        log_path = os.path.join(tempfile.mkdtemp(prefix="geointel-plog-"), "prepush.log")
        r = self.run_script(GEOINTEL_PYTHON=_fake_python(ruff="0.15.11", mypy="1.20.1"),
                            GEOINTEL_PREPUSH_LOG=log_path)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("mypy 版本 1.20.1 ≠ CI 锁定 mypy==2.4.1", r.stderr)
        self.assertIn("mypy (1.20.1)", r.stdout)
        with open(log_path, encoding="utf-8") as fh:
            log = fh.read()
        self.assertIn("WARN mypy version=1.20.1 want=mypy==2.4.1", log)

if __name__ == "__main__":
    unittest.main()