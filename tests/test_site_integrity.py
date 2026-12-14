"""站点完整性：静态链接不坏、关键入口齐全、导航一致。CI 上防回归。

站点目录优先取 GEOINTEL_SITE_DIR（CI 用固定 fixtures 现场重渲染后注入），
其次仓库 docs/，都没有时按同一批 fixtures 现场生成，不再因为 docs 缺失而 skip。
"""
import json, os, re, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import site_fixture  # noqa: E402

DOCS = site_fixture.site_dir()
PREFIX = "/geointel/"
KEY_ENTRIES = ("index.html", "macro.html", "decisions.html", "track-record.html",
               "kb.html", "en/index.html", "scoring-rubric.md", "search.json")
NAV_PAGES = ("index.html", "macro.html", "decisions.html", "alerts.html",
             "track-record.html", "calibration.html", "methodology.html",
             "pillars.html", "kb.html", "search.html")


def broken_links(docs=DOCS):
    bad = []
    for dp, _, fs in os.walk(docs):
        for f in fs:
            if not f.endswith(".html"):
                continue
            p = os.path.join(dp, f)
            with open(p, encoding="utf-8") as fh:
                h = fh.read()
            h = re.sub(r"<script\b.*?</script>", "", h, flags=re.S)  # JS 模板不算
            for u in re.findall(r'(?:href|src)="([^"#?]+)', h):
                if re.match(r"^[a-z]+:", u) or "+" in u or "{" in u:
                    continue
                if u.startswith(PREFIX):
                    t = os.path.join(docs, u[len(PREFIX):])
                elif u.startswith("/"):
                    t = os.path.join(docs, u[1:])
                else:
                    t = os.path.normpath(os.path.join(dp, u))
                if u.endswith("/"):
                    t = os.path.join(t, "index.html")
                if not os.path.exists(t):
                    bad.append((os.path.relpath(p, docs), u))
    return bad


def _nav(docs, rel):
    try:
        with open(os.path.join(docs, rel), encoding="utf-8") as f:
            h = f.read()
    except OSError:
        return None
    m = re.search(r"<nav>(.*?)</nav>", h, flags=re.S)
    if not m:
        return None
    return re.sub(r'\s*aria-current="page"', "", m.group(1)).strip()


class SiteLinks(unittest.TestCase):
    def test_no_broken_internal_links(self):
        bad = broken_links()
        self.assertEqual(bad, [], "broken links: %r" % bad[:10])

    def test_key_entry_points_exist(self):
        for rel in KEY_ENTRIES:
            with self.subTest(rel=rel):
                self.assertTrue(os.path.exists(os.path.join(DOCS, rel)), rel)

    def test_page_count_floor(self):
        n = sum(1 for dp, _, fs in os.walk(DOCS)
                for f in fs if f.endswith(".html"))
        self.assertGreaterEqual(n, 8, "%s 只有 %d 个页面" % (DOCS, n))

    def test_nav_is_consistent_across_pages(self):
        navs = {rel: _nav(DOCS, rel) for rel in NAV_PAGES}
        missing = [rel for rel, nav in navs.items() if nav is None]
        self.assertEqual(missing, [], "缺少导航或页面：%r" % missing)
        distinct = set(navs.values())
        self.assertEqual(len(distinct), 1, "导航变体：%r" % distinct)


class KbRefsIntegrity(unittest.TestCase):
    def setUp(self):
        import tempfile, store, kb_refs
        self.tmp = tempfile.TemporaryDirectory()
        self._old = store.DB
        store.DB = os.path.join(self.tmp.name, "intel.db")
        self.kr = kb_refs
        self.con = kb_refs.connect()
        now = "2026-01-01T00:00:00Z"
        rows = [("t-finance-npv", "term", "valuation", "core"),
                ("t-finance-irr", "term", "valuation", "supporting"),
                ("t-macro-gdp", "term", "macro", "core"),
                ("e-finance", "theme", "金融学", "core"),
                ("e-economics", "theme", "经济学", "core")]
        with self.con:
            for slug, layer, kind, imp in rows:
                self.con.execute(
                    "INSERT INTO kb_refs(slug,layer,kind,title_zh,title_en,abbr,definition,"
                    "formula,why,caveat,related,importance,path,updated)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (slug, layer, kind, slug, "", "", "d", "", "w", "", "[]", imp, "", now))

    def tearDown(self):
        import store
        self.con.close()
        store.DB = self._old
        self.tmp.cleanup()

    def _rel(self, slug):
        return json.loads(self.con.execute(
            "SELECT related FROM kb_refs WHERE slug=?", (slug,)).fetchone()[0])

    def test_link_themes(self):
        self.assertEqual(self.kr.link_themes(self.con), 2)
        self.assertEqual(self._rel("e-finance"), ["t-finance-npv", "t-finance-irr"])
        self.assertIn("t-macro-gdp", self._rel("e-economics"))

    def test_no_dangling_related(self):
        self.kr.link_themes(self.con)
        slugs = {r[0] for r in self.con.execute("SELECT slug FROM kb_refs")}
        for slug, rel in self.con.execute("SELECT slug, related FROM kb_refs"):
            for t in json.loads(rel):
                self.assertIn(t, slugs, (slug, t))


if __name__ == "__main__":
    unittest.main()
