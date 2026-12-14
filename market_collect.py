#!/usr/bin/env python3
"""market_collect.py — 市场硬数据抓取（Week 2）。

零依赖，只用标准库。来源全部是公开、无 key 的：
  - FRED fredgraph.csv（美联储利率、美债收益率、汇率、美元指数）
  - ECB eurofxref-daily.xml（欧元参考汇率；FRED 汇率失败时的备用）
  - Frankfurter API（ECB 口径的公开汇率 JSON；备用）
抓到的数据写入 intel.db 的 market_series 表（见 store.py）。
不编造数据：某个源不通就跳过并报告，绝不拿旧值冒充新值。

用法：
  python3 market_collect.py [--days 35] [--prune-days 180]
  python3 market_collect.py --check        # 只测三个源通不通，不写库
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import store  # noqa: E402

UA = {"User-Agent": "curl/7.81.0"}
FX_FRESH_BDAYS = 2
TIMEOUT = 30
# FRED 有 20+ 个序列，顺序抓最坏会超过 systemd 的 TimeoutStartSec=300。
# 并发 + 单源重试 + 总 deadline：到点没抓完的源记 failed，库里的旧值保留。
SOURCE_RETRIES = 3
SOURCE_BACKOFF = 1.5
MAX_WORKERS = 8
DEFAULT_DEADLINE = 240.0
DEADLINE_CAP = 270.0
DEADLINE_ENV = "GEOINTEL_MARKET_DEADLINE"

# series: 中文名 / 单位 / 显示格式 / 来源
SERIES = {
    "DFF":      {"label": "美联邦基金利率", "unit": "%",    "fmt": "{:.2f}%",  "kind": "fred"},
    "DGS2":     {"label": "美债 2 年收益率", "unit": "%",    "fmt": "{:.2f}%",  "kind": "fred"},
    "DGS10":    {"label": "美债 10 年收益率", "unit": "%",   "fmt": "{:.2f}%",  "kind": "fred"},
    "US210":    {"label": "美债 2–10 年利差", "unit": "pp",  "fmt": "{:+.2f}pp", "kind": "derived"},
    "USDCNY":   {"label": "美元/人民币", "unit": "",         "fmt": "{:.2f}",   "kind": "fred"},
    "EURUSD":   {"label": "欧元/美元", "unit": "",           "fmt": "{:.4f}",   "kind": "fred"},
    "USDJPY":   {"label": "美元/日元", "unit": "",           "fmt": "{:.1f}",   "kind": "fred"},
    "DTWEXBGS": {"label": "美元广义指数", "unit": "",         "fmt": "{:.1f}",   "kind": "fred"},
    # 月度物价指数（FRED，发布滞后约半个月）：存指数水平，触发器用同比/环比增速时再算
    "CPILFESL": {"label": "核心 CPI 指数", "unit": "",        "fmt": "{:.1f}",   "kind": "fred", "freq": "M"},
    "PCEPILFE": {"label": "核心 PCE 指数", "unit": "",        "fmt": "{:.1f}",   "kind": "fred", "freq": "M"},
    # ---- G1 全球宏观主干（FRED 免 key，日频）----
    "ECBDFR":   {"label": "欧央行存款便利利率", "unit": "%", "fmt": "{:.2f}%",  "kind": "fred"},
    "BRENT":    {"label": "布伦特原油", "unit": "$/bbl",    "fmt": "{:.1f}",   "kind": "fred"},
    "WTI":      {"label": "WTI 原油", "unit": "$/bbl",      "fmt": "{:.1f}",   "kind": "fred"},
    "HHGAS":    {"label": "亨利港天然气", "unit": "$/MMBtu", "fmt": "{:.2f}",   "kind": "fred"},
    "USHY":     {"label": "美国高收益债利差", "unit": "pp",  "fmt": "{:.2f}pp", "kind": "fred"},
    "VIX":      {"label": "VIX 波动率", "unit": "",         "fmt": "{:.1f}",   "kind": "fred"},
    # 月频（OECD 口径，滞后约 1–2 个月）：只做背景，不用于子预测结算
    "DE10Y":    {"label": "德国 10 年国债", "unit": "%",    "fmt": "{:.2f}%",  "kind": "fred", "freq": "M"},
    "JP10Y":    {"label": "日本 10 年国债", "unit": "%",    "fmt": "{:.2f}%",  "kind": "fred", "freq": "M"},
    "COPPER":   {"label": "铜价（月均）", "unit": "$/t",    "fmt": "{:.0f}",   "kind": "fred", "freq": "M"},
    # ---- A3 预期类（FRED 免 key）：市场隐含通胀、实际利率、期限溢价；失业率月频只作背景 ----
    "T10YIE":   {"label": "10 年盈亏平衡通胀", "unit": "%", "fmt": "{:.2f}%",  "kind": "fred"},
    "DFII10":   {"label": "10 年实际利率（TIPS）", "unit": "%", "fmt": "{:.2f}%", "kind": "fred"},
    "TP10":     {"label": "10 年期限溢价（Kim-Wright）", "unit": "%", "fmt": "{:.2f}%", "kind": "fred", "freq": "W"},
    "UNRATE":   {"label": "美国失业率", "unit": "%",        "fmt": "{:.1f}%",  "kind": "fred", "freq": "M"},
}

# 可用于子预测自动结算的序列：日频才行（结算回看 STALE_DAYS=7 天，月频会无法结算）
# 周频（如 Kim-Wright 期限溢价，滞后约 1 周）同样只作背景
FORECASTABLE = tuple(k for k, v in SERIES.items() if v.get("freq") not in ("M", "W"))

# FRED 代码 -> 内部序列名
FRED_MAP = {
    "DFF": "DFF", "DGS2": "DGS2", "DGS10": "DGS10",
    "DEXCHUS": "USDCNY", "DEXUSEU": "EURUSD", "DEXJPUS": "USDJPY",
    "DTWEXBGS": "DTWEXBGS",
    "CPILFESL": "CPILFESL", "PCEPILFE": "PCEPILFE",
    "ECBDFR": "ECBDFR", "DCOILBRENTEU": "BRENT", "DCOILWTICO": "WTI",
    "DHHNGSP": "HHGAS", "BAMLH0A0HYM2": "USHY", "VIXCLS": "VIX",
    "IRLTLT01DEM156N": "DE10Y", "IRLTLT01JPM156N": "JP10Y", "PCOPPUSDM": "COPPER",
    "T10YIE": "T10YIE", "DFII10": "DFII10", "THREEFYTP10": "TP10", "UNRATE": "UNRATE",
}

# 10+3 区域汇率（美元兑东盟货币等）：FRED 没有这些序列，走 Frankfurter/ECB 口径的免 key 接口。
# USDCNY / USDJPY 已在 SERIES 里，不重复登记。
REGIONAL_FX = {
    "USDIDR": {"ccy": "IDR", "label": "美元/印尼盾", "unit": "", "fmt": "{:.0f}"},
    "USDTHB": {"ccy": "THB", "label": "美元/泰铢", "unit": "", "fmt": "{:.2f}"},
    "USDMYR": {"ccy": "MYR", "label": "美元/林吉特", "unit": "", "fmt": "{:.4f}"},
    "USDPHP": {"ccy": "PHP", "label": "美元/比索", "unit": "", "fmt": "{:.2f}"},
    "USDSGD": {"ccy": "SGD", "label": "美元/新加坡元", "unit": "", "fmt": "{:.4f}"},
    "USDKRW": {"ccy": "KRW", "label": "美元/韩元", "unit": "", "fmt": "{:.0f}"},
}

# 仪表条上展示的序列（按行分组）
DASHBOARD_ROWS = [
    ["DFF", "DGS2", "DGS10", "US210"],
    ["USDCNY", "EURUSD", "USDJPY", "DTWEXBGS"],
    ["ECBDFR", "BRENT", "USHY", "VIX"],
]


def _get(url, timeout=TIMEOUT):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def parse_fred_csv(text):
    """解析 fredgraph.csv。返回 [(date, value)]，跳过缺失值（'.'）。
    表头可能是 observation_date,<id> 或 DATE,VALUE。"""
    rows = []
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if len(lines) < 2:
        return rows
    for ln in lines[1:]:
        parts = ln.split(",")
        if len(parts) < 2:
            continue
        d, v = parts[0].strip(), parts[1].strip()
        if v in ("", "."):
            continue
        try:
            rows.append((d, float(v)))
        except ValueError:
            continue
    return rows


def parse_ecb_xml(text):
    """解析 eurofxref-daily.xml。返回 (date, {currency: rate})。"""
    root = ET.fromstring(text)
    date_s, rates = None, {}
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if tag == "Cube" and "time" in el.attrib:
            date_s = el.attrib["time"]
        elif tag == "Cube" and "currency" in el.attrib and "rate" in el.attrib:
            try:
                rates[el.attrib["currency"]] = float(el.attrib["rate"])
            except ValueError:
                pass
    return date_s, rates


def parse_frankfurter(text):
    """解析 Frankfurter JSON。返回 (date, {currency: rate})，base=USD。"""
    d = json.loads(text)
    return d.get("date"), {k: float(v) for k, v in (d.get("rates") or {}).items()}


def parse_frankfurter_range(text):
    """解析 Frankfurter 区间 JSON。返回 {date: {currency: rate}}，base=USD。
    容错：坏行/坏值/未知结构一律跳过，绝不抛给调用方。"""
    try:
        d = json.loads(text)
    except Exception:  # noqa: BLE001
        return {}
    if not isinstance(d, dict):
        return {}
    raw = d.get("rates")
    if not isinstance(raw, dict):
        return {}
    out = {}
    for day, rates in raw.items():
        if not isinstance(day, str) or not isinstance(rates, dict):
            continue
        try:
            date.fromisoformat(day)
        except ValueError:
            continue
        clean = {}
        for ccy, v in rates.items():
            try:
                clean[str(ccy)] = float(v)
            except (TypeError, ValueError):
                continue
        if clean:
            out[day] = clean
    return out


def _deadline_seconds():
    """本轮抓取总预算秒数；上限压到 270，给 systemd 的 300 秒留余量。"""
    raw = os.environ.get(DEADLINE_ENV, "").strip()
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_DEADLINE
    return max(30.0, min(value, DEADLINE_CAP))


def _fetch_fred_with_retry(series_id, start, end, deadline):
    """单个 FRED 序列的抓取：最多 SOURCE_RETRIES 次，指数退避，受总 deadline 约束。

    返回 (rows, error)：成功时 error 为 None；空数据按错误返回，由调用方记 failed。
    """
    last = None
    for attempt in range(SOURCE_RETRIES):
        if time.monotonic() >= deadline:
            return None, last or TimeoutError("总 deadline 用尽，未抓取")
        try:
            return fetch_fred(series_id, start, end), None
        except Exception as e:  # noqa: BLE001 — 重试耗尽后再记 failed
            last = e
            if attempt + 1 < SOURCE_RETRIES:
                time.sleep(min(SOURCE_BACKOFF * (2 ** attempt), 8.0))
    return None, last


def fetch_frankfurter_range(start, end, symbols, timeout=TIMEOUT):
    url = (f"https://api.frankfurter.dev/v1/{start}..{end}"
           f"?base=USD&symbols={','.join(symbols)}")
    return _get(url, timeout=timeout).decode("utf-8", "replace")


def fetch_fred(series_id, start, end):
    url = (f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
           f"&cosd={start}&coed={end}")
    return parse_fred_csv(_get(url).decode("utf-8", "replace"))


def fetch_ecb(timeout=TIMEOUT):
    text = _get("https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml",
                timeout=timeout).decode("utf-8", "replace")
    return parse_ecb_xml(text)


def fetch_frankfurter(timeout=TIMEOUT):
    text = _get("https://api.frankfurter.dev/v1/latest?base=USD&symbols=CNY,EUR,JPY",
                timeout=timeout).decode("utf-8", "replace")
    return parse_frankfurter(text)


def derive_spread(rows):
    """从 DGS2/DGS10 行派生 2–10 年利差行（同一日期相减）。"""
    by_date = {}
    for r in rows:
        if r["series"] in ("DGS2", "DGS10"):
            by_date.setdefault(r["date"], {})[r["series"]] = r["value"]
    out = []
    for d in sorted(by_date):
        pair = by_date[d]
        if "DGS2" in pair and "DGS10" in pair:
            out.append({"series": "US210", "date": d,
                        "value": round(pair["DGS10"] - pair["DGS2"], 4),
                        "source": "FRED-derived"})
    return out


def collect(days=35, backfill_months=False):
    """抓一轮。返回 (rows, failed)，rows 为待写入 market_series 的行。

    backfill_months=True 时，月度序列若库里的月份不连续（首抓被截断），
    回溯到 24 个月重抓，保证“正好早 12 个月”的那个点存在。"""
    today = date.today()
    start = (today - timedelta(days=days)).isoformat()
    end = today.isoformat()
    rows, failed = [], []
    deadline = time.monotonic() + _deadline_seconds()

    # 1. FRED：利率 + 汇率 + 美元指数；并发抓取，单源重试，受总 deadline 约束
    jobs = {}
    with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(FRED_MAP))) as pool:
        for fred_id, name in FRED_MAP.items():
            span = 730 if backfill_months else 420
            s0 = (today - timedelta(days=max(days, span))).isoformat() \
                if SERIES.get(name, {}).get("freq") == "M" else start
            jobs[pool.submit(_fetch_fred_with_retry, fred_id, s0, end, deadline)] = (
                fred_id, name)
        for future in as_completed(jobs):
            fred_id, name = jobs[future]
            got, err = future.result()
            if err is not None:
                failed.append(f"FRED/{fred_id}: {err}")
                continue
            if not got:
                failed.append(f"FRED/{fred_id}: 空数据")
                continue
            for d, v in got:
                rows.append({"series": name, "date": d, "value": v, "source": "FRED"})

    # 2. 2–10 年利差（派生）：同一日期 DGS10 − DGS2
    rows.extend(derive_spread(rows))

    # 3. 汇率备用：FRED 没给出的 FX 序列才用 ECB / Frankfurter 补
    fred_fx_newest = {}
    for r in rows:
        if r["series"] in ("USDCNY", "EURUSD", "USDJPY"):
            if r["date"] > fred_fx_newest.get(r["series"], ""):
                fred_fx_newest[r["series"]] = r["date"]
    # 只有足够新（≤ FX_FRESH_BDAYS 个工作日）的 FRED 汇率才算“已有”，否则仍去备用源取最新一天
    have_fx = {n for n, d in fred_fx_newest.items()
               if business_days_between(date.fromisoformat(d), today) <= FX_FRESH_BDAYS}
    # 备用源与区域汇率共用剩余预算，避免 FRED 已用满时整体超过 300 秒
    remaining = deadline - time.monotonic()
    fallback_timeout = max(3.0, min(float(TIMEOUT), remaining))
    if len(have_fx) < 3 and remaining > 1:
        fx = {}
        try:
            ecb_date, ecb = fetch_ecb(timeout=fallback_timeout)
            if ecb_date and "USD" in ecb and "CNY" in ecb:
                fx["USDCNY"] = (ecb_date, ecb["CNY"] / ecb["USD"], "ECB")
            if ecb_date and "USD" in ecb:
                fx["EURUSD"] = (ecb_date, ecb["USD"], "ECB")  # ECB 报价为 1 EUR 兑多少 USD，本身就是 EURUSD
            if ecb_date and "USD" in ecb and "JPY" in ecb:
                fx["USDJPY"] = (ecb_date, ecb["JPY"] / ecb["USD"], "ECB")
        except Exception as e:  # noqa: BLE001
            failed.append(f"ECB: {e}")
        if len(fx) < 3:
            try:
                f_date, f_rates = fetch_frankfurter(timeout=fallback_timeout)
                if f_date:
                    if "CNY" in f_rates:
                        fx.setdefault("USDCNY", (f_date, f_rates["CNY"], "Frankfurter"))
                    if "EUR" in f_rates:
                        fx.setdefault("EURUSD", (f_date, 1.0 / f_rates["EUR"], "Frankfurter"))
                    if "JPY" in f_rates:
                        fx.setdefault("USDJPY", (f_date, f_rates["JPY"], "Frankfurter"))
            except Exception as e:  # noqa: BLE001
                failed.append(f"Frankfurter: {e}")
        for name in ("USDCNY", "EURUSD", "USDJPY"):
            if name not in have_fx and name in fx:
                d, v, src = fx[name]
                if d <= fred_fx_newest.get(name, ""):
                    continue  # 备用源不比 FRED 新，不重复写
                rows.append({"series": name, "date": d, "value": round(v, 6), "source": src})
        missing = [n for n in ("USDCNY", "EURUSD", "USDJPY")
                   if n not in have_fx and n not in fx]
        if missing:
            failed.append(f"FX 备用源也未补上：{', '.join(missing)}")
    elif len(have_fx) < 3:
        failed.append("deadline: 跳过 FX 备用源")

    # 4. 10+3 区域汇率：FRED 没有，走 Frankfurter 区间（免 key）。失败只记 failed，不挡主流程。
    remaining = deadline - time.monotonic()
    if remaining <= 1:
        failed.append("deadline: 跳过区域汇率")
    else:
        reg_rows, reg_failed = collect_regional(
            days=max(days, 120), timeout=max(3.0, min(float(TIMEOUT), remaining)))
        rows.extend(reg_rows)
        failed.extend(reg_failed)
    return rows, failed


def collect_regional(days=120, fetch=None, timeout=None):
    """抓区域汇率区间并转成 market_series 行。返回 (rows, failed)，永不抛异常。

    fetch 是注入点：callable(start, end, symbols) -> JSON 文本，单测传假数据即可离线验证。
    """
    today = date.today()
    start = (today - timedelta(days=days)).isoformat()
    end = today.isoformat()
    symbols = [v["ccy"] for v in REGIONAL_FX.values()]
    try:
        if fetch is None:
            text = fetch_frankfurter_range(start, end, symbols,
                                           timeout=timeout or TIMEOUT)
        else:
            text = fetch(start, end, symbols)
    except Exception as e:  # noqa: BLE001
        return [], [f"Frankfurter-range: {e}"]
    by_date = parse_frankfurter_range(text)
    if not by_date:
        return [], ["Frankfurter-range: 空数据"]
    series_by_ccy = {v["ccy"]: k for k, v in REGIONAL_FX.items()}
    rows = []
    for day in sorted(by_date):
        for ccy, v in sorted(by_date[day].items()):
            name = series_by_ccy.get(ccy)
            if name:
                rows.append({"series": name, "date": day, "value": v,
                             "source": "Frankfurter"})
    return rows, []


def fx_changes(series, windows=(7, 30, 90)):
    """各窗口涨跌幅 %：最新值相对「至少 N 个日历日以前」那条观测的变动。
    历史不够（找不到足够旧的点）时该窗口为 None。库空返回全 None，不抛异常。"""
    out = {"%dd" % n: None for n in windows}
    try:
        hist = store.market_history(series, limit=220)
    except Exception:  # noqa: BLE001
        return out
    if len(hist) < 2:
        return out
    try:
        newest_date = date.fromisoformat(hist[0][0])
        newest_v = float(hist[0][1])
    except (ValueError, TypeError):
        return out
    parsed = []
    for d, v in hist:
        try:
            parsed.append((date.fromisoformat(d), float(v)))
        except (ValueError, TypeError):
            continue
    parsed.sort()
    for n in windows:
        cutoff = newest_date - timedelta(days=n)
        older = [v for d, v in parsed if d <= cutoff]
        if older:
            out["%dd" % n] = round((newest_v / older[-1] - 1.0) * 100.0, 2)
    return out


def regional_panel(max_age_days=5):
    """10+3 区域汇率面板（markdown 表）。过期数据标（旧），全空只返回一句暂无更新。"""
    latest = store.latest_market()
    today = date.today()
    rows = []
    for name, info in REGIONAL_FX.items():
        row = latest.get(name)
        if not row:
            continue
        stale = ""
        try:
            if _age(row["date"], today) > max_age_days:
                stale = "（旧）"
        except Exception:  # noqa: BLE001 — 日期坏了也别让面板崩
            stale = "（旧）"
        ch = fx_changes(name)
        fmt = lambda x: "—" if x is None else "%+.2f%%" % x  # noqa: E731
        rows.append("| %s%s | %s | %s | %s | %s | %s |" % (
            info["label"], stale, info["fmt"].format(row["value"]), row["date"],
            fmt(ch.get("7d")), fmt(ch.get("30d")), fmt(ch.get("90d"))))
    if not rows:
        return "区域汇率暂无更新。"
    return "\n".join(
        ["| 货币 | 最新 | 日期 | 1周 | 1月 | 3月 |",
         "|---|---|---|---|---|---|"] + rows)


def business_days_between(older, newer):
    """older 到 newer 之间经过的工作日数（不含周末；older 当天不计）。"""
    if newer <= older:
        return 0
    n, d = 0, older
    while d < newer:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


def _age(newest, today):
    return business_days_between(date.fromisoformat(newest), today)


def ensure_fresh(max_age_days=5):
    """保证市场数据新鲜：最新数据超过 max_age_days 天就抓一轮。
    供 digest.py 在出简报前调用（best-effort，失败不阻断简报）。
    返回 True 表示数据新鲜可用。"""
    latest = store.latest_market()
    today = date.today()
    fresh = False
    if latest:
        newest = max(v["date"] for v in latest.values())
        try:
            fresh = _age(newest, today) <= max_age_days
        except ValueError:
            fresh = False
    if not fresh:
        try:
            rows, _failed = collect()
            if rows:
                store.upsert_market(rows)
                latest = store.latest_market()
                newest = max(v["date"] for v in latest.values())
                return _age(newest, today) <= max_age_days
        except Exception:  # noqa: BLE001 — 抓取失败也不阻断简报
            return False
    return fresh


def dashboard_strip(max_age_days=5):
    """仪表条（markdown，供 digest.py 贴到简报顶部）。
    数据缺失或最新数据超过 max_age_days 个工作日时，返回一句“暂无更新”，不编数字。"""
    latest = store.latest_market()
    today = date.today()
    newest = None
    if latest:
        try:
            newest = max(v["date"] for v in latest.values())
            if _age(newest, today) > max_age_days:
                newest = None
        except ValueError:
            newest = None
    if not newest:
        return "## 核心利率 / 汇率\n市场数据暂无更新。\n"
    lines = [f"## 核心利率 / 汇率（截至 {newest}）"]
    for group in DASHBOARD_ROWS:
        parts = []
        for name in group:
            info = SERIES[name]
            row = latest.get(name)
            if row is None:
                continue
            text = f"{info['label']} {info['fmt'].format(row['value'])}"
            if row["date"] != newest:
                # 该序列比最新日期旧：把它的实际日期标出来，不冒充最新值
                text += f"（{row['date'][5:]}）"
            parts.append(text)
        if parts:
            lines.append("- " + " · ".join(parts))
    lines.append("")
    # 10+3 区域汇率面板：只有真抓到区域数据才贴整节；没有数据就不加，
    # 免得在「暂无更新」的仪表条下面再挂一遍同样的空话。
    panel = regional_panel(max_age_days=max_age_days)
    if panel != "区域汇率暂无更新。":
        lines.append("## 10+3 区域汇率")
        lines.append(panel)
        lines.append("")
    return "\n".join(lines)


def needs_backfill():
    """月度序列最近 14 个月里有没有缺月；缺了就回溯重抓。"""
    try:
        for name in SERIES:
            if SERIES[name].get("freq") != "M":
                continue
            hist = store.market_history(name, limit=14)
            months = {(d[:4], d[5:7]) for d, _v in hist}
            if len(hist) < 14:
                return True
            # 检查连续：把 (年,月) 变成序号，相邻差应为 1
            idx = sorted(int(y) * 12 + int(m) for y, m in months)
            if any(b - a != 1 for a, b in zip(idx, idx[1:])):
                return True
    except Exception:  # noqa: BLE001 — 判断失败就当需要，多抓一次无害
        return True
    return False


def main(argv=None):
    ap = argparse.ArgumentParser(description="抓取市场硬数据写入 market_series")
    ap.add_argument("--days", type=int, default=35, help="回溯天数（默认 35）")
    ap.add_argument("--prune-days", type=int, default=180, help="删除早于此天数的旧行")
    ap.add_argument("--check", action="store_true", help="只测三个源通不通，不写库")
    args = ap.parse_args(argv)

    if args.check:
        ok = []
        _end = date.today().isoformat()
        _start = (date.today() - timedelta(days=7)).isoformat()
        for label, fn in (("FRED", lambda: fetch_fred("DFF", _start, _end)),
                          ("ECB", fetch_ecb),
                          ("Frankfurter", fetch_frankfurter),
                          ("Frankfurter-range", lambda: fetch_frankfurter_range(
                              _start, _end, [v["ccy"] for v in REGIONAL_FX.values()]))):
            try:
                fn()
                ok.append(f"{label} OK")
            except Exception as e:  # noqa: BLE001
                ok.append(f"{label} FAIL: {e}")
        print("\n".join(ok))
        return 0 if all("OK" in s for s in ok) else 1

    rows, failed = collect(days=args.days, backfill_months=needs_backfill())
    n = store.upsert_market(rows) if rows else 0
    pruned = store.prune_market(days=args.prune_days)
    latest = store.latest_market()
    for name in SERIES:
        row = latest.get(name)
        if row:
            info = SERIES[name]
            print(f"{name}: {info['fmt'].format(row['value'])} ({row['date']}, {row['source']})")
    print(f"market_collect: {n} 行写入，{pruned} 行过期删除" + (f"；失败：{'; '.join(failed)}" if failed else ""))
    return 0 if rows else 2


if __name__ == "__main__":
    sys.exit(main())
