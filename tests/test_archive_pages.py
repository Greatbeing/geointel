"""历史归档：digest / decisions / macro-weekly。

这三块在 v1 就存在，共 84 个线上页面；v2 重构时**完全没有实现**。
没有一条测试能发现"少了一整个维度"——覆盖率不会掉，因为代码根本不存在。
所以这里既测渲染，也测"文件都在"。
"""

from __future__ import annotations

from pathlib import Path

from geointel.render.archive_pages import (
    KINDS,
    ArchivePage,
    archive_index,
    archive_page,
    load_archives,
    parse_frontmatter,
)

DIGEST_MD = """---
date: 2026-11-10
generated_at: 2026-11-10T23:34:06Z
items_selected: 70
sources_ok: 35/36
---

## 今日要点

1. 第一条 **要点**。
2. 第二条。
"""

DECISION_MD = """---
question: 未来 90 天美联储加息的概率与应对
generated_at: 2026-11-11T10:17:16Z
horizon_days: 90
items_used: 37
---

## 问题与边界

正文。
"""


def test_parse_frontmatter():
    meta, body = parse_frontmatter(DIGEST_MD)
    assert meta["date"] == "2026-11-10"
    assert meta["items_selected"] == "70"
    assert body.lstrip().startswith("## 今日要点")


def test_parse_frontmatter_without_header():
    meta, body = parse_frontmatter("# 没有 frontmatter\n")
    assert meta == {}
    assert body.startswith("#")


def test_digest_title_uses_chinese_date():
    page = ArchivePage(slug="2026-11-10", kind="digest", title="", body_html="")
    from geointel.render.archive_pages import _title_for

    assert _title_for("digest", page.slug, {}) == "2026 年 11 月 10 日"


def test_decision_title_prefers_question():
    from geointel.render.archive_pages import _title_for

    meta = {"question": "未来 90 天美联储加息的概率与应对"}
    assert _title_for("decisions", "2026-11-11-fed-hike-90d", meta).startswith("未来 90 天")


def test_load_archives_sorts_newest_first(tmp_path: Path):
    d = tmp_path / "digest"
    d.mkdir()
    for day in ("2026-11-10", "2026-11-12", "2026-11-11"):
        (d / f"{day}.md").write_text(DIGEST_MD.replace("2026-11-10", day), encoding="utf-8")
    got = load_archives(tmp_path)
    assert [p.slug for p in got["digest"]] == ["2026-11-12", "2026-11-11", "2026-11-10"]


def test_load_archives_skips_empty_kinds(tmp_path: Path):
    (tmp_path / "decisions").mkdir()
    (tmp_path / "decisions" / "x.md").write_text(DECISION_MD, encoding="utf-8")
    got = load_archives(tmp_path)
    assert "digest" not in got
    assert got["decisions"][0].kind == "decisions"


def test_markdown_is_rendered_not_escaped(tmp_path: Path):
    d = tmp_path / "digest"
    d.mkdir()
    (d / "2026-11-10.md").write_text(DIGEST_MD, encoding="utf-8")
    page = load_archives(tmp_path)["digest"][0]
    assert "<strong>" in page.body_html or "<b>" in page.body_html
    assert "**要点**" not in page.body_html, "Markdown 没被渲染"


def test_archive_page_shows_meta_line():
    page = ArchivePage(
        slug="2026-11-11-fed-hike-90d",
        kind="decisions",
        title="t",
        body_html="<p>b</p>",
        meta={"horizon_days": "90", "items_used": "37"},
    )
    html = archive_page(page)
    assert "视界 90 天" in html
    assert "基于 37 条材料" in html


def test_index_links_are_relative():
    """归档目录页在子目录里，链接必须是相对文件名，不能是 /digest/x.html。"""
    pages = [ArchivePage(slug="2026-11-10", kind="digest", title="", body_html="")]
    html = archive_index("digest", pages)
    assert 'href="2026-11-10.html"' in html
    assert "/digest/" not in html


def test_all_three_kinds_are_known():
    assert set(KINDS) == {"digest", "decisions", "macro-weekly"}


def test_ops_lines_are_stripped(tmp_path: Path):
    """运维行不该出现在页面上（源状态、抓取条数这些）。"""
    d = tmp_path / "digest"
    d.mkdir()
    (d / "2026-11-10.md").write_text(
        DIGEST_MD.replace("## 今日要点", "源状态：35/36\n## 今日要点"), encoding="utf-8"
    )
    page = load_archives(tmp_path)["digest"][0]
    assert "源状态" not in page.body_html


def test_machine_json_block_is_stripped(tmp_path: Path):
    """备忘正文里的机读 JSON 必须剥掉。

    漏掉这步的后果是整块机器配置被原样印在页面上——真实数据上亲眼见过。
    """
    d = tmp_path / "decisions"
    d.mkdir()
    (d / "2026-11-11-x.md").write_text(
        DECISION_MD + '\n```json\n{"scenarios": [{"name": "加息", "prob": 50}]}\n```\n',
        encoding="utf-8",
    )
    page = load_archives(tmp_path)["decisions"][0]
    assert '"scenarios"' not in page.body_html
    assert "scenarios" not in page.body_html


def test_ordinary_code_block_survives(tmp_path: Path):
    """剥掉的只是以 { 或 [ 开头的块，普通代码块要留着（备忘里常有公式/命令）。"""
    d = tmp_path / "decisions"
    d.mkdir()
    (d / "2026-11-11-x.md").write_text(
        DECISION_MD + "\n```bash\npython3 run.py --dry-run\n```\n", encoding="utf-8"
    )
    page = load_archives(tmp_path)["decisions"][0]
    assert "python3 run.py" in page.body_html


def test_lede_h1_is_stripped_match_masthead(tmp_path: Path):
    """正文开头的一级标题要去掉——页头已经显示同一句话。

    v1 的注释：「刊头已经承担了这些信息」。不去掉的后果是标题印两遍，
    真实数据上亲眼见到。
    """
    from geointel.render.archive_pages import strip_lede

    body = "\n# 未来 90 天美联储加息的概率与应对\n\n## 1. 问题与边界\n正文\n"
    assert strip_lede(body).lstrip().startswith("## 1.")


def test_lede_keeps_heading_when_not_at_start(tmp_path: Path):
    from geointel.render.archive_pages import strip_lede

    body = "\n前言一句\n\n# 小标题\n"
    assert "# 小标题" in strip_lede(body)


def test_digest_page_has_single_h1(tmp_path: Path):
    """整页只能有一个 h1：正文里的那个必须已被剥掉。"""
    d = tmp_path / "digest"
    d.mkdir()
    (d / "2026-11-10.md").write_text(
        DIGEST_MD.replace("## 今日要点", "# 2026 年 11 月 10 日\n\n## 今日要点"), encoding="utf-8"
    )
    page = load_archives(tmp_path)["digest"][0]
    assert "<h1" not in page.body_html
