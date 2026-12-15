"""备份：快照可读、保留策略正确、幂等。

为什么值得测：备份是「出事时才用」的东西，平时没人看。如果它静默产出坏包，
等到真出事那天才发现——那已经是最坏的时刻。所以这里真的解压、真的读库。
"""
import gzip
import io
import os
import sqlite3
import sys
import tarfile
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import backup  # noqa: E402


def _touch(path, text=""):
    """写一个空/短文件；显式关闭句柄，避免 -W error::ResourceWarning 下报错。"""
    with io.open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _make_db(path, rows=3):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE items(id TEXT PRIMARY KEY, title TEXT)")
    for i in range(rows):
        con.execute("INSERT INTO items VALUES(?,?)", ("id%d" % i, "标题%d" % i))
    con.commit()
    con.close()


class PlanTest(unittest.TestCase):
    def test_plan_lists_both_kinds_when_empty(self):
        with tempfile.TemporaryDirectory() as d:
            todo = backup.plan("2026-12-15", d)
        self.assertEqual([k for k, _p in todo], ["intel", "state"])

    def test_plan_is_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            for kind, path in backup.plan("2026-12-15", d):
                _touch(path)
            self.assertEqual(backup.plan("2026-12-15", d), [])

    def test_force_replans_existing(self):
        with tempfile.TemporaryDirectory() as d:
            for kind, path in backup.plan("2026-12-15", d):
                _touch(path)
            self.assertEqual(len(backup.plan("2026-12-15", d, force=True)), 2)


class PruneTest(unittest.TestCase):
    def test_keeps_newest_n(self):
        with tempfile.TemporaryDirectory() as d:
            for day in ("2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"):
                _touch(os.path.join(d, "state-%s.tgz" % day))
            removed = backup.prune(d, "state", keep=2)
            left = sorted(os.path.basename(p) for p in os.listdir(d))
        self.assertEqual(len(removed), 2)
        self.assertEqual(left, ["state-2026-12-03.tgz", "state-2026-12-04.tgz"])

    def test_ignores_unrelated_files(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("state-2026-12-01.tgz", "notes.txt", "state-bad.tgz"):
                _touch(os.path.join(d, name))
            backup.prune(d, "state", keep=0)
            left = sorted(os.listdir(d))
        self.assertEqual(left, ["notes.txt", "state-bad.tgz"])


class BackupDbTest(unittest.TestCase):
    def test_snapshot_is_readable_and_complete(self):
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "t.db")
            _make_db(db, rows=5)
            target = os.path.join(d, "intel-2026-12-15.db.gz")
            backup.backup_db(db, target)
            self.assertTrue(os.path.exists(target))
            raw = os.path.join(d, "restored.db")
            with gzip.open(target, "rb") as fi, io.open(raw, "wb") as fo:
                fo.write(fi.read())
            con = sqlite3.connect(raw)
            try:
                n = con.execute("SELECT COUNT(*) FROM items").fetchone()[0]
                first = con.execute("SELECT title FROM items ORDER BY id LIMIT 1").fetchone()[0]
            finally:
                con.close()
            # 中间态 .raw 不能留下
            self.assertFalse(os.path.exists(target[:-3] + ".raw"))
        self.assertEqual(n, 5)
        self.assertEqual(first, "标题0")

    def test_wal_mode_db_backs_up_consistently(self):
        # WAL 模式下的在线备份：必须拿到已提交的数据
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "wal.db")
            con = sqlite3.connect(db)
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("CREATE TABLE t(x INTEGER)")
            con.execute("INSERT INTO t VALUES(42)")
            con.commit()
            target = os.path.join(d, "intel-x.db.gz")
            try:
                backup.backup_db(db, target)
            finally:
                con.close()
            self.assertTrue(os.path.getsize(target) > 0)


class BackupStateTest(unittest.TestCase):
    def test_tar_contains_expected_paths(self):
        with tempfile.TemporaryDirectory() as d:
            cwd = os.getcwd()
            os.chdir(d)
            try:
                os.makedirs("out/decisions")
                _touch("out/decisions/a.json", "{}")
                _touch("scores.jsonl", "{}\n")
                target = "state-x.tgz"
                entries = backup.backup_state(target, ["out/decisions", "scores.jsonl",
                                                       "不存在的东西"])
                with tarfile.open(target) as tar:
                    names = sorted(tar.getnames())
            finally:
                os.chdir(cwd)
        self.assertEqual(entries, ["out/decisions", "scores.jsonl"])
        self.assertIn("scores.jsonl", names)
        self.assertTrue(any("a.json" in n for n in names))

    def test_nothing_to_backup_raises(self):
        with tempfile.TemporaryDirectory() as d:
            cwd = os.getcwd()
            os.chdir(d)
            try:
                with self.assertRaises(FileNotFoundError):
                    backup.backup_state(os.path.join(d, "s.tgz"), ["nope"])
            finally:
                os.chdir(cwd)


class EndToEndTest(unittest.TestCase):
    def test_main_writes_then_skips(self):
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "intel.db")
            _make_db(db, rows=2)
            cwd = os.getcwd()
            os.chdir(d)
            try:
                os.makedirs("out/decisions")
                _touch("out/decisions/a.json", "{}")
                code = backup.main(["--dir", os.path.join(d, "bk"), "--db", db,
                                    "--day", "2026-12-15"])
                self.assertEqual(code, 0)
                names = sorted(os.listdir(os.path.join(d, "bk")))
                # 第二次：应跳过且返回 0
                code2 = backup.main(["--dir", os.path.join(d, "bk"), "--db", db,
                                     "--day", "2026-12-15"])
            finally:
                os.chdir(cwd)
        self.assertEqual(names, ["intel-2026-12-15.db.gz", "state-2026-12-15.tgz"])
        self.assertEqual(code2, 0)


if __name__ == "__main__":
    unittest.main()