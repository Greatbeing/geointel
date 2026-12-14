"""发布链路加固：发布闸门、原子替换、flock 串行化与密钥忽略规则。

背景：publish.sh 曾先 rm -rf 再 cp，run-decide 还忽略 render 失败；docs 缺失或为空时
会把整站删除提交到 artifacts。这里把「失败关闭」和「关键入口齐全」钉成测试。
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import publish_guard  # noqa: E402
import render  # noqa: E402


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def _write(path, text="x" * 120):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _make_site(root, pages=8):
    docs = os.path.join(root, "docs")
    _write(os.path.join(docs, "index.html"), "<html>home</html>")
    _write(os.path.join(docs, "search.json"), json.dumps([{"t": "x"}]))
    _write(os.path.join(docs, "kb.html"), "<html>kb</html>")
    _write(os.path.join(docs, "en", "index.html"), "<html lang=en>en</html>")
    _write(os.path.join(docs, "scoring-rubric.md"), "# rubric\n" + "规则" * 40)
    made = 3
    while made < pages:
        _write(os.path.join(docs, "page-%d.html" % made), "<html>page</html>")
        made += 1
    return docs


class ValidateSiteTest(unittest.TestCase):
    def test_accepts_complete_site(self):
        with tempfile.TemporaryDirectory() as d:
            docs = _make_site(d)
            report = publish_guard.validate_site(docs, min_pages=8)
            self.assertTrue(report["ok"], report["errors"])
            self.assertEqual(report["pages"], 8)

    def test_rejects_missing_index(self):
        with tempfile.TemporaryDirectory() as d:
            docs = _make_site(d)
            os.remove(os.path.join(docs, "index.html"))
            report = publish_guard.validate_site(docs)
            self.assertFalse(report["ok"])
            self.assertIn("index.html", " ".join(report["errors"]))

    def test_rejects_too_few_pages(self):
        with tempfile.TemporaryDirectory() as d:
            docs = _make_site(d, pages=3)
            report = publish_guard.validate_site(docs, min_pages=8)
            self.assertFalse(report["ok"])
            self.assertIn("低于下限", " ".join(report["errors"]))

    def test_rejects_invalid_search_json(self):
        with tempfile.TemporaryDirectory() as d:
            docs = _make_site(d)
            _write(os.path.join(docs, "search.json"), "not json")
            report = publish_guard.validate_site(docs)
            self.assertFalse(report["ok"])
            self.assertIn("search.json", " ".join(report["errors"]))

    def test_rejects_missing_key_entries(self):
        for rel in ("en/index.html", "kb.html", "scoring-rubric.md"):
            with self.subTest(rel=rel), tempfile.TemporaryDirectory() as d:
                docs = _make_site(d)
                os.remove(os.path.join(docs, rel))
                report = publish_guard.validate_site(docs)
                self.assertFalse(report["ok"])
                self.assertIn(rel, " ".join(report["errors"]))

    def test_rejects_missing_docs_dir(self):
        with tempfile.TemporaryDirectory() as d:
            report = publish_guard.validate_site(os.path.join(d, "docs"))
            self.assertFalse(report["ok"])


class AtomicPublishTest(unittest.TestCase):
    def test_replaces_artifacts_and_leaves_no_temp(self):
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "src")
            art = os.path.join(d, "art")
            _make_site(src)
            _write(os.path.join(src, "out", "digest", "a.md"), "new out")
            _write(os.path.join(src, "scores.jsonl"), '{"memo": "new"}\n')
            _write(os.path.join(art, "docs", "old.html"), "<html>old</html>")
            _write(os.path.join(art, "out", "old.md"), "old out")
            _write(os.path.join(art, "scores.jsonl"), '{"memo": "old"}\n')

            rc, report = publish_guard.publish(src, art)
            self.assertEqual(rc, 0, report["errors"])
            self.assertFalse(os.path.exists(os.path.join(art, "docs", "old.html")))
            self.assertTrue(os.path.exists(os.path.join(art, "docs", "index.html")))
            self.assertTrue(os.path.exists(os.path.join(art, "out", "digest", "a.md")))
            with open(os.path.join(art, "scores.jsonl"), encoding="utf-8") as f:
                self.assertIn("new", f.read())
            leftovers = [n for n in os.listdir(art) if n.startswith(".publish-")]
            self.assertEqual(leftovers, [])

    def test_validation_failure_leaves_artifacts_untouched(self):
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "src")
            art = os.path.join(d, "art")
            _make_site(src)
            os.remove(os.path.join(src, "docs", "index.html"))
            _write(os.path.join(art, "docs", "keep.html"), "<html>keep</html>")

            rc, report = publish_guard.publish(src, art)
            self.assertEqual(rc, 2)
            self.assertFalse(report["ok"])
            self.assertTrue(os.path.exists(os.path.join(art, "docs", "keep.html")))
            leftovers = [n for n in os.listdir(art) if n.startswith(".publish-")]
            self.assertEqual(leftovers, [])

    def test_apply_rolls_back_on_midway_failure(self):
        with tempfile.TemporaryDirectory() as d:
            stage = os.path.join(d, "stage")
            art = os.path.join(d, "art")
            _write(os.path.join(stage, "docs", "new.html"), "new")
            _write(os.path.join(art, "docs", "old.html"), "old")
            with self.assertRaises(OSError):
                publish_guard._apply(stage, art, ["docs", "missing"])
            self.assertTrue(os.path.exists(os.path.join(art, "docs", "old.html")))
            self.assertFalse(os.path.exists(os.path.join(art, "docs", "new.html")))

    def test_recovers_backup_and_cleans_stale_stage(self):
        with tempfile.TemporaryDirectory() as d:
            art = os.path.join(d, "art")
            _write(os.path.join(art, ".publish-backup-docs-123", "index.html"), "old")
            _write(os.path.join(art, ".publish-stage-abc", "docs", "x.html"), "stale")
            publish_guard.recover_leftovers(art)
            self.assertTrue(os.path.exists(os.path.join(art, "docs", "index.html")))
            self.assertFalse(os.path.exists(os.path.join(art, ".publish-stage-abc")))
            self.assertFalse(os.path.exists(os.path.join(art, ".publish-backup-docs-123")))


class ScriptPolicyTest(unittest.TestCase):
    RUN_SCRIPTS = ("run-collect.sh", "run-decide.sh", "run-market-collect.sh",
                   "run-digest.sh", "run-watch.sh", "run-macro-daily.sh",
                   "run-macro-weekly.sh")

    def test_publish_uses_guard_lock_and_explicit_add(self):
        text = _read("publish.sh")
        self.assertIn("publish_guard.py", text)
        self.assertIn("flock", text)
        self.assertIn("push_branch artifacts ours", text)
        self.assertIn("push_branch main", text)
        self.assertNotIn("push_branch main ours", text)
        self.assertNotIn("git add -A", text)
        self.assertIn("git add -f --", text)
        # 发布前不再先删 artifacts/docs，改由闸门 + 原子替换
        self.assertNotIn('rm -rf "$ART/docs"', text)

    def test_every_publish_entry_holds_the_same_lock(self):
        for rel in self.RUN_SCRIPTS:
            with self.subTest(rel=rel):
                text = _read(rel)
                self.assertIn("flock -w", text)
                self.assertIn("GEOINTEL_PUBLISH_LOCK_HELD=1", text)
                self.assertIn(".geointel-publish.lock", text)

    def test_decide_does_not_ignore_render_failure(self):
        text = _read("run-decide.sh")
        self.assertNotIn("render.py >/dev/null 2>&1", text)
        self.assertIn("render_rc", text)
        self.assertIn("skip publish", text)

    def test_gitignore_covers_secrets(self):
        lines = {ln.strip() for ln in _read(".gitignore").splitlines()}
        for rule in (".env", "*.key", "*.pem"):
            self.assertIn(rule, lines)
        self.assertIn(".geointel-publish.lock", lines)

    def test_shell_scripts_parse(self):
        for rel in ("publish.sh",) + self.RUN_SCRIPTS:
            with self.subTest(rel=rel):
                proc = subprocess.run(["bash", "-n", os.path.join(ROOT, rel)],
                                      capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, proc.stderr)


class GeneratedEntryPointsTest(unittest.TestCase):
    def test_build_en_index_writes_language_entry(self):
        with tempfile.TemporaryDirectory() as d:
            old = render.SITE
            render.SITE = d
            try:
                render.build_en_index()
            finally:
                render.SITE = old
            path = os.path.join(d, "en", "index.html")
            self.assertTrue(os.path.exists(path))
            with open(path, encoding="utf-8") as f:
                text = f.read()
            self.assertIn('<html lang="en">', text)
            self.assertIn(render.href("/track-record.html"), text)
            self.assertIn(render.href("/scoring-rubric.md"), text)

    def test_build_scoring_rubric_writes_markdown(self):
        with tempfile.TemporaryDirectory() as d:
            old = render.SITE
            render.SITE = d
            try:
                render.build_scoring_rubric()
            finally:
                render.SITE = old
            with open(os.path.join(d, "scoring-rubric.md"), encoding="utf-8") as f:
                text = f.read()
            self.assertIn("Brier", text)
            self.assertIn("满分 100", text)


if __name__ == "__main__":
    unittest.main()
