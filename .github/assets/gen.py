#!/usr/bin/env python3
"""gen.py — README 横幅与机制图生成（2027-01-01 最新定义）。

定位：可验证的宏观预测校准智能系统
（a verifiable macro forecasting and calibration intelligence system）。
品牌八字母机制：Gather → Estimate → Outcome → Intelligence →
Normalize → Track → Error → Ledger（I = Intelligence）。
版式：报头微字 + 双线，左标记与 wordmark，右校准曲线，底部机制链。
英文版 banner-{light,dark}.png / loop-{light,dark}.png；
中文版 banner-zh-{light,dark}.png / loop-zh-{light,dark}.png。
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
    want = [n.lower() for n in names]
    for base in FONT_DIRS:
        if not base or not os.path.isdir(base):
            continue
        for root, _dirs, files in os.walk(base):
            low = {f.lower(): f for f in files}
            for n in want:
                if n in low:
                    return os.path.join(root, low[n])
    raise SystemExit("缺少字体 %s" % " / ".join(names))


SERIF = find_font("NotoSerifSC-VF.ttf", "NotoSerifSC[wght].ttf",
                  "NotoSerifCJK-Regular.ttc", "NotoSerifCJK-VF.ttf.ttc")
SERIF_B = find_font("NotoSerifSC-VF.ttf", "NotoSerifCJK-Bold.ttc", "NotoSerifCJK-Regular.ttc")
DISPLAY = find_font("georgia.ttf", "Georgia.ttf", "NotoSerifCJK-Regular.ttc",
                    "NotoSerifDisplay-Regular.ttf", "DejaVuSerif.ttf")
MONO = find_font("consola.ttf", "Consolas.ttf", "JetBrainsMono-Regular.ttf",
                 "NotoSansMono-Regular.ttf", "DejaVuSansMono.ttf")

PAL = {
    "light": {"bg": (246, 243, 236), "ink": (29, 29, 27), "ink2": (79, 75, 68),
              "ink3": (134, 128, 111), "rule": (226, 220, 207), "rule2": (201, 194, 180),
              "accent": (155, 44, 31)},
    "dark": {"bg": (21, 20, 15), "ink": (236, 231, 219), "ink2": (179, 173, 162),
             "ink3": (126, 120, 109), "rule": (46, 43, 38), "rule2": (99, 96, 89),
             "accent": (224, 113, 95)},
}
S = 2
MECH = ["GATHER", "ESTIMATE", "OUTCOME", "INTELLIGENCE",
        "NORMALIZE", "TRACK", "ERROR", "LEDGER"]
MECH_ZH = ["采集", "估计", "结果", "智能", "校准", "追踪", "误差", "账本"]


def F(path, size, wght=None):
    f = ImageFont.truetype(path, int(size * S))
    if wght is not None:
        try:
            f.set_variation_by_axes([wght])
        except Exception:
            pass
    return f


def spaced(d, x, y, text, font, fill, tracking=0.22, anchor="left"):
    widths = [d.textlength(c, font=font) / S for c in text]
    total = sum(widths) + tracking * (font.size / S) * max(len(text) - 1, 0)
    cx = (x - total) if anchor == "right" else x
    for c, w in zip(text, widths):
        d.text((cx * S, y * S), c, font=font, fill=fill)
        cx += w + tracking * (font.size / S)
    return total


def mark(d, cx, cy, r, ink, acc):
    d.ellipse([(cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S],
              outline=ink, width=int(r * 0.2) * S)
    d.line([((cx - r + 4) * S, cy * S), ((cx + r - 4) * S, cy * S)],
           fill=ink, width=int(r * 0.2) * S)
    sq = int(r * 0.38)
    d.rectangle([(cx + r - sq // 2) * S, (cy - r - sq // 2) * S,
                 (cx + r + sq // 2) * S, (cy - r + sq // 2) * S], fill=acc)


def calibration(d, pal, x0, y0, size, lang):
    """校准曲线：对角线为完美校准，点为分档实际频率（示意）。"""
    ink, ink2, ink3, acc = pal["ink"], pal["ink2"], pal["ink3"], pal["accent"]
    x1, y1 = x0 + size, y0 + size
    # 网格
    for i in range(5):
        gx = x0 + size * i / 4
        gy = y0 + size * i / 4
        d.line([(gx * S, y0 * S), (gx * S, y1 * S)], fill=pal["rule"], width=2 * S)
        d.line([(x0 * S, gy * S), (x1 * S, gy * S)], fill=pal["rule"], width=2 * S)
    # 轴
    d.line([(x0 * S, y0 * S), (x0 * S, y1 * S)], fill=pal["rule2"], width=3 * S)
    d.line([(x0 * S, y1 * S), (x1 * S, y1 * S)], fill=pal["rule2"], width=3 * S)
    # 完美校准对角线（虚线）
    steps = 60
    for k in range(steps):
        if k % 2 == 0:
            ax = x0 + size * k / steps
            ay = y1 - size * k / steps
            bx = x0 + size * (k + 1) / steps
            by = y1 - size * (k + 1) / steps
            d.line([(ax * S, ay * S), (bx * S, by * S)], fill=ink3, width=3 * S)
    # 分档点（示意，贴近对角线）
    pts = [(0.10, 0.13), (0.30, 0.27), (0.50, 0.54), (0.65, 0.61), (0.85, 0.88)]
    curve = [(x0 + size * p, y1 - size * o) for p, o in pts]
    d.line([(x * S, y * S) for x, y in curve], fill=acc, width=4 * S, joint="curve")
    for x, y in curve:
        d.ellipse([(x - 11) * S, (y - 11) * S, (x + 11) * S, (y + 11) * S], fill=acc)
        d.ellipse([(x - 4) * S, (y - 4) * S, (x + 4) * S, (y + 4) * S], fill=pal["bg"])
    mono = F(MONO, 27)
    if lang == "en":
        spaced(d, x0, y0 - 96, "CALIBRATION", mono, ink3)
        d.text((x1 * S, (y1 + 44) * S), "predicted →", font=mono, fill=ink3, anchor="rs")
        d.text(((x0 - 156) * S, (y0 + 26) * S), "observed", font=mono, fill=ink3, anchor="ls")
    else:
        d.text((x0 * S, (y0 - 96) * S), "校准曲线", font=F(SERIF, 34, 500), fill=ink3, anchor="ls")
        d.text((x1 * S, (y1 + 52) * S), "预测概率 →", font=F(SERIF, 32, 400), fill=ink3, anchor="rs")
        d.text(((x0 - 156) * S, (y0 + 30) * S), "实际频率", font=F(SERIF, 32, 400), fill=ink3, anchor="ls")


def banner(pal, lang):
    W, H = 2560, 880
    im = Image.new("RGB", (W * S, H * S), pal["bg"])
    d = ImageDraw.Draw(im)
    ink, ink2, ink3, acc = pal["ink"], pal["ink2"], pal["ink3"], pal["accent"]
    L, R = 170, 2390
    mono = F(MONO, 32)
    if lang == "en":
        spaced(d, L, 92, "VERIFIABLE MACRO INTELLIGENCE", mono, ink3)
        spaced(d, R, 92, "14 ECONOMIES · 8 PILLARS", mono, ink3, anchor="right")
    else:
        spaced(d, L, 92, "VERIFIABLE MACRO INTELLIGENCE", mono, ink3)
        d.text((R * S, 124 * S), "14 个经济体 · 八条主线", font=F(SERIF, 36, 400),
               fill=ink3, anchor="rs")
    d.rectangle([L * S, 148 * S, R * S, 151 * S], fill=ink)
    d.rectangle([L * S, 163 * S, R * S, 165 * S], fill=ink)
    # 左：标记 + wordmark
    mark(d, 292, 372, 102, ink, acc)
    d.text((448 * S, 450 * S), "geointel", font=F(DISPLAY, 198), fill=ink, anchor="ls")
    if lang == "en":
        d.text((L * S, 586 * S), "A verifiable macro forecasting", font=F(DISPLAY, 63), fill=ink, anchor="ls")
        d.text((L * S, 668 * S), "and calibration intelligence system.", font=F(DISPLAY, 63), fill=ink, anchor="ls")
        d.text((L * S, 742 * S), "Judgement on record, settled on schedule.",
               font=F(DISPLAY, 42), fill=ink2, anchor="ls")
    else:
        d.text((L * S, 586 * S), "可验证的宏观预测", font=F(SERIF_B, 66, 700), fill=ink, anchor="ls")
        d.text((L * S, 672 * S), "校准智能系统", font=F(SERIF_B, 66, 700), fill=ink, anchor="ls")
        d.text((L * S, 746 * S), "判断留痕，到期对账。", font=F(SERIF, 44, 400), fill=ink2, anchor="ls")
    # 右：校准曲线
    d.line([(1640 * S, 238 * S), (1640 * S, 700 * S)], fill=pal["rule2"], width=2 * S)
    calibration(d, pal, 1830, 300, 400, lang)
    note = "illustrative" if lang == "en" else "示意"
    if lang == "en":
        d.text((R * S, 780 * S), note, font=F(MONO, 24), fill=ink3, anchor="rs")
    else:
        d.text((R * S, 786 * S), note, font=F(SERIF, 28, 400), fill=ink3, anchor="rs")
    # 底部机制链
    d.line([(L * S, 802 * S), (R * S, 802 * S)], fill=pal["rule2"], width=2 * S)
    if lang == "en":
        spaced(d, L, 832, " → ".join(MECH), F(MONO, 29), ink3, tracking=0.10)
    else:
        d.text((L * S, 862 * S), " → ".join(MECH_ZH), font=F(SERIF, 36, 500), fill=ink3, anchor="ls")
        spaced(d, R, 832, "GEOINTEL", F(MONO, 29), ink3, anchor="right")
    return im.resize((W, H), Image.LANCZOS)


def loop(pal, lang):
    W, H = 2560, 640
    im = Image.new("RGB", (W * S, H * S), pal["bg"])
    d = ImageDraw.Draw(im)
    ink, ink2, ink3, acc = pal["ink"], pal["ink2"], pal["ink3"], pal["accent"]
    L, R = 170, 2390
    d.line([(L * S, 58 * S), (R * S, 58 * S)], fill=pal["rule2"], width=2 * S)
    desc_en = [["global signals", "14 economies"], ["probabilities", "as numbers"],
               ["settled on", "market data"], ["the core", "engine"],
               ["error folded", "into priors"], ["sample grows", "with time"],
               ["misses", "classified"], ["every call", "on record"]]
    desc_zh = [["全球信号", "14 个经济体"], ["概率写成", "数字"], ["到期按", "市场数据结算"],
               ["系统", "中枢"], ["误差折回", "下一轮概率"], ["样本随", "时间变厚"],
               ["证伪", "分类定位"], ["判断", "全部入账"]]
    COL = (R - L) / 8
    for i, word in enumerate(MECH):
        x = L + i * COL
        col = acc if word == "INTELLIGENCE" else ink
        d.text((x * S, 210 * S), word[0], font=F(DISPLAY, 120), fill=col, anchor="ls")
        if lang == "en":
            spaced(d, x, 248, word, F(MONO, 25), ink2, tracking=0.06)
            desc = desc_en[i]
            for j, line in enumerate(desc):
                d.text((x * S, (330 + j * 48) * S), line, font=F(DISPLAY, 34), fill=ink2, anchor="ls")
        else:
            d.text((x * S, 292 * S), MECH_ZH[i], font=F(SERIF_B, 52, 700), fill=col, anchor="ls")
            desc = desc_zh[i]
            for j, line in enumerate(desc):
                d.text((x * S, (360 + j * 52) * S), line, font=F(SERIF, 34, 400), fill=ink2, anchor="ls")
        if i < 7:
            ax0, ax1, ay = x + COL - 52, x + COL - 14, 168
            d.line([(ax0 * S, ay * S), (ax1 * S, ay * S)], fill=ink3, width=3 * S)
            d.line([(ax1 * S, ay * S), ((ax1 - 13) * S, (ay - 9) * S)], fill=ink3, width=3 * S)
            d.line([(ax1 * S, ay * S), ((ax1 - 13) * S, (ay + 9) * S)], fill=ink3, width=3 * S)
    # 虚线回路：Ledger → Estimate（校准回哺）
    x_from = L + 7 * COL + 60
    x_to = L + 1 * COL + 60
    ytop, depth = 478, 74
    cx, rx = (x_from + x_to) / 2, (x_from - x_to) / 2
    pts = [(cx + rx * math.cos(math.pi * k / 120), ytop + depth * math.sin(math.pi * k / 120))
           for k in range(121)]
    dash, acc_len, prev = 16, 0.0, pts[0]
    for p in pts[1:]:
        seg = math.hypot(p[0] - prev[0], p[1] - prev[1])
        if int(acc_len // dash) % 2 == 0:
            d.line([(prev[0] * S, prev[1] * S), (p[0] * S, p[1] * S)], fill=acc, width=3 * S)
        acc_len += seg
        prev = p
    ex, ey = pts[-1]
    d.line([(ex * S, ey * S), ((ex - 12) * S, (ey + 18) * S)], fill=acc, width=4 * S)
    d.line([(ex * S, ey * S), ((ex + 12) * S, (ey + 18) * S)], fill=acc, width=4 * S)
    label = ("calibration feeds the next estimate" if lang == "en"
             else "校准结果回哺下一轮估计")
    if lang == "en":
        d.text((cx * S, (ytop + depth + 48) * S), label, font=F(DISPLAY, 36),
               fill=ink2, anchor="ms")
    else:
        d.text((cx * S, (ytop + depth + 52) * S), label, font=F(SERIF, 36, 400),
               fill=ink2, anchor="ms")
    return im.resize((W, H), Image.LANCZOS)


def main():
    for name, pal in PAL.items():
        banner(pal, "en").save(os.path.join(HERE, f"banner-{name}.png"), optimize=True)
        banner(pal, "zh").save(os.path.join(HERE, f"banner-zh-{name}.png"), optimize=True)
        loop(pal, "en").save(os.path.join(HERE, f"loop-{name}.png"), optimize=True)
        loop(pal, "zh").save(os.path.join(HERE, f"loop-zh-{name}.png"), optimize=True)
        print("wrote", name)


if __name__ == "__main__":
    main()
