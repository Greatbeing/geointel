"""手写 SVG 图表：结构、边界与信息架构。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from unittest import mock  # noqa: E402

import charts  # noqa: E402
import render  # noqa: E402
from render.macro import _md_with_figures  # noqa: E402

GDP = [("越南", 8.0, "2025"), ("柬埔寨", 5.3, "2025"), ("马来西亚", 5.2, "2025"),
       ("印尼", 5.1, "2025"), ("中国内地", 5.0, "2025"), ("泰国", 2.4, "2025"),
       ("缅甸", -2.0, "2025")]
INF = [("缅甸", 8.8), ("老挝", 7.7), ("越南", 3.3), ("日本", 3.2),
       ("中国内地", 0.1), ("泰国", -0.1), ("文莱", -0.3)]
SCATTER = [("越南", 2.1, 6.5, ""), ("老挝", 3.4, 4.8, ""), ("马来西亚", 4.3, 1.6, ""),
           ("菲律宾", 7.3, -3.5, ""), ("柬埔寨", 7.9, -3.7, ""), ("日本", 14.0, 4.9, "")]


class FigureShellTest(unittest.TestCase):
    def test_figure_wraps_with_number_title_source_note(self):
        out = charts.figure("1", "标题", "（百分比）", "<svg></svg>", "World Bank", "注：测试")
        self.assertIn("Figure 1", out)
        self.assertIn("标题", out)
        self.assertIn("（百分比）", out)
        self.assertIn("Source: World Bank", out)
        self.assertIn("注：测试", out)

    def test_empty_svg_renders_nothing(self):
        self.assertEqual(charts.figure("1", "t", "s", "", "src"), "")

    def test_no_note_is_omitted(self):
        out = charts.figure("2", "t", "s", "<svg></svg>", "src")
        self.assertNotIn("fig-note", out)


class HBarTest(unittest.TestCase):
    def test_renders_all_rows(self):
        svg = charts.hbar(GDP, unit="%")
        for label, _v, _s in GDP:
            self.assertIn(label, svg)
        self.assertIn("<rect", svg)
        self.assertIn("</svg>", svg)

    def test_negative_value_drawn_left_of_zero(self):
        svg = charts.hbar(GDP, unit="%")
        # 缅甸 -2 的条形起点应在零轴左侧
        self.assertIn("-2%", svg)

    def test_empty_rows_return_empty(self):
        self.assertEqual(charts.hbar([]), "")
        self.assertEqual(charts.hbar([("x", None, "")]), "")

    def test_highlight_marks_one_bar(self):
        svg = charts.hbar(GDP, highlight="越南")
        self.assertIn("ch-bar hl", svg)

    def test_no_nan_in_output(self):
        self.assertNotIn("nan", charts.hbar(GDP).lower())


class LollipopTest(unittest.TestCase):
    def test_zero_axis_and_both_sides(self):
        svg = charts.lollipop(INF, unit="%")
        self.assertIn("<circle", svg)
        self.assertIn("缅甸", svg)
        self.assertIn("文莱", svg)

    def test_empty_returns_empty(self):
        self.assertEqual(charts.lollipop([]), "")


class ScatterTest(unittest.TestCase):
    def test_requires_three_points(self):
        self.assertEqual(charts.scatter(SCATTER[:2], "x", "y"), "")
        self.assertIn("<circle", charts.scatter(SCATTER, "x", "y"))

    def test_labels_do_not_all_overlap(self):
        svg = charts.scatter(SCATTER, "x", "y")
        # 每个点一个标签
        for label, _x, _y, _s in SCATTER:
            self.assertIn(label, svg)


class LifeChartTest(unittest.TestCase):
    def test_threshold_current_and_prob(self):
        svg = charts.judgment_life({
            "prob": 60, "series": "USDJPY", "op": ">=", "lo": 160,
            "cur": 161.7, "due": "2027-01-20", "thr_text": "160.0", "cur_text": "161.7"})
        self.assertIn("阈值", svg)
        self.assertIn("当前", svg)
        self.assertIn("给定概率", svg)
        self.assertIn("2027-01-20", svg)

    def test_range_op_draws_band(self):
        svg = charts.judgment_life({
            "prob": 55, "series": "USDCNY", "op": "range", "lo": 6.6, "hi": 6.85,
            "cur": 6.70, "due": "2027-03-31", "cur_text": "6.70"})
        self.assertIn("<rect", svg)

    def test_missing_current_returns_empty(self):
        self.assertEqual(charts.judgment_life({"prob": 50, "lo": 160, "cur": None}), "")
        self.assertEqual(charts.judgment_life(None), "")


class MacroPageArchitectureTest(unittest.TestCase):
    """信息架构：长文不再铺在宏观页上（用户 2026-12-22 要求）。"""

    def test_weekly_and_quarterly_bodies_not_inlined(self):
        with open(os.path.join(ROOT, "render", "macro.py"), encoding="utf-8") as f:
            src = f.read()
        i = src.index("def build_amro(")
        end = src.find("\ndef ", i + 10)
        body = src[i:] if end < 0 else src[i:end]
        # 宏观页不应再内嵌周报全文与季报全文（不把面板的返回 HTML 拼进正文）
        self.assertNotIn("+ _macro_weekly_panel()", body)
        self.assertNotIn("+ _quarterly_panel()", body)
        # 但必须调用它们写盘（详情页/归档页依赖；曾因没调用而停在旧版本）
        self.assertIn("_macro_weekly_panel()", body)
        self.assertIn("_quarterly_panel()", body)
        # 也要有深读入口
        self.assertIn("_amro_read_block()", body)
        self.assertIn("_amro_lede_block()", body)
        self.assertIn("_amro_figures()", body)


FAKE_LIB = {"growth": '<figure class="fig"><svg></svg></figure>'}


class FigureExpansionTest(unittest.TestCase):
    def setUp(self):
        # CI 里没有 out/macro/indicators.json，图表库为空 → mock 一份
        self._p = mock.patch.object(render.macro, "_figure_library", lambda: FAKE_LIB)
        self._p.start()
        self.addCleanup(self._p.stop)

    """真实故障：直接插 SVG 会被 md2html 的 html.escape 转义成文本；
    改占位符后 blocks 又传了副本，占位符永不还原。"""

    def test_figure_survives_markdown_escaping(self):
        out = _md_with_figures("## 一、标题\n\n[[FIG:growth]]\n\n图后解读。\n")
        self.assertIn("<figure", out)
        self.assertIn("<svg", out)
        self.assertNotIn("&lt;svg", out, "SVG 不能被转义成文本")
        self.assertNotIn("FIG0", out, "占位符必须被还原")

    def test_unknown_key_leaves_no_residue(self):
        out = _md_with_figures("## 一、t\n\n[[FIG:nope]]\n\n后文。\n")
        self.assertNotIn("[[FIG", out)
        self.assertIn("后文", out)

    def test_plain_markdown_unaffected(self):
        out = _md_with_figures("## 标题\n\n正文 [D1]。\n")
        self.assertIn("<h2", out)
        self.assertNotIn("<figure", out)


class FigureNotSwallowedByListTest(unittest.TestCase):
    def setUp(self):
        self._p = mock.patch.object(render.macro, "_figure_library", lambda: FAKE_LIB)
        self._p.start()
        self.addCleanup(self._p.stop)

    """真实故障：FIG_MARK_RE 的 \\s* 吃掉标记前后空行，占位符与相邻段落合并，
    被 md2html「连续多行 → <ul class="items">」规则吞成 <li>，图上多了「–」。"""

    def test_figure_is_block_level_not_list_item(self):
        out = _md_with_figures("段落一。\n\n[[FIG:growth]]\n\n段落二。\n")
        self.assertIn("<figure", out)
        self.assertNotIn("<li><figure", out)
        self.assertNotIn("<p><figure", out)

    def test_surrounding_paragraphs_stay_separate(self):
        out = _md_with_figures("段落一。\n\n[[FIG:growth]]\n\n段落二。\n")
        self.assertIn("<p>段落一。</p>", out)
        self.assertIn("<p>段落二。</p>", out)


class ChartColorTest(unittest.TestCase):
    """图表色彩：每个经济体一种固定颜色，跨图一致。"""

    NAMES = {"VN": "越南", "KH": "柬埔寨", "ID": "印尼", "LA": "老挝", "MY": "马来西亚",
             "MM": "缅甸", "PH": "菲律宾", "SG": "新加坡", "TH": "泰国", "CN": "中国内地",
             "HK": "中国香港", "JP": "日本", "KR": "韩国", "BN": "文莱"}

    def test_every_economy_has_a_unique_color(self):
        cols = list(charts.ECONOMY_COLOR.values())
        self.assertEqual(len(cols), 14)
        self.assertEqual(len(set(cols)), 14, "每个经济体颜色必须唯一")
        self.assertEqual(set(charts.ECONOMY_COLOR), set(charts.ECONOMY_ORDER))

    def test_colors_by_label_maps_names_to_their_economy_color(self):
        m = charts.colors_by_label(self.NAMES)
        self.assertEqual(m["越南"], charts.ECONOMY_COLOR["VN"])
        self.assertEqual(m["缅甸"], charts.ECONOMY_COLOR["MM"])
        self.assertEqual(len(m), 14)

    def test_hbar_colors_follow_economy_not_value(self):
        m = charts.colors_by_label(self.NAMES)
        svg = charts.hbar(GDP, colors=m)
        self.assertIn('style="fill:var(--e1)"', svg)  # 越南
        self.assertIn('style="fill:var(--e6)"', svg)  # 缅甸

    def test_same_economy_same_color_in_every_chart(self):
        m = charts.colors_by_label(self.NAMES)
        h = charts.hbar(GDP, colors=m)
        l = charts.lollipop(INF, colors=m)
        s = charts.scatter(SCATTER, "x", "y", colors=m)
        for svg in (h, l, s):
            self.assertIn("var(--e1)", svg, "越南在每张图里都应是同一个颜色")

    def test_figure_renders_legend(self):
        leg = charts.economy_legend(self.NAMES)
        self.assertEqual(len(leg), 14)
        out = charts.figure("1", "t", "s", "<svg></svg>", "src", legend_items=leg)
        self.assertIn("fig-legend", out)
        self.assertIn("越南", out)
        self.assertIn("var(--e1)", out)

    def test_no_legend_attr_no_html(self):
        out = charts.figure("1", "t", "s", "<svg></svg>", "src")
        self.assertNotIn("fig-legend", out)


class LayoutRegressionTest(unittest.TestCase):
    """2026-12-27 版面修正：组件段落缩进泄漏 + 手机 KPI 三列 + 图表滚动容器。"""

    def test_figure_has_plot_wrapper(self):
        out = charts.figure("1", "t", "s", "<svg></svg>", "src")
        self.assertIn('class="fig-plot"', out)

    def test_css_overrides_body_p_indent_for_components(self):
        import site_style
        css = site_style.CSS
        self.assertIn(".body p.am-deck", css)
        self.assertIn(".body p.am-kicker", css)
        self.assertIn(".body p.fig-src", css)
        self.assertIn("text-indent:0", css.split(".body p.am-deck")[1][:200])

    def test_mobile_kpi_three_columns_and_fig_plot_scroll(self):
        import site_style
        css = site_style.CSS
        self.assertIn("grid-template-columns:repeat(3,minmax(0,1fr))", css)
        self.assertIn(".fig-plot{overflow-x:auto", css)


if __name__ == "__main__":
    unittest.main()
