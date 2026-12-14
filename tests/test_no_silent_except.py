"""结构性守卫：生产代码里不允许出现「吞掉异常」的 `except ...: pass`。

为什么要有这条：上一轮我按 `except[^:]*:\\s*$` 扫描，漏掉了行尾带 `# noqa`
注释的写法，于是误报「静默 except 已归零」，实际还剩 6 处。这种「扫描模式
比问题窄」的错误，靠人工复查会反复发生——所以把它固化成测试。

允许的例外只有 `log.py`：它就是日志模块本身，写日志失败再记日志会递归。
其余位置必须记日志（分级自选：预期降级 debug、数据质量 warn、写失败 error）。
"""
import io
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 允许静默的文件及原因
ALLOWED = {
    "log.py": "日志模块自身：写日志失败再记日志会递归",
}

# 匹配 except 行（允许行尾注释），再看下一行是不是只有 pass
_EXCEPT_RE = re.compile(r"^\s*except\b.*:\s*(#.*)?$")


def silent_excepts():
    found = []
    for name in sorted(os.listdir(ROOT)):
        if not name.endswith(".py"):
            continue
        path = os.path.join(ROOT, name)
        with io.open(path, encoding="utf-8") as f:
            lines = f.read().split("\n")
        for i, line in enumerate(lines):
            if _EXCEPT_RE.match(line):
                nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
                if nxt == "pass":
                    found.append((name, i + 1, line.strip()))
    return found


class NoSilentExceptTest(unittest.TestCase):
    def test_no_silent_except_outside_logger(self):
        offenders = [(f, ln) for f, ln, _ in silent_excepts() if f not in ALLOWED]
        self.assertEqual(
            offenders, [],
            "以下位置吞掉了异常，请改为分级日志（预期降级 debug / 数据质量 warn / "
            "写失败 error）：%r" % (offenders,))

    def test_logger_is_the_only_allowed_exception(self):
        # 防止有人顺手把 log.py 加进白名单之外的文件
        self.assertEqual(set(ALLOWED), {"log.py"})


if __name__ == "__main__":
    unittest.main()