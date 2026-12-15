"""store 的连接安全：异常路径也必须关闭连接。

## 为什么要这条

`store.py` 里 11 个函数原本都是 `con = connect(); ...; con.close()`——
中途抛异常，`close()` 就被跳过了。脚本短命时 OS 会回收，但
`render.build` 一轮要调十几次 store，中途失败会累积未关闭句柄；
同文件的 `record_llm_call` 早就用了 `try/finally`，说明这是漏统一而不是有意为之。

结构断言防回归，行为断言证明真的关上了。
"""
import ast
import io
import os
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


class StructuralTest(unittest.TestCase):
    def test_every_connect_has_finally(self):
        with io.open(os.path.join(ROOT, "store.py"), encoding="utf-8") as f:
            src = f.read()
        tree = ast.parse(src)
        offenders = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            body_src = ast.unparse(node)
            if "connect()" not in body_src or "con.close()" not in body_src:
                continue
            if "finally:" not in body_src:
                offenders.append("%s:%d" % (node.name, node.lineno))
        self.assertEqual(offenders, [],
                         "这些函数用 connect() 但没有 try/finally 兜底，"
                         "异常时连接会泄漏：%r" % (offenders,))

    def test_connect_is_only_called_through_helpers(self):
        """除 connect() 自身外，不允许出现裸的 sqlite3.connect。"""
        with io.open(os.path.join(ROOT, "store.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertEqual(src.count("sqlite3.connect("), 1,
                         "store.py 里应当只有 connect() 内部调用一次 sqlite3.connect")


class BehaviorTest(unittest.TestCase):
    """真的让函数中途抛异常，然后确认连接被关掉。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "t.db")
        self._old_db = os.environ.get("GEOINTEL_DB")
        os.environ["GEOINTEL_DB"] = self.db
        import store
        self.store = store
        self.opened = []
        self._real_connect = store.connect

        def spy():
            con = self._real_connect()
            self.opened.append(con)
            return con

        store.connect = spy

    def tearDown(self):
        self.store.connect = self._real_connect
        if self._old_db is None:
            os.environ.pop("GEOINTEL_DB", None)
        else:
            os.environ["GEOINTEL_DB"] = self._old_db
        self.tmp.cleanup()

    def _closed(self, con):
        """sqlite3 没有公开的 closed 属性，用一次查询来判断。"""
        try:
            con.execute("SELECT 1")
            return False
        except sqlite3.ProgrammingError:
            return True

    def test_exception_mid_function_closes_connection(self):
        # upsert_many 缺 id 会在写入时抛 KeyError，此时连接必须被关掉
        with self.assertRaises(KeyError):
            self.store.upsert_many([{"source": "x", "title": "t"}])
        self.assertTrue(self.opened, "没有记录到连接，说明 spy 没生效")
        self.assertTrue(all(self._closed(c) for c in self.opened),
                        "异常路径下连接没有被关闭")

    def test_normal_path_still_closes(self):
        self.store.upsert_many([])
        self.assertTrue(all(self._closed(c) for c in self.opened))

    def test_search_closes_on_error(self):
        # search 内部有 FTS 查询，传入非法参数路径也应保证关闭
        self.store.upsert_many([])
        try:
            self.store.search("", limit=5)
        except Exception:  # noqa: BLE001 — 这里只关心连接是否关闭
            pass
        self.assertTrue(self.opened)
        self.assertTrue(all(self._closed(c) for c in self.opened))


if __name__ == "__main__":
    unittest.main()