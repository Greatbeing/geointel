"""jsonio.dump_json：原子写 JSON（tmp + os.replace）。

关键性质不是「能写出来」，而是**写失败不留半截文件**：
本仓库有 12 处 JSON 写入（备忘录 meta、轮转状态、指标快照、翻译缓存…），
进程被杀时若留下截断 JSON，下次读直接解析失败，比没有文件更糟
（没有文件会重建，坏文件会一直坏）。
"""
import io
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import jsonio  # noqa: E402


class DumpJsonTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "x.json")

    def _read(self, path=None):
        with io.open(path or self.path, encoding="utf-8") as f:
            return f.read()

    def test_roundtrip(self):
        data = {"a": 1, "b": ["中", "文"]}
        jsonio.dump_json(self.path, data)
        self.assertEqual(json.loads(self._read()), data)

    def test_creates_parent_dirs(self):
        nested = os.path.join(self.tmp.name, "deep", "er", "x.json")
        jsonio.dump_json(nested, {"ok": True})
        self.assertEqual(json.loads(self._read(nested)), {"ok": True})

    def test_indent_matches_json_dump(self):
        data = {"a": 1, "b": {"c": 2}}
        jsonio.dump_json(self.path, data, indent=2)
        self.assertEqual(self._read(), json.dumps(data, ensure_ascii=False, indent=2))

    def test_compact_separators(self):
        data = {"a": 1, "b": 2}
        jsonio.dump_json(self.path, data, indent=None, separators=(",", ":"))
        self.assertEqual(self._read(), '{"a":1,"b":2}')

    def test_sort_keys_and_indent_zero(self):
        jsonio.dump_json(self.path, {"b": 1, "a": 2}, indent=0, sort_keys=True)
        text = self._read()
        self.assertLess(text.index('"a"'), text.index('"b"'))

    def test_newline_flag(self):
        jsonio.dump_json(self.path, {"a": 1})
        self.assertFalse(self._read().endswith("\n"))
        jsonio.dump_json(self.path, {"a": 1}, newline=True)
        self.assertTrue(self._read().endswith("\n"))

    def test_overwrites_and_leaves_no_tmp(self):
        jsonio.dump_json(self.path, {"v": 1})
        jsonio.dump_json(self.path, {"v": 2})
        self.assertEqual(json.loads(self._read()), {"v": 2})
        self.assertFalse(os.path.exists(self.path + ".tmp"))

    def test_serialization_failure_keeps_old_file(self):
        jsonio.dump_json(self.path, {"keep": "me"})
        before = self._read()
        with self.assertRaises(TypeError):
            jsonio.dump_json(self.path, {"bad": object()})
        self.assertEqual(self._read(), before)              # 旧文件完好
        self.assertFalse(os.path.exists(self.path + ".tmp"))  # 没留垃圾

    def test_non_ascii_is_not_escaped(self):
        jsonio.dump_json(self.path, {"k": "中国"})
        self.assertIn("中国", self._read())


class LoadJsonTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "y.json")

    def test_missing_returns_default(self):
        self.assertEqual(jsonio.load_json(self.path, default={"d": 1}), {"d": 1})
        self.assertIsNone(jsonio.load_json(self.path))

    def test_corrupt_returns_default(self):
        with io.open(self.path, "w", encoding="utf-8") as f:
            f.write('{"broken": ')
        self.assertEqual(jsonio.load_json(self.path, default=[]), [])

    def test_reads_valid(self):
        jsonio.dump_json(self.path, {"a": 1})
        self.assertEqual(jsonio.load_json(self.path), {"a": 1})


if __name__ == "__main__":
    unittest.main()