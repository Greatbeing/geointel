"""测试默认离线：不设 GEOINTEL_LLM_OFFLINE 跑全量测试也不会真连 LLM 网关。

背景：tests/test_macro_events.py 等用例走真实 llm.chat 路径，缺了离线开关就会
真的请求 127.0.0.1:3425 并挂起（gateway 在线时甚至会消耗 token）。

机制：unittest discover 按 sorted(os.listdir) 顺序 import 测试模块，且所有模块
import 完才开始跑用例。本文件名排在所有 test_*.py 之前，模块级 setdefault 因此
对整轮测试生效。显式设置 GEOINTEL_LLM_OFFLINE=0/off 时 setdefault 不覆盖，尊重
用户的显式选择；README 的测试命令也写明了该变量，双保险。
"""
import os
import subprocess
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# 关键一行：import 期生效，discover 会先加载本模块
os.environ.setdefault("GEOINTEL_LLM_OFFLINE", "1")

import llm  # noqa: E402


class OfflineDefaultTest(unittest.TestCase):
    def test_guard_sorts_before_all_other_test_modules(self):
        # discover 的机制是 sorted(os.listdir)：本文件必须排第一才会最先被 import
        here = os.path.dirname(os.path.abspath(__file__))
        names = sorted(n for n in os.listdir(here)
                       if n.startswith("test") and n.endswith(".py"))
        self.assertEqual(names[0], os.path.basename(__file__))

    def test_fresh_process_without_env_defaults_to_offline(self):
        # 子进程剥掉 GEOINTEL_LLM_OFFLINE，模拟「本地按 README 直接跑」
        env = dict(os.environ)
        env.pop("GEOINTEL_LLM_OFFLINE", None)
        code = (
            "import os, sys; sys.path.insert(0, os.path.join(os.getcwd(), 'tests'));"
            "import test_00_offline_default, llm;"
            "assert os.environ.get('GEOINTEL_LLM_OFFLINE') == '1';"
            "assert llm._offline() is True; print('offline-default-ok')"
        )
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        self.assertIn("offline-default-ok", r.stdout)

    def test_post_refuses_network_when_offline(self):
        with mock.patch.dict(os.environ, {"GEOINTEL_LLM_OFFLINE": "1"}):
            with self.assertRaises(RuntimeError) as ctx:
                llm._post("http://127.0.0.1:3425/v1/chat/completions", {}, {}, 5)
        self.assertIn("LLM offline", str(ctx.exception))

    def test_offline_chat_does_not_sleep_between_models(self):
        # 回归：离线时 5 个模型各瞬间失败，原先仍在模型间 sleep(0.25*(i+1))，
        # 合计 2.5s/次——test_macro_events 两个未注入 chat 的 resolve() 因此各慢 2.5s。
        with mock.patch.dict(os.environ, {"GEOINTEL_LLM_OFFLINE": "1"}), \
                mock.patch.object(llm, "_sleep",
                                  side_effect=AssertionError("离线模式不应 sleep")), \
                mock.patch.object(llm, "_record_fail"), \
                mock.patch.object(llm, "_record_usage"):
            with self.assertRaises(RuntimeError) as ctx:
                llm.chat("ping", max_tokens=8)
        self.assertIn("models exhausted", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
