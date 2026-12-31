"""决策页与首页的呈现口径：决策页列全部版本，首页不混入决策区块。"""
import io
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


class DecisionIndexScopeTest(unittest.TestCase):
    def test_decision_page_lists_all_versions_not_latest_only(self):
        path = os.path.join(ROOT, "docs", "decisions.html")
        if not os.path.exists(path):
            self.skipTest("docs/decisions.html 未生成")
        with io.open(path, encoding="utf-8") as f:
            html = f.read()
        listed = re.findall(r'href="[^"]*/decisions/([^"]+)\.html"', html)
        # docs/ 与 out/ 是两个独立的忽略目录：只检查其中一个会漏。
        # CI 里 docs 在测试之后才 checkout（站点门禁那步），本地则可能反过来。
        memo_dir = os.path.join(ROOT, "out", "decisions")
        if not os.path.isdir(memo_dir):
            self.skipTest("out/decisions 未生成")
        memos = [n[:-3] for n in os.listdir(memo_dir) if n.endswith(".md")]
        if not memos:
            self.skipTest("无备忘录")
        # 页面条目数应与备忘录文件数一致（按日期倒序全量列出）
        self.assertEqual(len(listed), len(memos),
                         "决策页应列出全部 %d 版，实际 %d" % (len(memos), len(listed)))
        # 最新版不带「旧版」标记，历史版本必须标注
        self.assertIn("旧版", html)

    def test_home_has_no_decision_section(self):
        with io.open(os.path.join(ROOT, "render", "digest.py"), encoding="utf-8") as f:
            src = f.read()
        start = src.find('write("index.html"')
        self.assertGreaterEqual(start, 0, "首页构建已不在 render/digest.py？")
        body = src[max(0, start - 4000):start]
        self.assertNotIn("决策备忘录（最新", body,
                         "首页不应再有决策备忘录区块")

    def test_page_has_only_research_sections(self):
        with io.open(os.path.join(ROOT, "render", "macro.py"), encoding="utf-8") as f:
            src = f.read()
        start = src.find("def build_amro(")
        end = src.find("\ndef ", start + 10)
        body = src[start:] if end < 0 else src[start:end]
        for keep in ("区域汇率与风险信号", "年度指标", "口径"):
            self.assertIn(keep, body, "缺少应有小节：" + keep)
        for gone in ("当前判断与结局", "情报材料（"):
            self.assertNotIn(gone, body, "不应再出现的旧小节：" + gone)


if __name__ == "__main__":
    unittest.main()