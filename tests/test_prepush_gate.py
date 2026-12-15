"""推 main 前的测试闸门：hooks/pre-push + prepush_check.sh。

为什么需要它：main 上 100/204 条提交是云机身份创建的，云机是一等开发机。
GitHub 的 required status checks 会掐断云机的自动推送，给云机加 bypass 又
等于对同一个 admin 身份失效——所以 CI 门槛只能落在**推送点**上。
这条测试守住那个门槛真的在拦。
"""
import os
import shutil
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(ROOT, "hooks", "pre-push")
ZERO = "0" * 40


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
        r = self.run_hook("refs/heads/main", GEOINTEL_PREPUSH_CMD="false",
                          PREPUSH_SKIP="1")
        self.assertEqual(r.returncode, 0)
        self.assertIn("跳过测试闸门", r.stdout)

if __name__ == "__main__":
    unittest.main()