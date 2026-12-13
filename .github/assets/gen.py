#!/usr/bin/env python3
"""gen.py — 横幅与流程图生成（全球宏观定位）。

版式：报头微字 + 双线，左 wordmark 与副题，右情景概率条，底部流程；
流程图五步等宽网格：采集 → 简报 → 研究 → 判断 → 认账，虚线回路校准回哺。
字体固定为 Noto Serif SC 可变字重（思源宋体同源），避免回退到宋体后发粗发挤。
2x 超采样绘制后缩回原尺寸（2560 宽）。
"""
import math
import os

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_DIRS = [os.path.join(HERE, "fonts"), os.environ.get("GEOINTEL_FONT_DIR", ""),
             "C:/Windows/Fonts", "/usr/share/fonts", "/usr/local/share/fonts",
             os.path.expanduser("~/.fonts"), os.path.expanduser("~/.local/share/fonts"),
             "/Library/Fonts", "/System/Library/Fonts", os.path.expanduser("~/Library/Fonts")]


def find_font(*names):
    """按候选文件名在仓库 fonts/、GEOINTEL_FONT_DIR 与各系统字体目录中查找（含子目录）。"""
    want = [n.lower() for n in names]
    for base in FONT_DIRS:
        if not base or not os.path.isdir(base):
            continue
        for root, _dirs, files in os.walk(base):
            low = {f.lower(): f for f in files}
            for n in want:
                if n in low:
                    return os.path.join(root, low[n])
    raise SystemExit("缺少字体 %s：放进 .github/assets/fonts/ 或设置 GEOINTEL_FONT_DIR" % " / ".join(names))


SERIF = find_font("NotoSerifSC-VF.ttf", "NotoSerifSC[wght].ttf", "NotoSerifCJK-VF.ttf.ttc")
GEO = find_font("georgia.ttf", "Georgia.ttf", "SourceSerif4-Regular.ttf", "NotoSerif-Regular.ttf", "DejaVuSerif.ttf")
MONO = find_font("consola.ttf", "Consolas.ttf", "JetBrainsMono-Regular.ttf", "NotoSansMono-Regular.ttf", "DejaVuSansMono.ttf")

PAL = {
    "light": {"bg": (246, 243, 236), "ink": (29, 29, 27), "ink2": (79, 75, 68),
              "ink3": (134, 128, 111), "rule": (226, 220, 207), "rule2": (201, 194, 180),
              "accent": (155, 44, 31)},
    "dark": {"bg": (21, 20, 15), "ink": (236, 231, 219), "ink2": (179, 173, 162),
             "ink3": (126, 120, 109), "rule": (46, 43, 38), "rule2": (99, 96, 89),
             "accent": (224, 113, 95)},
}
S = 2


def F(path, size, wght=None):
    f = ImageFont.truetype(path, int(size * S))
    if wght is not None:
        try:
            f.set_variation_by_axes([wght])
        except Exception:
            pass
    return f


def size_of(font):
    return font.size / S


def spaced(d, x, y, text, font, fill, tracking=0.22, anchor="left"):
    widths = [d.textlength(c, font=font) / S for c in text]
    total = sum(widths) + tracking * size_of(font) * (len(text) - 1)
    cx = (x - total) if anchor == "right" else x
    for c, w in zip(text, widths):
        d.text((cx * S, y * S), c, font=font, fill=fill)
        cx += w + tracking * size_of(font)
    return total


