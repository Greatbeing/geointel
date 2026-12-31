#!/usr/bin/env python3
"""charts.py — 手写内联 SVG 图表（零依赖、零外部资源、无 JS）。

为什么手写 SVG 而不是用图表库：站点 CSP 是 `default-src 'none'`，CSS 全部内联，
不发任何外部请求。引 Chart.js/D3 要么破 CSP，要么多一份 300KB 的 vendor。
手写 SVG 反而能做到「图比库更贴版式」——字号、发丝线、留白与正文同一套度量。

每张图遵循 AREO 的 Figure 规范：编号 + 副标题（含单位）+ Source + Note。
所有函数返回 SVG 字符串；数据不足返回 ""（调用方负责不渲染空图）。
"""
import html
import math

# 与 site_style 同一套度量（墨色 / 发丝线 / 强调色）
INK = "var(--ink)"
INK2 = "var(--ink-2)"
INK3 = "var(--ink-3)"
RULE = "var(--rule)"
RULE2 = "var(--rule-2)"
ACCENT = "var(--accent)"
MONO = "var(--mono)"
SERIF = "var(--serif)"

# 语义色板（CSS 变量在 site_style :root / 深色模式里各有一套取值）
C1 = "var(--c1)"   # 深青：强 / 安全
C2 = "var(--c2)"   # 赭：中
C3 = "var(--c3)"   # 蓝：中高
C4 = "var(--c4)"   # 紫红：提示
C5 = "var(--c5)"   # 橄榄
C6 = "var(--c6)"   # 沙灰：弱


# 每个经济体一个固定颜色，跨图一致（增长 / 通胀 / 散点 都是同色）。
# 顺序是固定展示顺序，不随数据排序变化；颜色只表示「是谁」，不表示数值高低。
ECONOMY_COLOR = {
    "VN": "var(--e1)", "KH": "var(--e2)", "ID": "var(--e3)", "LA": "var(--e4)",
    "MY": "var(--e5)", "MM": "var(--e6)", "PH": "var(--e7)", "SG": "var(--e8)",
    "TH": "var(--e9)", "CN": "var(--e10)", "HK": "var(--e11)", "JP": "var(--e12)",
    "KR": "var(--e13)", "BN": "var(--e14)",
}
ECONOMY_ORDER = ["VN", "KH", "ID", "LA", "MY", "MM", "PH", "SG",
                 "TH", "CN", "HK", "JP", "KR", "BN"]


def economy_legend(names=None):
    """图例：[(color, 经济体名)]，按固定顺序（VN, KH, ID …）。"""
    names = names or {}
    return [(ECONOMY_COLOR[c], names.get(c, c)) for c in ECONOMY_ORDER
            if c in ECONOMY_COLOR]


def colors_by_label(names):
    """code→label 的 names 反查成 label→color，供 hbar/lollipop/scatter 用。"""
    return {label: ECONOMY_COLOR[code] for code, label in (names or {}).items()
            if code in ECONOMY_COLOR}


def legend(items):
    """图例 HTML：items = [(color, label)]。"""
    if not items:
        return ""
    lis = "".join('<li><i style="background:%s"></i>%s</li>' % (_e(col), _e(lab))
                  for col, lab in items if col and lab)
    return '<ul class="fig-legend">%s</ul>' % lis


def _e(s):
    return html.escape(str(s if s is not None else ""))


def figure(number, title, subtitle, svg, source, note="", legend_items=None):
    """图的外壳：编号 + 标题 + 副标题 + SVG + 图例 + Source/Note。"""
    if not svg:
        return ""
    note_html = ('<p class="fig-note">%s</p>' % _e(note)) if note else ""
    leg_html = legend(legend_items) if legend_items else ""
    return (
        '<figure class="fig">'
        '<figcaption class="fig-cap">'
        '<span class="fig-n">Figure %s</span>'
        '<span class="fig-t">%s</span>'
        '<span class="fig-s">%s</span>'
        '</figcaption>'
        '<div class="fig-plot">%s</div>%s'
        '<p class="fig-src">Source: %s</p>%s'
        '</figure>' % (_e(number), _e(title), _e(subtitle), svg, leg_html,
                       _e(source), note_html))


def _nice_max(v, steps=(5, 10, 20, 25, 50, 100)):
    """把最大值向上取整到好看的刻度。"""
    if v <= 0:
        return 1.0
    for s in steps:
        if v <= s:
            return float(s)
    mag = 10 ** math.floor(math.log10(v))
    return math.ceil(v / mag) * mag


