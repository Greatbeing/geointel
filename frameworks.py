#!/usr/bin/env python3
"""frameworks.py — 主线分析框架卡片（A1）。

读 frameworks/pillars.json，把问题所属主线的框架渲染成 prompt 段落。
卡片缺失或读不到时返回空串：备忘录照旧生成，不因框架缺失而失败。
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "frameworks", "pillars.json")


def load(path=PATH):
    try:
        with open(path, encoding="utf-8") as f:
            return (json.load(f).get("pillars") or {})
    except (OSError, ValueError, AttributeError):
        return {}


def block(pillar, cards=None):
    card = (cards if cards is not None else load()).get(pillar or "")
    if not isinstance(card, dict):
        return ""
    out = ["分析框架（主线：%s）——必须用这些框架推导，而不是复述新闻：" % card.get("name", pillar)]
    for t in card.get("theories") or []:
        out.append("- 理论：" + t)
    for v in card.get("variables") or []:
        s = "、".join(v.get("series") or []) or "无"
        note = ("；" + v["note"]) if v.get("note") else ""
        out.append("- 关键变量：%s（硬数据序列：%s%s）" % (v.get("name", ""), s, note))
    for m in card.get("mechanisms") or []:
        out.append("- 传导机制：" + m)
    if card.get("leading_indicators"):
        out.append("- 领先指标：" + "；".join(card["leading_indicators"]))
    if card.get("analogues"):
        out.append("- 历史可比：" + "；".join(card["analogues"]))
    if card.get("pitfalls"):
        out.append("- 常见误区（避免）：" + "；".join(card["pitfalls"]))
    out.append("使用要求：关键变量能从硬数据表读出的，照抄数值与日期并说明它在框架里意味着什么；"
               "标“需补数据”或表里没有的，写「材料不足」，不得凭记忆补数。"
               "情景必须说明由哪条传导机制驱动，概率要说明由哪些变量的取值区间推出。")
    return "\n".join(out) + "\n\n"