def banner(pal):
    W, H = 2560, 880
    im = Image.new("RGB", (W * S, H * S), pal["bg"])
    d = ImageDraw.Draw(im)
    ink, ink2, ink3, acc = pal["ink"], pal["ink2"], pal["ink3"], pal["accent"]
    L, R = 170, 2390
    mono = F(MONO, 33)
    spaced(d, L, 92, "GLOBAL MACRO · JUDGMENT LEDGER", mono, ink3)
    spaced(d, R, 92, "75 SOURCES · ZERO DEPENDENCIES", mono, ink3, anchor="right")
    d.rectangle([L * S, 148 * S, R * S, 151 * S], fill=ink)
    d.rectangle([L * S, 163 * S, R * S, 165 * S], fill=ink)
    # 标记：圆 + 圆内横弦 + 砖红方块
    cx, cy, r = 290, 374, 100
    d.ellipse([(cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S], outline=ink, width=20 * S)
    d.line([((cx - r + 4) * S, cy * S), ((cx + r - 4) * S, cy * S)], fill=ink, width=20 * S)
    d.rectangle([352 * S, 266 * S, 390 * S, 304 * S], fill=acc)
    d.text((440 * S, 452 * S), "geointel", font=F(GEO, 196), fill=ink, anchor="ls")
    d.text((L * S, 578 * S), "全球宏观 · 判断账本 · 框架推导", font=F(SERIF, 60, 500), fill=ink, anchor="ls")
    d.text((L * S, 664 * S), "判断留痕，到期对账。", font=F(SERIF, 60, 700), fill=ink, anchor="ls")
    d.text((L * S, 738 * S), "先框架，后判断。", font=F(SERIF, 42, 400), fill=ink2, anchor="ls")
    # 右侧情景面板
    d.line([(1560 * S, 238 * S), (1560 * S, 650 * S)], fill=pal["rule2"], width=2 * S)
    x0 = 1630
    spaced(d, x0, 258, "SCENARIOS · 90 DAYS", F(MONO, 30), ink3)
    rows = [("美元维持强势", 52), ("分化收敛", 31), ("衰退避险走强", 17)]
    for i, (label, p) in enumerate(rows):
        y = 360 + i * 96
        d.text((x0 * S, y * S), label, font=F(SERIF, 46, 400), fill=ink, anchor="ls")
        bx, bw = 2000, 270
        d.rectangle([bx * S, (y - 14) * S, (bx + bw) * S, (y - 8) * S], fill=pal["rule"])
        d.rectangle([bx * S, (y - 14) * S, (bx + bw * p / 100) * S, (y - 8) * S], fill=acc)
        d.text((R * S, y * S), "%d%%" % p, font=F(MONO, 44), fill=ink, anchor="rs")
    d.line([(x0 * S, 618 * S), (R * S, 618 * S)], fill=pal["rule"], width=2 * S)
    d.text((x0 * S, 678 * S), "到期结算 Brier", font=F(SERIF, 42, 400), fill=ink2, anchor="ls")
    d.text((R * S, 680 * S), "0.142", font=F(MONO, 52), fill=acc, anchor="rs")
    d.line([(L * S, 802 * S), (R * S, 802 * S)], fill=pal["rule2"], width=2 * S)
    spaced(d, L, 830, "COLLECT → DIGEST → FRAMEWORK → DECIDE → REVIEW", F(MONO, 30), ink3)
    d.text((R * S, 856 * S), "示意数据", font=F(SERIF, 32, 400), fill=ink3, anchor="rs")
    return im.resize((W, H), Image.LANCZOS)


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
        ("03", "研究", ["框架诊断", "定价与分歧"], ink),
        ("04", "判断", ["情景 · 子预测", "触发 · 复盘日"], ink),
        ("05", "认账", ["到期结算 Brier", "战绩全部公开"], acc),
    ]
    COL = 470
    xs = [L + i * COL for i in range(5)]
    title_f, desc_f = F(SERIF, 88, 700), F(SERIF, 36, 400)
    for i, ((num, title, desc, col), x) in enumerate(zip(steps, xs)):
        d.text((x * S, 178 * S), num, font=F(MONO, 34), fill=acc if i == 4 else ink3, anchor="ls")
        d.text((x * S, 288 * S), title, font=title_f, fill=col, anchor="ls")
        for j, line in enumerate(desc):
            d.text((x * S, (366 + j * 60) * S), line, font=desc_f, fill=ink2, anchor="ls")
        if i < 4:
            ax0, ax1, ay = x + 230, xs[i + 1] - 60, 252
            d.line([(ax0 * S, ay * S), (ax1 * S, ay * S)], fill=ink3, width=3 * S)
            d.line([(ax1 * S, ay * S), ((ax1 - 16) * S, (ay - 10) * S)], fill=ink3, width=3 * S)
            d.line([(ax1 * S, ay * S), ((ax1 - 16) * S, (ay + 10) * S)], fill=ink3, width=3 * S)
    # 虚线回路：认账(05) 底部 → 判断(04) 底部，两端锚定列标题中心
    tw = d.textlength("判断", font=title_f) / S
    x_from, x_to = xs[4] + tw / 2, xs[3] + tw / 2
    ytop, depth = 462, 92
    cx, rx = (x_from + x_to) / 2, (x_from - x_to) / 2
    pts = [(cx + rx * math.cos(math.pi * k / 80), ytop + depth * math.sin(math.pi * k / 80)) for k in range(81)]
    dash, acc_len, prev = 14, 0.0, pts[0]
    for p in pts[1:]:
        seg = math.hypot(p[0] - prev[0], p[1] - prev[1])
        if int(acc_len // dash) % 2 == 0:
            d.line([(prev[0] * S, prev[1] * S), (p[0] * S, p[1] * S)], fill=acc, width=3 * S)
        acc_len += seg
        prev = p
    ex, ey = pts[-1]
    d.line([(ex * S, ey * S), ((ex - 12) * S, (ey + 18) * S)], fill=acc, width=4 * S)
    d.line([(ex * S, ey * S), ((ex + 12) * S, (ey + 18) * S)], fill=acc, width=4 * S)
    d.text((cx * S, (ytop + depth + 56) * S), "校准结果回哺下一份判断", font=F(SERIF, 32, 400),
           fill=ink2, anchor="ms")
    return im.resize((W, H), Image.LANCZOS)


def main():
    for name, pal in PAL.items():
        banner(pal).save(os.path.join(HERE, f"banner-{name}.png"), optimize=True)
        loop(pal).save(os.path.join(HERE, f"loop-{name}.png"), optimize=True)
        print("wrote", name)


if __name__ == "__main__":
    main()
