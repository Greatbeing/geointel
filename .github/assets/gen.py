#!/usr/bin/env python3
"""gen.py — 横幅与流程图生成（2026-12-13 按全球宏观定位重绘）。

沿用原版式：报头微字 + 双线，左 wordmark 与副题，右情景概率条，底部流程；
流程图五步：采集 → 简报 → 研究 → 判断 → 认账，虚线回路校准回哺。
2x 超采样绘制后缩回原尺寸（2560 宽）。微软雅黑/宋体/Georgia/Consolas 均为系统字体。
"""
import os

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
F_DIR = "C:/Windows/Fonts"
SERIF = os.path.join(F_DIR, "simsun.ttc")       # 宋体（中文衬线）
GEO = os.path.join(F_DIR, "georgia.ttf")       # wordmark（常规体更接近原版的优雅衬线）
MONO = os.path.join(F_DIR, "consola.ttf")

PAL = {
    "light": {"bg": (246, 243, 236), "ink": (29, 29, 27), "ink2": (79, 75, 68),
              "ink3": (134, 128, 111), "rule": (226, 220, 207), "rule2": (201, 194, 180),
              "accent": (155, 44, 31)},
    "dark": {"bg": (21, 20, 15), "ink": (236, 231, 219), "ink2": (179, 173, 162),
             "ink3": (126, 120, 109), "rule": (46, 43, 38), "rule2": (99, 96, 89),
             "accent": (224, 113, 95)},
}
S = 2  # 超采样


def F(path, size, index=0):
    return ImageFont.truetype(path, int(size * S), index=index)


def spaced(d, x, y, text, font, fill, tracking=0.22, anchor="left"):
    """带字距的单行文本；anchor=right 时 x 为右边界。返回总宽（逻辑像素）。"""
    widths = [d.textlength(c, font=font) / S for c in text]
    total = sum(widths) + tracking * size_of(font) * (len(text) - 1)
    cx = (x - total) if anchor == "right" else x
    for c, w in zip(text, widths):
        d.text((cx * S, y * S), c, font=font, fill=fill)
        cx += w + tracking * size_of(font)
    return total


def size_of(font):
    return font.size / S


