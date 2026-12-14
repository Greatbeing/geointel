"""版式金样：锁住从 v1 移植过来的编辑式排版。

为什么需要这个文件：v2 重写时曾把 v1 的编辑式版式（衬线大标题、1120px 版心、
双线刊头、等宽小字标签）换成了 760px 的通用文档模板 + 卡片网格，页面上
每个类名都"有样式"但整体观感完全不同，测试也照样全绿。所以这里直接断言
样式表中的关键量值和页面骨架，而不是只断言"渲染成功"。
"""

from __future__ import annotations

import re

import pytest

from geointel.render.style import CSS
from geointel.render.templates import render_page


@pytest.fixture(scope="module")
def page() -> str:
    return render_page(
        "2026 年 12 月 14 日 简报", "全球宏观与地缘情报，框架先行，判断留痕。", "<p>正文</p>"
    )


class TestV1DesignTokens:
    """v1 CSS 的关键量值，改了就等于换版式。"""

    @pytest.mark.parametrize(
        "snippet",
        [
            "--paper:#f6f3ec",  # 米白纸色
            "--accent:#9b2c1f",  # 砖红强调色
            "max-width:1120px",  # 版心
            "clamp(32px,5.4vw,48px)",  # h1.dateline 字号
            "text-indent:2em",  # 正文首行缩进
            "text-align:justify",  # 两端对齐
            "decimal-leading-zero",  # 有序列表等宽序号
            "grid-template-columns:96pxminmax(0,1fr)",  # index-list 两栏
        ],
    )
    def test_token_present(self, snippet):
        assert snippet in CSS.replace(" ", "")

    def test_dark_mode_present(self):
        assert "prefers-color-scheme" in CSS
        assert "--paper:#151513" in CSS.replace(" ", "")  # 深色纸色

    def test_double_rule_masthead(self):
        # 双线刊头：5px 高的块，上 1.5px 实线 + 下 0.5px 细线
        assert re.search(r"\.masthead::after\{[^}]*height:5px", CSS.replace(" ", ""))


class TestPageSkeleton:
    def test_v1_header_structure(self, page):
        for name in (
            "top",
            "brand",
            "wrap",
            "masthead",
            "kicker",
            "dateline",
            "tagline",
            "colophon",
        ):
            assert f'class="{name}"' in page, name

    def test_chinese_language_declared(self, page):
        assert 'lang="zh-Hans"' in page

    def test_six_nav_items_and_footer_links(self, page):
        nav = page.split("<nav>")[1].split("</nav>")[0]
        assert len(re.findall(r"<a [^>]*>", nav)) == 6
        # 运维类页面不占顶栏，只在页脚
        assert "forecasts.html" not in nav
        assert "kb.html" not in nav
        footer = page.split('class="colophon"')[1]
        assert "about.html" in footer and "kb.html" in footer

    def test_no_page_level_h1_duplicate(self):
        # 标题必须由 masthead 输出且只有一个 h1
        html = render_page("标题", "kicker", "<h2>小节</h2>")
        assert html.count("<h1") == 1

    def test_current_page_marked(self):
        html = render_page("标题", "kicker", "", current="search.html")
        assert 'aria-current="page"' in html


class TestNoUnstyledClassLeak:
    """页面里用到的类名必须在样式表里存在。

    这条曾经被违反过：页面函数自造了 .t/.meta/.s/.card 这些类，而 CSS 是从
    v1 搬来的、根本没有它们，结果标题套上了正文 h3 的等宽红标签样式。
    在浏览器里看起来就是"排版突然崩了"，但纯字符串测试完全发现不了。
    """

    def test_classes_are_defined(self):
        from geointel.render import pages, review_pages

        defined = set(re.findall(r"\.([a-zA-Z][\w-]*)", CSS))
        extra = {"index-list", "caliber", "mat-n", "mat-empty", "pct-cell", "num"}
        html = pages.home("2026-12-14", [], []) + review_pages.review_page([])
        used = {c for m in re.findall(r'class="([^"]+)"', html) for c in m.split()}
        assert not (used - defined - extra), sorted(used - defined - extra)
