#!/usr/bin/env python3
"""macro_market.py — 周度市场定价证据（M# 证据）。

旗舰级宏观研究不能只有新闻标题和年度世行指标：市场每天用价格给出对
利率路径、风险偏好和汇率的判断。本模块把 store.market_series 里已有的
29 条公开序列（FRED / ECB / Frankfurter）转成结构化的 M# 证据：

  * rate / spread（利率、利差）：最新水平 + 1 周 / 1 月变动，单位基点（bp）；
  * fx（汇率、波动率、商品）：最新水平 + 1 周 / 1 月变动，单位 %；
  * 月频序列（物价指数、失业率、部分主权收益率）：最新值 + 同比或较上月。

`snapshot_markdown()` 生成可直接嵌进报告的《本周市场快照》表格。
纯读取；无数据时返回空列表 / 空串，不抛异常。
"""
from datetime import date, timedelta

import log
import store
from market_collect import FRED_MAP, REGIONAL_FX, SERIES

# (组名, [(series, kind), ...])
# kind: rate=利率(%)；spread=利差(pp)；fx=汇率/波动率/商品；yoy=物价指数（报同比）
GROUPS = [
    ("美债与政策利率", [("DFF", "rate"), ("DGS2", "rate"), ("DGS10", "rate"),
                  ("US210", "spread"), ("DFII10", "rate"), ("T10YIE", "rate"),
                  ("TP10", "rate"), ("ECBDFR", "rate")]),
    ("日本与德国国债", [("JP10Y", "rate"), ("DE10Y", "rate")]),
    ("美元与区域汇率", [("DTWEXBGS", "fx"), ("EURUSD", "fx"), ("USDJPY", "fx"),
                  ("USDCNY", "fx"), ("USDIDR", "fx"), ("USDTHB", "fx"),
                  ("USDMYR", "fx"), ("USDPHP", "fx"), ("USDSGD", "fx"),
                  ("USDKRW", "fx")]),
    ("风险与商品", [("VIX", "fx"), ("USHY", "spread"), ("BRENT", "fx"),
              ("WTI", "fx"), ("HHGAS", "fx"), ("COPPER", "fx")]),
    ("美国月度", [("CPILFESL", "yoy"), ("PCEPILFE", "yoy"), ("UNRATE", "rate")]),
]

LABEL_OVERRIDE = {"CPILFESL": "美国核心 CPI 指数", "PCEPILFE": "美国核心 PCE 指数"}
_FRED_BY_NAME = {name: fid for fid, name in FRED_MAP.items()}


def _meta(series):
    return SERIES.get(series) or REGIONAL_FX.get(series) or {}


def _label(series):
    return LABEL_OVERRIDE.get(series) or _meta(series).get("label") or series


def _fmt_value(series, value):
    try:
        return _meta(series)["fmt"].format(value)
    except Exception as exc:  # noqa: BLE001 — 缺 fmt 就用默认两位
        log.debug("macro_market.fmt_fallback", series=series, error=str(exc))
        return "%.2f" % value


def _hist(series, limit=420):
    """最新在前的 [(date, float)]；读库失败返回 []。"""
    try:
        rows = store.market_history(series, limit=limit)
    except Exception as exc:  # noqa: BLE001
        log.warn("macro_market.history_read_failed", series=series, error=str(exc))
        return []
    out = []
    for d, v in rows or []:
        try:
            out.append((date.fromisoformat(str(d)[:10]), float(v)))
        except (TypeError, ValueError):
            continue
    out.sort(reverse=True)
    return out


def _at(hist, cutoff):
    """hist 最新在前：取日期 <= cutoff 的最新值。"""
    for d, v in hist:
        if d <= cutoff:
            return v
    return None


def _bp_text(diff):
    bp = int(round(diff * 100))
    return "0bp" if bp == 0 else "%+dbp" % bp


def _pct_text(pct):
    return None if pct is None else "%+.2f%%" % pct


def _chg_text(kind, v0, old):
    if old is None or old == 0:
        return None
    if kind in ("rate", "spread"):
        return _bp_text(v0 - old)
    return _pct_text((v0 / old - 1.0) * 100.0)


def _yoy(hist, d0, v0):
    for d, v in hist:
        if d.year == d0.year - 1 and d.month == d0.month and v:
            return (v0 / v - 1.0) * 100.0
    return None