def hbar(rows, unit="%", width=680, row_h=26, label_w=104, value_w=52, zero_mid=False,
         highlight=None, colors=None, aria="条形图"):
    """横向条形图。rows: [(label, value, sub)]，value 可为负。

    用 rect + text，不用 transform；负值向左画。zero_mid=True 时零轴居中。
    """
    rows = [(l, v, s) for l, v, s in (rows or []) if isinstance(v, (int, float))]
    if not rows:
        return ""
    n = len(rows)
    height = n * row_h + 26
    plot_w = width - label_w - value_w
    vals = [v for _l, v, _s in rows]
    if zero_mid:
        m = _nice_max(max(abs(min(vals)), abs(max(vals))))
        lo, hi = -m, m
    else:
        lo, hi = min(0.0, min(vals)), _nice_max(max(vals))
        if hi == lo:
            hi = lo + 1
    span = hi - lo or 1.0

    def x(v):
        return label_w + (v - lo) / span * plot_w

    out = ['<svg class="chart" viewBox="0 0 %d %d" role="img" '
           'aria-label="%s" preserveAspectRatio="xMidYMid meet">'
           % (width, height, _e(aria))]
    # 有负值时零轴左移，给负条留出空间（否则负条会压到左侧标签上）
    if lo < 0:
        neg_w = (0 - lo) / span * plot_w
        if neg_w > label_w * 0.5:
            out.append('<rect x="0" y="0" width="%d" height="%d" fill="none"/>'
                       % (width, height))
    # 零轴 / 基线
    x0 = x(0)
    out.append('<line x1="%.1f" y1="8" x2="%.1f" y2="%d" stroke="%s" stroke-width="1"/>'
               % (x0, x0, height - 18, RULE2))
    # 网格（4 格）
    for k in range(1, 5):
        gv = lo + span * k / 4
        gx = x(gv)
        out.append('<line x1="%.1f" y1="8" x2="%.1f" y2="%d" stroke="%s" '
                   'stroke-width="0.5" stroke-dasharray="2 3"/>'
                   % (gx, gx, height - 18, RULE))
        out.append('<text x="%.1f" y="%d" class="ch-tick" text-anchor="middle">%s</text>'
                   % (gx, height - 4, _e("%g" % round(gv, 1))))
    for i, (label, v, sub) in enumerate(rows):
        y = 12 + i * row_h
        bw = abs(x(v) - x0)
        bx = min(x0, x(v))
        cls = "ch-bar hl" if highlight and label == highlight else "ch-bar"
        col = (colors or {}).get(label) if isinstance(colors, dict) else (
            colors[i] if colors else None)
        fill = ' style="fill:%s"' % col if col else ""
        out.append('<rect class="%s"%s x="%.1f" y="%.1f" width="%.1f" height="%d" '
                   'rx="1.5"/>' % (cls, fill, bx, y, max(bw, 1.2), row_h - 12))
        out.append('<text x="%d" y="%.1f" class="ch-label" text-anchor="end">%s</text>'
                   % (label_w - 10, y + row_h - 15, _e(label)))
        if sub:
            out.append('<text x="%d" y="%.1f" class="ch-sub" text-anchor="end">%s</text>'
                       % (label_w - 10, y + row_h - 4, _e(sub)))
        # 负值时数值放在条形右端（靠近零轴一侧），不会压到左侧名称
        tx = x(v) + 6 if v >= 0 else x(v) + bw + 6
        anchor = "start"
        out.append('<text x="%.1f" y="%.1f" class="ch-val" text-anchor="%s">%s%s</text>'
                   % (tx, y + row_h - 15, anchor, _e("%g" % round(v, 1)), _e(unit)))
    out.append("</svg>")
    return "".join(out)


