"""部署一致性：仓库里的 systemd 单元文件必须配对齐全，且都有对应的 run 脚本。

背景：install-geointel.sh 旧版引用了仓库里根本不存在的单元文件，装出的机器缺
decide / market 定时器。这里把「单元 ↔ 脚本 ↔ 定时器」的对应关系钉住。
"""
import glob
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


class TestDeployUnits(unittest.TestCase):
    def setUp(self):
        self.services = {os.path.basename(p)[:-8] for p in glob.glob(os.path.join(ROOT, "geointel-*.service"))}
        self.timers = {os.path.basename(p)[:-6] for p in glob.glob(os.path.join(ROOT, "geointel-*.timer"))}

    def test_every_service_has_timer_and_vice_versa(self):
        self.assertEqual(self.services, self.timers)
        self.assertGreaterEqual(len(self.services), 7)

    def test_required_jobs_present(self):
        for job in ("collect", "digest", "watch", "decide", "market", "macro-daily", "macro-weekly"):
            self.assertIn("geointel-" + job, self.services, "缺少 %s 的单元文件" % job)

    def test_each_service_script_exists(self):
        for s in sorted(self.services):
            m = re.search(r"^ExecStart=\S+/(run-[\w-]+\.sh)", _read(os.path.join(ROOT, s + ".service")), re.M)
            self.assertIsNotNone(m, "%s 没有指向 run 脚本" % s)
            self.assertTrue(os.path.exists(os.path.join(ROOT, m.group(1))),
                            "%s 指向的脚本不存在：%s" % (s, m.group(1)))

    def test_timer_points_to_its_service(self):
        for t in sorted(self.timers):
            body = _read(os.path.join(ROOT, t + ".timer"))
            self.assertIn("Unit=%s.service" % t, body)
            self.assertIn("OnCalendar=", body)
            self.assertIn("WantedBy=timers.target", body)


if __name__ == "__main__":
    unittest.main()
