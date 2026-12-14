"""知识库参考层：术语 / 主题框架。

这一层的特殊之处在于**数据可能根本不在**——线上 219 个词条是外部导入的，
仓库、CI、沙箱都没有。所以测试的重点不是「渲染好看」，而是：

- 没有数据时，不许把已有页面弄丢（v1 曾因此清空 245 个词条页）
- 有数据时，路径必须和线上一致（kb/<slug>.html）
- 索引页与详情页的链接前缀不同，混了就是全站死链
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from geointel.render.kb_refs import KbRef, load_refs, ref_page, ref_search_entries, refs_index

SCHEMA = """
CREATE TABLE kb_refs (
  slug TEXT PRIMARY KEY, layer TEXT NOT NULL, kind TEXT, title_zh TEXT NOT NULL,
  title_en TEXT NOT NULL DEFAULT '', abbr TEXT NOT NULL DEFAULT '',
  definition TEXT NOT NULL DEFAULT '', formula TEXT NOT NULL DEFAULT '',
  why TEXT NOT NULL DEFAULT '', caveat TEXT NOT NULL DEFAULT '',
  related TEXT NOT NULL DEFAULT '[]', importance TEXT NOT NULL DEFAULT '',
  path TEXT NOT NULL DEFAULT '', updated TEXT NOT NULL
);
CREATE TABLE kb_plain (slug TEXT PRIMARY KEY, plain TEXT NOT NULL);
"""

ROWS = [
    (
        "t-delta",
        "term",
        "derivatives",
        "德尔塔",
        "Delta",
        "Δ",
        "期权价格对标的价格的一阶导数。",
        "\\Delta",
        "对冲比率。",
        "当成常数。",
        '["t-gamma"]',
    ),
    (
        "t-gamma",
        "term",
        "derivatives",
        "伽马",
        "Gamma",
        "Γ",
        "德尔塔的变化率。",
        "",
        "二阶风险。",
        "",
        "[]",
    ),
    ("e-finance", "theme", "金融", "金融学框架", "", "", "章节结构。", "", "", '["第 1 章"]', "[]"),
]


def _db(tmp_path: Path, rows=ROWS) -> Path:
    db = tmp_path / "refs.db"
    con = sqlite3.connect(db)
    con.executescript(SCHEMA)
    for r in rows:
        con.execute(
            "INSERT INTO kb_refs (slug,layer,kind,title_zh,title_en,abbr,definition,formula,"
            "why,caveat,related,updated) VALUES (?,?,?,?,?,?,?,?,?,?,?,'2026-12-01')",
            r,
        )
    con.execute("INSERT INTO kb_plain VALUES ('t-delta','跟涨比例。')")
    con.commit()
    con.close()
    return db


def test_missing_table_returns_empty(tmp_path: Path):
    """表不存在是正常情况（这个库没导入过参考层），不能抛异常。"""
    db = tmp_path / "plain.db"
    sqlite3.connect(db).close()
    assert load_refs(db) == []


def test_missing_file_returns_empty(tmp_path: Path):
    assert load_refs(tmp_path / "nope.db") == []


def test_empty_table_returns_empty(tmp_path: Path):
    assert load_refs(_db(tmp_path, rows=[])) == []


def test_loads_both_layers(tmp_path: Path):
    refs = load_refs(_db(tmp_path))
    assert len(refs) == 3
    assert {r.layer for r in refs} == {"term", "theme"}
    delta = next(r for r in refs if r.slug == "t-delta")
    assert delta.title_zh == "德尔塔"
    assert delta.related == ["t-gamma"]
    assert delta.plain == "跟涨比例。"


def test_plain_survives_missing_table(tmp_path: Path):
    """kb_plain 表可以不存在，不能因此丢掉整个参考层。"""
    db = tmp_path / "refs.db"
    con = sqlite3.connect(db)
    con.executescript(SCHEMA.replace("CREATE TABLE kb_plain", "CREATE TABLE IF NOT EXISTS _unused"))
    con.execute(
        "INSERT INTO kb_refs (slug,layer,kind,title_zh,updated)"
        " VALUES ('x','term','k','X','2026-01-01')"
    )
    con.commit()
    con.close()
    assert len(load_refs(db)) == 1


def test_term_page_sections():
    ref = KbRef(
        slug="t-delta",
        layer="term",
        kind="derivatives",
        title_zh="德尔塔",
        title_en="Delta",
        abbr="Δ",
        definition="定义",
        formula="\\Delta",
        why="重要",
        caveat="误区",
        related=[],
        plain="白话",
    )
    html = ref_page(ref, {})
    for section in ("大白话", "定义", "公式", "为什么重要", "常见误区"):
        assert section in html


def test_theme_page_renders_sections():
    ref = KbRef(
        slug="e-finance",
        layer="theme",
        kind="金融",
        title_zh="金融学",
        caveat='["第 1 章","第 2 章"]',
        related=[],
    )
    html = ref_page(ref, {})
    assert "第 1 章" in html and "<ol>" in html


def test_index_links_carry_kb_prefix():
    """索引页拼在根目录的 kb.html 里，链接必须带 kb/ 前缀。"""
    refs = [KbRef(slug="t-delta", layer="term", kind="derivatives", title_zh="德尔塔")]
    html = refs_index(refs)
    assert 'href="kb/t-delta.html"' in html
    assert 'href="t-delta.html"' not in html


def test_detail_page_links_are_siblings():
    """详情页在 kb/ 目录内，相关词条是同级互链，不能带前缀。"""
    ref = KbRef(
        slug="t-delta",
        layer="term",
        kind="derivatives",
        title_zh="德尔塔",
        related=["t-gamma"],
    )
    html = ref_page(ref, {"t-gamma": "伽马"})
    assert 'href="t-gamma.html"' in html
    assert 'href="kb/t-gamma.html"' not in html


def test_unknown_related_is_dropped():
    """related 指向不存在的词条时不要渲染成死链。"""
    ref = KbRef(slug="a", layer="term", kind="k", title_zh="A", related=["ghost"])
    assert "ghost" not in ref_page(ref, {})


def test_search_entries_use_subdir_url():
    refs = [KbRef(slug="t-delta", layer="term", kind="k", title_zh="德尔塔", definition="d")]
    e = ref_search_entries(refs)[0]
    assert e["url"] == "kb/t-delta.html"
    assert e["kicker"] == "知识库"


@pytest.mark.parametrize("slug", ["t-delta", "e-finance"])
def test_slug_with_hyphen_survives(slug):
    refs = [KbRef(slug=slug, layer="term", kind="k", title_zh="T")]
    assert f'href="kb/{slug}.html"' in refs_index(refs)