def lollipop(rows, unit="%", width=680, row_h=25, label_w=104, value_w=48,
             colors=None, aria="点线图"):
    """点线图（棒棒糖）：适合看「围绕零轴的正负分布」，比条形更轻。

    通胀双峰用它：零轴居中，正负一眼可见。
    """
    rows = [(l, v) for l, v in (rows or []) if isinstance(v, (int, float))]
    if not rows:
        return ""
    n = len(rows)
    height = n * row_h + 26
    plot_w = width - label_w - value_w
    vals = [v for _l, v in rows]
    m = _nice_max(max(abs(min(vals)), abs(max(vals))) * 1.05)
    lo, hi = -m, m

    def x(v):
        return label_w + (v - lo) / (hi - lo) * plot_w

    out = ['<svg class="chart" viewBox="0 0 %d %d" role="img" aria-label="%s" '
           'preserveAspectRatio="xMidYMid meet">' % (width, height, _e(aria))]
    x0 = x(0)
    for k in range(1, 4):
        for gv in (lo + (hi - lo) * k / 4, hi - (hi - lo) * k / 4):
            gx = x(gv)
            out.append('<line x1="%.1f" y1="6" x2="%.1f" y2="%d" stroke="%s" '
                       'stroke-width="0.5" stroke-dasharray="2 3"/>' % (gx, gx, height - 18, RULE))
    out.append('<line x1="%.1f" y1="6" x2="%.1f" y2="%d" stroke="%s" stroke-width="1"/>'
               % (x0, x0, height - 18, RULE2))
    for i, (label, v) in enumerate(rows):
        y = 12 + i * row_h + (row_h - 10) / 2
        cx = x(v)
        col = ((colors or {}).get(label) if isinstance(colors, dict) else None) or (
            ACCENT if v < 0 else INK)
        out.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" '
                   'stroke-width="1" opacity="0.45"/>' % (x0, y, cx, y, col))
        out.append('<circle cx="%.1f" cy="%.1f" r="3.2" fill="%s"/>' % (cx, y, col))
        out.append('<text x="%d" y="%.1f" class="ch-label" text-anchor="end">%s</text>'
                   % (label_w - 10, y + 4, _e(label)))
        out.append('<text x="%.1f" y="%.1f" class="ch-val" text-anchor="%s">%s%s</text>'
                   % (cx + (7 if v >= 0 else -7), y + 4,
                      "start" if v >= 0 else "end", _e("%g" % round(v, 1)), _e(unit)))
    for gv in (lo, 0, hi):
        out.append('<text x="%.1f" y="%d" class="ch-tick" text-anchor="middle">%s</text>'
                   % (x(gv), height - 4, _e("%g" % round(gv, 1))))
    out.append("</svg>")
    return "".join(out)


