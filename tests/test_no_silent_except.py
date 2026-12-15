"""结构性守卫：生产代码里不允许「吞掉异常而不留任何痕迹」。

## 为什么这条测试反复被改写

第一次：按 `except[^:]*:\\s*$` 扫描，漏掉行尾带 `# noqa` 的写法，
误报「静默 except 已归零」，实际还剩 6 处。

第二次：只查下一行是不是 `pass`，于是 `except ...: got = []` 又绕过去了
（store.py 的 FTS 查询就是这么藏的——检索坏掉时看起来像「没搜到材料」）。

**教训：判定「有没有留痕」不能靠匹配某一种写法，要靠判断 handler 体里
是否存在日志调用。** 所以本守卫用 AST：凡 except 块内没有 `log.*` / `print` /
`raise` / `warn` 等任何留痕动作的，一律算静默。

允许的例外要写明理由，并且只能减少、不能随意扩张。
"""
import ast
import io
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 允许完全不记日志的 except 及原因。
# 只允许 log.py：它是日志模块本身，写日志失败再记日志会递归。
ALLOWED_FILES = {
    "log.py": "日志模块自身：写日志失败再记日志会递归",
}

# handler 体里出现这些调用即视为「留了痕迹」。
_TRACE_CALLS = {"log", "print", "raise", "warn", "warning", "error", "debug",
                "info", "exception", "exit", "fail"}


def _is_traced(handler):
    """except 块里有没有任何留痕动作（日志/打印/抛出/退出）。"""
    for node in ast.walk(handler):
        if isinstance(node, ast.Raise):
            return True
        if isinstance(node, ast.Call):
            fn = node.func
            name = None
            if isinstance(fn, ast.Attribute):
                name = fn.attr
                # log.warn(...) / sys.exit(...) 这类
                if isinstance(fn.value, ast.Name) and fn.value.id in ("log", "sys", "logger"):
                    return True
            elif isinstance(fn, ast.Name):
                name = fn.id
            if name in _TRACE_CALLS:
                return True
    return False


def silent_handlers():
    """返回 [(文件, 行号, except 类型, 代码片段)]：块内无任何留痕的 except。"""
    found = []
    for name in sorted(os.listdir(ROOT)):
        if not name.endswith(".py") or name in ALLOWED_FILES:
            continue
        path = os.path.join(ROOT, name)
        with io.open(path, encoding="utf-8") as f:
            src = f.read()
        try:
            tree = ast.parse(src)
        except SyntaxError:  # 语法错误由其它测试负责
            continue
        lines = src.split("\n")
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler):
                continue
            if _is_traced(node):
                continue
            # 显式允许：# noqa: BLE001 只表示「捕获宽泛异常」，不是「可以静默」
            snippet = lines[node.lineno - 1].strip() if node.lineno <= len(lines) else ""
            found.append((name, node.lineno, node.type and ast.unparse(node.type) or "", snippet))
    return found


# 棘轮基线：审计当日实测「无任何留痕的 except」共 160 处，其中 69 处捕获的是
# 宽泛 Exception（风险最高）。一次改完 160 处既不现实也不负责——很多是
# 「可选文件读不到就用默认值」的正常降级。所以这里冻结基线：
# **数量只许减少，不许增加**。每修一批就把这两个数字调小。
# 目标是把「宽泛 Exception」那一档清零（OSError/ValueError 这类窄捕获可以长期存在）。
BASELINE_TOTAL = 160
BASELINE_BROAD = 69

_BROAD = {"", "Exception", "BaseException", "Exception as exc"}


class NoSilentExceptTest(unittest.TestCase):
    def test_total_does_not_grow(self):
        offenders = silent_handlers()
        self.assertLessEqual(
            len(offenders), BASELINE_TOTAL,
            "无留痕的 except 增加了（基线 %d，现在 %d）。新增代码请写分级日志："
            "预期降级 debug / 数据质量 warn / 写失败 error。\n%s"
            % (BASELINE_TOTAL, len(offenders),
               "\n".join("  %s:%d [%s] %s" % o for o in offenders[:40])))

    def test_broad_exception_does_not_grow(self):
        """宽泛 Exception 是最危险的形态：它会把 CodingError 也一起吞掉。

        上一版守卫只查 `pass`，于是 store.py 的 `except ...: got = []` 藏了
        很久——检索坏掉时看起来像「没搜到材料」。这些必须优先清理。
        """
        broad = [o for o in silent_handlers() if o[2] in _BROAD]
        self.assertLessEqual(len(broad), BASELINE_BROAD,
                             "捕获宽泛 Exception 且无留痕的 except 增加了（基线 %d，现在 %d）：\n%s"
                             % (BASELINE_BROAD, len(broad),
                                "\n".join("  %s:%d %s" % (b[0], b[1], b[3]) for b in broad[:40])))

    def test_logger_is_the_only_allowed_file(self):
        self.assertEqual(set(ALLOWED_FILES), {"log.py"})

    def test_guard_catches_assignment_variant(self):
        """守卫必须能抓住 `except: x = []` 这类变体。

        这正是上一版漏掉的形态：store.py 的 FTS 查询用 `got = []` 把
        「检索坏了」伪装成「没搜到」。用一段最小源码验证守卫真的会报。
        """
        src = (
            "def f(con):\n"
            "    try:\n"
            "        return con.execute('x')\n"
            "    except Exception:\n"
            "        got = []\n"
            "        return got\n"
        )
        tree = ast.parse(src)
        handlers = [n for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler)]
        self.assertEqual(len(handlers), 1)
        self.assertFalse(_is_traced(handlers[0]), "赋空值也必须被视为无留痕")

    def test_guard_accepts_logging_variant(self):
        src = (
            "def f():\n"
            "    try:\n"
            "        return 1\n"
            "    except Exception as exc:\n"
            "        log.warn('x_failed', error=str(exc))\n"
            "        return 0\n"
        )
        handlers = [n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ExceptHandler)]
        self.assertTrue(_is_traced(handlers[0]))

    def test_guard_accepts_raise_variant(self):
        src = (
            "def f():\n"
            "    try:\n"
            "        return 1\n"
            "    except Exception:\n"
            "        raise\n"
        )
        handlers = [n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ExceptHandler)]
        self.assertTrue(_is_traced(handlers[0]))


if __name__ == "__main__":
    unittest.main()