def banner(pal):
    W, H = 2560, 880
    im = Image.new("RGB", (W * S, H * S), pal["bg"])
    d = ImageDraw.Draw(im)
    ink, ink3 = pal["ink"], pal["ink3"]
    L, R = 170, 2390
    # 报头微字 + 双线
    mono = F(MONO, 33)
    spaced(d, L, 92, "GLOBAL MACRO · JUDGMENT LEDGER", mono, ink3)
    spaced(d, R, 92, "75 SOURCES · ZERO DEPENDENCIES", mono, ink3, anchor="right")
    d.rectangle([L * S, 148 * S, R * S, 151 * S], fill=ink)
    d.rectangle([L * S, 163 * S, R * S, 165 * S], fill=ink)
    # 标记：圆 + 横线 + 砖红方块（数据点）
    cx, cy, r = 272, 374, 108
    d.ellipse([(cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S], outline=ink, width=22 * S)
    d.line([(140 * S, cy * S), (404 * S, cy * S)], fill=ink, width=22 * S)
    d.rectangle([350 * S, 266 * S, 390 * S, 306 * S], fill=pal["accent"])
    # wordmark
    d.text((445 * S, 452 * S), "geointel", font=F(GEO, 192), fill=ink, anchor="ls",
           stroke_width=int(0.8 * S), stroke_fill=ink)
    # 副题三行
    sub1 = F(SERIF, 64)
    d.text((L * S, 578 * S), "全球宏观 · 判断账本 · 框架推导", font=sub1, fill=ink, anchor="ls",
           stroke_width=int(1.2 * S), stroke_fill=ink)
    d.text((L * S, 662 * S), "判断留痕，到期对账。", font=sub1, fill=ink, anchor="ls",
           stroke_width=int(1.2 * S), stroke_fill=ink)
    d.text((L * S, 738 * S), "先框架，后判断。", font=F(SERIF, 45), fill=pal["ink2"], anchor="ls")
    # 右侧情景面板
    vx = 1560
    d.line([(vx * S, 238 * S), (vx * S, 650 * S)], fill=pal["rule2"], width=2 * S)
    x0 = 1630
    spaced(d, x0, 258, "SCENARIOS · 90 DAYS", F(MONO, 30), ink3)
    rows = [("美元维持强势", 52), ("分化收敛", 31), ("衰退避险走强", 17)]
    for i, (label, p) in enumerate(rows):
        y = 352 + i * 100
        d.text((x0 * S, y * S), label, font=F(SERIF, 52), fill=ink, anchor="ls")
        bx, bw = 1965, 335
        d.rectangle([bx * S, (y - 4) * S, (bx + bw) * S, (y + 3) * S], fill=pal["rule"])
        d.rectangle([bx * S, (y - 4) * S, (bx + bw * p / 100) * S, (y + 3) * S], fill=pal["accent"])
        d.text((R * S, y * S), "%d%%" % p, font=F(MONO, 46), fill=ink, anchor="rs")
    d.line([(x0 * S, 618 * S), (R * S, 618 * S)], fill=pal["rule"], width=2 * S)
    d.text((x0 * S, 676 * S), "到期结算 Brier", font=F(SERIF, 46), fill=pal["ink2"], anchor="ls")
    d.text((R * S, 680 * S), "0.142", font=F(MONO, 54), fill=pal["accent"], anchor="rs")
    # 底部流程
    d.line([(L * S, 802 * S), (R * S, 802 * S)], fill=ink2_line(pal), width=2 * S)
    spaced(d, L, 830, "COLLECT → DIGEST → FRAMEWORK → DECIDE → REVIEW", F(MONO, 30), ink3)
    d.text((R * S, 852 * S), "示意数据", font=F(SERIF, 36), fill=ink3, anchor="rs")
    return im.resize((W, H), Image.LANCZOS)


def ink2_line(pal):
    return pal["rule2"]


def loop(pal):
    W, H = 2560, 640
    im = Image.new("RGB", (W * S, H * S), pal["bg"])
    d = ImageDraw.Draw(im)
    ink, ink2, ink3, acc = pal["ink"], pal["ink2"], pal["ink3"], pal["accent"]
    L, R = 170, 2390
    d.line([(L * S, 58 * S), (R * S, 58 * S)], fill=pal["rule2"], width=2 * S)
    steps = [
        ("01", "采集", ["75 个信源", "全文检索入库"], ink),
        ("02", "简报", ["每日要点", "附原文与时间"], ink),
        ("03", "研究", ["框架诊断", "市场定价与分歧"], ink),
        ("04", "判断", ["概率 · 子预测", "触发 · 证伪 · 复盘"], ink),
        ("05", "认账", ["到期结算 Brier", "战绩全部公开"], acc),
    ]
    xs = [170, 685, 1200, 1715, 2200]
    for i, ((num, title, desc, col), x) in enumerate(zip(steps, xs)):
        d.text((x * S, 178 * S), num, font=F(MONO, 36), fill=acc if i == 4 else ink3, anchor="ls")
        d.text((x * S, 288 * S), title, font=F(SERIF, 94), fill=col, anchor="ls",
               stroke_width=int(1.5 * S), stroke_fill=col)
        for j, line in enumerate(desc):
            d.text((x * S, (368 + j * 64) * S), line, font=F(SERIF, 40), fill=ink2, anchor="ls")
        if i < 4:
            ax0, ax1, ay = x + 330, xs[i + 1] - 45, 252
            d.line([(ax0 * S, ay * S), (ax1 * S, ay * S)], fill=ink2, width=3 * S)
            d.line([(ax1 * S, ay * S), ((ax1 - 18) * S, (ay - 11) * S)], fill=ink2, width=3 * S)
            d.line([(ax1 * S, ay * S), ((ax1 - 18) * S, (ay + 11) * S)], fill=ink2, width=3 * S)
    # 虚线回路：认账(05) → 判断(04)
    import math
    x0, x1, ytop, ybot = 2330, 1800, 498, 592
    cx, cy = (x0 + x1) / 2, ytop
    rx, ry = (x0 - x1) / 2, (ybot - ytop)
    pts = []
    for k in range(61):
        a = math.pi * k / 60  # 0..pi
        pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
    dash = 14
    acc_len = 0.0
    prev = pts[0]
    for p in pts[1:]:
        seg = ((p[0] - prev[0]) ** 2 + (p[1] - prev[1]) ** 2) ** 0.5
        if int(acc_len // dash) % 2 == 0:
            d.line([(prev[0] * S, prev[1] * S), (p[0] * S, p[1] * S)], fill=acc, width=3 * S)
        acc_len += seg
        prev = p
    # 箭头（左端，朝上指向判断列底部）
    ex, ey = pts[-1]
    d.line([(ex * S, ey * S), ((ex + 5) * S, (ey - 24) * S)], fill=acc, width=4 * S)
    d.line([(ex * S, ey * S), ((ex + 22) * S, (ey - 10) * S)], fill=acc, width=4 * S)
    cap = "校准结果回哺下一份判断"
    d.text((2065 * S, 620 * S), cap, font=F(SERIF, 36), fill=ink2, anchor="ms")
    return im.resize((W, H), Image.LANCZOS)


def main():
    for name, pal in PAL.items():
        banner(pal).save(os.path.join(HERE, f"banner-{name}.png"), optimize=True)
        loop(pal).save(os.path.join(HERE, f"loop-{name}.png"), optimize=True)
        print("wrote", name)


if __name__ == "__main__":
    main()
