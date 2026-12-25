"""render.build 跨进程互斥锁的回归测试。

2026-12-25：冻结恢复时 4 个 geointel 服务同时补跑，会同时 render.build()，
彼此踩 docs/search.json.tmp，导致 FileNotFoundError。build 入口现在有 flock。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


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


if __name__ == "__main__":
    unittest.main()
