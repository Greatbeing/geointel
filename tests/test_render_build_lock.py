"""render.build 跨进程互斥锁的回归测试。

2026-12-25：冻结恢复时 4 个 geointel 服务同时补跑，会同时 render.build()，
彼此踩 docs/search.json.tmp，导致 FileNotFoundError。build 入口现在有 flock。
"""
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

_HOLDER = (
    "import sys, time, render\n"
    "with render._build_lock():\n"
    "    print('LOCKED', flush=True)\n"
    "    time.sleep(float(sys.argv[1]))\n"
    "print('RELEASED', flush=True)\n"
)
_WAITER = (
    "import sys, time, render\n"
    "t0 = time.monotonic()\n"
    "with render._build_lock():\n"
    "    print('ACQUIRED %.3f' % (time.monotonic() - t0), flush=True)\n"
)


def _env():
    env = dict(os.environ)
    env["GEOINTEL_LLM_OFFLINE"] = "1"
    env["PYTHONPATH"] = ROOT + os.pathsep + env.get("PYTHONPATH", "")
    return env


class BuildLockTest(unittest.TestCase):
    def test_lock_context_is_reentrant(self):
        import render
        # 同进程可重入，不阻塞
        with render._build_lock():
            with render._build_lock():
                ok = True
        self.assertTrue(ok)

    def test_build_lock_file_exists_path(self):
        import render
        self.assertTrue(render._build_lock_path().endswith("render.lock"))

    def test_cross_process_contender_waits_until_holder_releases(self):
        # 另一进程持锁 1.0s；第二进程必须等到释放后才拿到锁（而不是直接冲进去）
        holder = subprocess.Popen(
            [sys.executable, "-c", _HOLDER, "1.0"], cwd=ROOT, env=_env(),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
            errors="replace")
        waiter = None
        try:
            line = holder.stdout.readline().strip()
            self.assertEqual(line, "LOCKED", holder.stderr.read() if line != "LOCKED" else "")
            waiter = subprocess.Popen(
                [sys.executable, "-c", _WAITER], cwd=ROOT, env=_env(),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                encoding="utf-8", errors="replace")
            out, err = waiter.communicate(timeout=30)
            self.assertEqual(waiter.returncode, 0, err[-500:])
            self.assertIn("ACQUIRED", out)
            waited = float(out.strip().split()[-1])
            self.assertGreaterEqual(waited, 0.5,
                                    "第二进程未等待持锁者释放就拿到了锁（waited=%.2fs）" % waited)
            hout, herr = holder.communicate(timeout=30)
            self.assertEqual(holder.returncode, 0, herr[-500:])
            self.assertIn("RELEASED", hout)
        finally:
            for p in (waiter, holder):
                if p is not None and p.poll() is None:
                    p.kill()
                    p.wait(timeout=10)


if __name__ == "__main__":
    unittest.main()