def scatter(rows, x_label, y_label, width=680, height=340, x_unit="", y_unit="",
            colors=None, aria="散点图"):
    """散点图：rows: [(label, x, y, sub)]。用于「两个维度看谁最脆弱」。

    四象限用中位数分割，弱项象限淡底强调。
    """
    rows = [(l, x, y, s) for l, x, y, s in (rows or [])
            if isinstance(x, (int, float)) and isinstance(y, (int, float))]
    if len(rows) < 3:
        return ""
    pad_l, pad_r, pad_t, pad_b = 58, 22, 18, 46
    pw, ph = width - pad_l - pad_r, height - pad_t - pad_b
    xs = [x for _l, x, _y, _s in rows]
    ys = [y for _l, _x, y, _s in rows]
    x_lo, x_hi = min(xs), max(xs)
    y_lo, y_hi = min(ys), max(ys)
    if x_hi == x_lo:
        x_hi = x_lo + 1
    if y_hi == y_lo:
        y_hi = y_lo + 1
    xr, yr = x_hi - x_lo, y_hi - y_lo
    x_lo, x_hi = x_lo - xr * 0.12, x_hi + xr * 0.12
    y_lo, y_hi = y_lo - yr * 0.12, y_hi + yr * 0.12

    def px(v):
        return pad_l + (v - x_lo) / (x_hi - x_lo) * pw

    def py(v):
        return pad_t + (1 - (v - y_lo) / (y_hi - y_lo)) * ph

    mx = sorted(xs)[len(xs) // 2]
    my = sorted(ys)[len(ys) // 2]
    out = ['<svg class="chart" viewBox="0 0 %d %d" role="img" aria-label="%s" '
           'preserveAspectRatio="xMidYMid meet">' % (width, height, _e(aria))]
    # 弱项象限（低 x 低 y）淡底
    out.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="%s" opacity="0.05"/>'
               % (pad_l, py(my), px(mx) - pad_l, pad_t + ph - py(my), ACCENT))
    # 轴
    out.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="%s" stroke-width="1"/>'
               % (pad_l, pad_t + ph, pad_l + pw, pad_t + ph, RULE2))
    out.append('<line x1="%d" y1="%d" x2="%d" y2="%.1f" stroke="%s" stroke-width="1"/>'
               % (pad_l, pad_t, pad_l, pad_t + ph, RULE2))
    # 中位数分割线
    out.append('<line x1="%.1f" y1="%d" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="0.6" '
               'stroke-dasharray="3 3"/>' % (px(mx), pad_t, px(mx), pad_t + ph, RULE2))
    out.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="%s" stroke-width="0.6" '
               'stroke-dasharray="3 3"/>' % (pad_l, py(my), pad_l + pw, py(my), RULE2))
    # 标签防重叠：按估算文字宽度检测碰撞，候选位置依次为 上 / 下 / 右 / 左。
    # 中文名 2–4 字很窄，英文名（如 "China (mainland)"）可达 16 字符——旧逻辑只按
    # 锚点距离 46 判碰撞，英文长标签会互相压住，也会盖住相邻的点。
    def _text_w(text):
        """Approximate text width in viewBox units (CJK ~11.5, Latin ~6.2)."""
        return sum(11.5 if ord(c) >= 0x2E80 else 6.2 for c in (text or ""))

    placed = []
    dots = [(px(x), py(y)) for _l, x, y, _s in rows]

    def _collides(box):
        x0, y0, x1, y1 = box
        for a0, b0, a1, b1 in placed:
            if x0 < a1 + 4 and x1 + 4 > a0 and y0 < b1 + 2 and y1 + 2 > b0:
                return True
        for dx, dy in dots:
            if x0 - 5.0 < dx < x1 + 5.0 and y0 - 5.0 < dy < y1 + 5.0:
                return True
        return False

    for label, x, y, sub in sorted(rows, key=lambda r: r[1]):
        cx, cy = px(x), py(y)
        weak = x < mx and y < my
        w = _text_w(label)
        candidates = [
            (cx, cy - 9, "middle"),
            (cx, cy + 17, "middle"),
            (cx + 9, cy + 4, "start"),
            (cx - 9, cy + 4, "end"),
        ]
        chosen = None
        for tx, ty, anchor in candidates:
            if anchor == "middle":
                x0, x1 = tx - w / 2, tx + w / 2
            elif anchor == "start":
                x0, x1 = tx, tx + w
            else:
                x0, x1 = tx - w, tx
            box = (x0, ty - 10.5, x1, ty + 2.5)
            if x0 < pad_l + 2 or x1 > width - 4:
                continue
            if not _collides(box):
                chosen = (tx, ty, anchor, box)
                break
        if chosen is None:
            # 四周都挤：放在点的下方居中，至少不盖住自己的点
            tx, ty, anchor = cx, cy + 17, "middle"
            chosen = (tx, ty, anchor, (tx - w / 2, ty - 10.5, tx + w / 2, ty + 2.5))
        tx, ty, anchor, box = chosen
        placed.append(box)
        col = (colors or {}).get(label) if isinstance(colors, dict) else None
        col = col or (ACCENT if weak else INK)
        out.append('<circle cx="%.1f" cy="%.1f" r="%s" fill="%s" opacity="%s"/>'
                   % (cx, cy, "5.5" if weak else "4.5", col,
                      "0.95" if weak else "0.8"))
        out.append('<text x="%.1f" y="%.1f" class="ch-label" text-anchor="%s">%s</text>'
                   % (tx, ty, anchor, _e(label)))
    # 轴标签
    out.append('<text x="%.1f" y="%d" class="ch-axis" text-anchor="middle">%s%s</text>'
               % (pad_l + pw / 2, height - 10, _e(x_label),
                  ("（%s）" % x_unit) if x_unit else ""))
    out.append('<text x="14" y="%.1f" class="ch-axis" text-anchor="middle" '
               'transform="rotate(-90 14 %.1f)">%s%s</text>'
               % (pad_t + ph / 2, pad_t + ph / 2, _e(y_label),
                  ("（%s）" % y_unit) if y_unit else ""))
    out.append('<text x="%d" y="%d" class="ch-tick" text-anchor="start">%s</text>'
               % (pad_l, height - 26, _e("%g" % round(x_lo, 1))))
    out.append('<text x="%d" y="%d" class="ch-tick" text-anchor="end">%s</text>'
               % (pad_l + pw, height - 26, _e("%g" % round(x_hi, 1))))
    out.append("</svg>")
    return "".join(out)


