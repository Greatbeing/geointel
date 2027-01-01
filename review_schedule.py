#!/usr/bin/env python3
"""review_schedule -- 复核日程的纯日期计算（review.py 与 render 共用的那一小块）。

单独成模块是为了断开 render ↔ review 的环：review.build_page 需要 render 的
页面壳，而 render 的待复盘提示需要这里的三个函数。两边都只向下依赖本模块。
"""
import os
import sys
from datetime import timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import score as scoring  # noqa: E402


def due_reviews(rows, today):
    """复核日已到、结果分还是空的 memo（按复核日排序）。"""
    out = []
    for r in rows:
        rd = scoring._parse_date(r.get("review_date"))
        if rd and rd <= today and not r.get("outcome"):
            out.append(r)
    out.sort(key=lambda r: (r.get("review_date") or "", r.get("memo") or ""))
    return out


def upcoming_reviews(rows, today, days=14):
    """未来 days 天内到复核日的 memo（结果分还是空的）。"""
    out = []
    for r in rows:
        rd = scoring._parse_date(r.get("review_date"))
        if rd and today < rd <= _plus_days(today, days) and not r.get("outcome"):
            out.append(r)
    out.sort(key=lambda r: (r.get("review_date") or "", r.get("memo") or ""))
    return out


def next_review(rows, today):
    """最近一个尚未复盘的复核日 (date, row)；没有则 None。

    用来判断固定窗口（14/7 天）是否漏掉了唯一的复核安排：
    备忘录的 horizon 多为 90 天，首个复核日常在 3 周之后，落在
    「14 天」窗口之外就任何视图都看不见，复盘闭环等于没有预警。
    """
    pending = []
    for r in rows:
        rd = scoring._parse_date(r.get("review_date"))
        if rd and rd > today and not r.get("outcome"):
            pending.append((rd, r))
    if not pending:
        return None
    pending.sort(key=lambda x: (x[0], x[1].get("memo") or ""))
    return pending[0]


def upcoming_window(rows, today, days=14):
    """返回 (实际使用的窗口天数, 是否因最近的复核日更远而自动放宽)。

    窗口取 days 与「距最近复核日的天数」的较大值，保证默认视图
    至少能看到下一条要复盘的备忘录，不再静默漏报。
    """
    nxt = next_review(rows, today)
    if nxt is None:
        return days, False
    gap = (nxt[0] - today).days
    if gap > days:
        return gap, True
    return days, False


def _plus_days(d, n):
    return d + timedelta(days=n)