def _make_row(series, kind, idx, hist):
    if not hist:
        return None
    d0, v0 = hist[0]
    meta = _meta(series)
    monthly = (meta.get("freq") or "D") == "M"
    row = {"id": "M%d" % idx, "kind": "market", "series": series,
           "label": _label(series), "value": v0,
           "value_text": _fmt_value(series, v0), "date": d0.isoformat(),
           "freq": "M" if monthly else "D", "kind_hint": kind,
           "url": ("https://fred.stlouisfed.org/series/" + _FRED_BY_NAME[series]
                   if series in _FRED_BY_NAME else "")}
    if not monthly:
        w = _at(hist, d0 - timedelta(days=7))
        m = _at(hist, d0 - timedelta(days=30))
        row["chg_1w"] = _chg_text(kind, v0, w)
        row["chg_1m"] = _chg_text(kind, v0, m)
        bits = ["市场数据", "%s（%s）= %s" % (row["label"], series, row["value_text"]),
                "观测日 %s" % d0.isoformat()]
        if row["chg_1w"]:
            bits.append("1周 %s" % row["chg_1w"])
        if row["chg_1m"]:
            bits.append("1月 %s" % row["chg_1m"])
        row["text"] = " | ".join(bits)
        return row

    # 月频：同比（指数类）或较上月
    prev = hist[1] if len(hist) > 1 else None
    mom = _chg_text("rate" if kind == "rate" else "fx", v0, prev[1]) if prev else None
    if kind == "yoy":
        y = _yoy(hist, d0, v0)
        row["yoy"] = None if y is None else round(y, 2)
        row["yoy_text"] = _pct_text(y) if y is not None else None
        row["mom_text"] = mom
        bits = ["市场数据", "%s（%s）指数 = %s" % (row["label"], series, row["value_text"]),
                "观测月 %s" % d0.isoformat()[:7]]
        if row["yoy_text"]:
            bits.append("同比 %s" % row["yoy_text"])
        if mom:
            bits.append("较上月 %s" % mom)
    else:
        row["yoy_text"] = None
        row["mom_text"] = mom
        bits = ["市场数据", "%s（%s）= %s" % (row["label"], series, row["value_text"]),
                "观测月 %s" % d0.isoformat()[:7]]
        if mom:
            bits.append("较上月 %s" % mom)
    row["text"] = " | ".join(bits)
    return row


def build_market_evidence():
    """返回 M# 证据行（按 GROUPS 顺序 → 稳定编号）。无数据返回 []。"""
    rows = []
    for group, specs in GROUPS:
        for series, kind in specs:
            hist = _hist(series)
            if not hist:
                continue
            row = _make_row(series, kind, len(rows) + 1, hist)
            if row:
                row["group"] = group
                rows.append(row)
    return rows


def snapshot_markdown(rows=None):
    """《本周市场快照》Markdown 两表（日频/周频 + 月频）。无数据返回 ""。"""
    rows = build_market_evidence() if rows is None else rows
    if not rows:
        return ""
    daily = [r for r in rows if r.get("freq") != "M"]
    monthly = [r for r in rows if r.get("freq") == "M"]
    out = ["## 本周市场快照", ""]
    if daily:
        out.append("| 指标 | 最新 | 1 周变动 | 1 月变动 | 观测日 |")
        out.append("|---|---:|---:|---:|---|")
        for r in daily:
            out.append("| %s（%s） | %s | %s | %s | %s |" % (
                r["label"], r["series"], r["value_text"],
                r.get("chg_1w") or "—", r.get("chg_1m") or "—", r["date"]))
        out.append("")
    if monthly:
        out.append("| 月频指标 | 最新 | 同比 / 较上月 | 观测月 |")
        out.append("|---|---:|---:|---|")
        for r in monthly:
            chg = r.get("yoy_text") and ("同比 " + r["yoy_text"]) or (
                ("较上月 " + r["mom_text"]) if r.get("mom_text") else "—")
            out.append("| %s（%s） | %s | %s | %s |" % (
                r["label"], r["series"], r["value_text"], chg, r["date"][:7]))
        out.append("")
    out.append("注：利率与利差为百分点变化（bp，1bp=0.01 个百分点），汇率、波动率与商品为涨跌幅（%）；"
               "日频序列取最新交易日，月频序列为最新月份值。数据来自 FRED、ECB、Frankfurter 公开接口。")
    return "\n".join(out)


if __name__ == "__main__":
    import sys
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    rs = build_market_evidence()
    print("market evidence:", len(rs))
    for r in rs:
        print("[%s] %s" % (r["id"], r["text"]))