def judgment_life(row, width=680, height=150, lang="zh"):
    """「一条判断的完整生命」：阈值线 + 当前读数点 + 概率条，同框。

    这是本页的标志性图形：把「判断 → 可证伪 → 会被对账」一眼说清。
    row: {claim, prob, series, op, lo, hi, cur, due, fmt}
    """
    if not row or not isinstance(row.get("cur"), (int, float)):
        return ""
    lo_t, hi_t = row.get("lo"), row.get("hi")
    cur = row["cur"]
    if row.get("op") == "range" and isinstance(lo_t, (int, float)) and isinstance(hi_t, (int, float)):
        a, b = lo_t, hi_t
    elif isinstance(lo_t, (int, float)):
        a = b = lo_t
    else:
        return ""
    vals = [v for v in (a, b, cur) if isinstance(v, (int, float))]
    span_lo, span_hi = min(vals), max(vals)
    rng = span_hi - span_lo or max(abs(span_hi), 1) * 0.08
    span_lo, span_hi = span_lo - rng * 0.55, span_hi + rng * 0.55
    pad_l, pad_r = 18, 18
    pw = width - pad_l - pad_r
    axis_y = 62

    def px(v):
        return pad_l + (v - span_lo) / (span_hi - span_lo) * pw

    en = str(lang or "").lower().startswith("en")
    out = ['<svg class="chart chart-life" viewBox="0 0 %d %d" role="img" aria-label="%s" '
           'preserveAspectRatio="xMidYMid meet">'
           % (width, height, _e("Judgement lifecycle" if en else "判断生命线"))]
    # 轨道
    out.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s" stroke-width="1"/>'
               % (pad_l, axis_y, pad_l + pw, axis_y, RULE2))
    # 阈值区间（可证伪线）
    if row.get("op") == "range":
        out.append('<rect x="%.1f" y="%d" width="%.1f" height="14" fill="%s" opacity="0.18"/>'
                   % (px(a), axis_y - 7, max(px(b) - px(a), 2), ACCENT))
        for v in (a, b):
            out.append('<line x1="%.1f" y1="%d" x2="%.1f" y2="%d" stroke="%s" stroke-width="1.2"/>'
                       % (px(v), axis_y - 14, px(v), axis_y + 14, ACCENT))
    else:
        out.append('<line x1="%.1f" y1="%d" x2="%.1f" y2="%d" stroke="%s" stroke-width="1.4" '
                   'stroke-dasharray="4 3"/>' % (px(a), axis_y - 20, px(a), axis_y + 20, ACCENT))
        out.append('<text x="%.1f" y="%d" class="ch-tick" text-anchor="middle">%s</text>'
                   % (px(a), axis_y - 26,
                      _e(("Threshold %s" if en else "阈值 %s") % row.get("thr_text", a))))
    # 当前读数
    cx = px(cur)
    out.append('<line x1="%.1f" y1="%d" x2="%.1f" y2="%d" stroke="%s" stroke-width="0.6" '
               'stroke-dasharray="2 3"/>' % (cx, axis_y, cx, axis_y + 34, RULE2))
    out.append('<circle cx="%.1f" cy="%d" r="4.5" fill="%s"/>' % (cx, axis_y, C3))
    out.append('<text x="%.1f" y="%d" class="ch-val" text-anchor="middle">%s</text>'
               % (cx, axis_y + 48,
                  _e(("Current %s" if en else "当前 %s") % row.get("cur_text", cur))))
    # 概率条
    p = max(0.0, min(100.0, float(row.get("prob") or 0)))
    by = axis_y + 62
    out.append('<rect x="%d" y="%d" width="%d" height="3" fill="%s"/>' % (pad_l, by, pw, RULE))
    out.append('<rect x="%d" y="%d" width="%.1f" height="3" fill="%s"/>'
               % (pad_l, by, pw * p / 100.0, ACCENT))
    out.append('<text x="%d" y="%d" class="ch-tick" text-anchor="start">%s %g%%</text>'
               % (pad_l, by + 18, "Probability" if en else "给定概率", p))
    out.append('<text x="%d" y="%d" class="ch-tick" text-anchor="end">%s %s</text>'
               % (pad_l + pw, by + 18, "Due" if en else "到期",
                  _e(row.get("due") or "")))
    out.append("</svg>")
    return "".join(out)
