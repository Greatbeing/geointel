"""10+3 宏观看板：风险信号、区域汇率、硬数据与年度指标表。"""
import html
import json
import math
import os
import re

from .markdown import md2html
from .shell import href

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_OUT = os.path.join(ROOT, "out")


def _load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {}


COUNTRY_NAMES_ZH = {
    "bn": "文莱", "kh": "柬埔寨", "id": "印度尼西亚", "la": "老挝",
    "my": "马来西亚", "mm": "缅甸", "ph": "菲律宾", "sg": "新加坡",
    "th": "泰国", "vn": "越南", "cn": "中国内地", "hk": "中国香港",
    "jp": "日本", "kr": "韩国",
}
SCOPE_ZH_CANON = "10+3：东盟十国加中国、日本、韩国（13 个成员），另单列中国香港经济体"
_SCOPE_OLD_RE = re.compile(r"ASEAN\+3[：:][^·\n]*?14 个经济体[^·\n]*")


def _normalize_scope(text):
    """旧周报里写死的范围口径（ASEAN+3…14 个经济体）统一为 10+3 口径。

    历史报告正文保留原样，只把「范围」这一行归一，避免同站点两套说法。
    """
    return _SCOPE_OLD_RE.sub(SCOPE_ZH_CANON, text or "")


def _macro_risk_panel():
    """区域宏观风险信号：把汇率变动翻译成判定，不是又一张水平表。

    判定规则（明示、确定性）：
    - 1月变动 |Δ|>=2% 且方向一致：标记「波动」；
    - 3月变动 |Δ|>=4% 且为贬值方向：标记「压力」；
    - 3月变动 |Δ|>=6%：标记「贬值压力」。
    证据列引用当期报告的核心判断编号（[E#]），读的人能顺着查依据。
    """
    try:
        import market_collect
        latest = market_collect.regional_panel()
    except Exception:  # noqa: BLE001 — 数据缺失不阻断页面
        return ""
    if not latest or "区域汇率" in latest and "|" not in latest:
        return ""
    rows = []
    for line in latest.split("\n"):
        if not line.startswith("|") or "---" in line or "货币" in line:
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 6:
            continue
        name, val, day, w1, m1, m3 = cells[:6]

        def pct(x):
            try:
                return float(x.replace("%", "").replace("+", ""))
            except ValueError:
                return None
        m1v, m3v = pct(m1), pct(m3)
        signals, meanings = [], []
        if m1v is not None and abs(m1v) >= 2:
            signals.append("波动")
            meanings.append("1 个月变动超 2%")
        # regional_panel 的变动是 USD/X：正值=美元升值=本币贬值（对本国是压力）
        if m3v is not None and m3v >= 4:
            signals.append("本币压力")
            meanings.append("3 个月对美元贬值超 4%")
        elif m3v is not None and m3v >= 6:
            signals.append("贬值压力")
            meanings.append("3 个月对美元贬值超 6%")
        rows.append((name, val, day, w1, m1, m3, signals, meanings))
    if not rows:
        return ""
    out = ['<div class="macro-table-wrap" role="region" aria-label="区域宏观风险信号" tabindex="0">',
           '<table><thead><tr><th>经济体</th><th>最新</th><th>1周</th><th>1月</th>'
           '<th>3月</th><th>信号</th><th>含义</th></tr></thead><tbody>']
    for name, val, day, w1, m1, m3, signals, meanings in rows:
        sig = " ".join(signals) if signals else "—"
        mean = "；".join(meanings) if meanings else "变动在阈值内"
        cls = ' class="risk-high"' if signals else ""
        out.append("<tr%s><th scope=\"row\">%s</th><td>%s</td><td>%s</td><td>%s</td>"
                   "<td>%s</td><td>%s</td><td>%s</td></tr>"
                   % (cls, html.escape(name), html.escape(val), html.escape(w1),
                      html.escape(m1), html.escape(m3), html.escape(sig),
                      html.escape(mean)))
    out.append("</tbody></table></div>")
    out.append('<p class="note">信号由确定性阈值判定（1月 |Δ|≥2%、3月贬值 ≥4% 记压力、'
               '≥6% 记贬值压力），不是主观判断；依据见当期报告核心判断的证据编号。'
               '区域汇率数据截至各序列最新观测日。</p>')
    return "".join(out)


def _macro_fx_panel():
    """10+3 区域汇率：六种区域货币对美元的最新值与前 1 周/1 月/3 月变动。

    区域监测里最该有的高频数据；原先只在每日简报里，宏观页反而看不到。
    数据缺失或过期时由采集层标注，绝不编数。
    """
    try:
        import market_collect
        md = market_collect.regional_panel()
    except Exception:  # noqa: BLE001 — 面板缺失不阻断页面，也不留空标题
        return ""
    if not md or md.strip() in ("区域汇率暂无更新。", ""):
        return ""  # 无数据就整节不出现，不留一个空标题
    return md2html(md)


def _macro_market_panel():
    """硬数据面板：复用简报同款仪表条，过期数据由采集层标注，不编数字。"""
    try:
        import market_collect
        md = market_collect.dashboard_strip()
    except Exception:  # noqa: BLE001 — 数据缺失不阻断研究台
        return '<p class="note">市场数据暂无更新。</p>'
    if "暂无更新" in md:
        return '<p class="note">市场数据暂无更新。</p>'
    return md2html(md, demote=True)


def _macro_indicator_panel(path=None, out_dir=None):
    """10+3 年度指标：紧凑口径表 + 数据表（不再逐指标铺卡片）。"""
    path = path or os.path.join(out_dir or DEFAULT_OUT, "macro", "indicators.json")
    snapshot = _load_json(path) or {}
    countries = snapshot.get("countries") or {}
    definitions = snapshot.get("indicators") or {}
    try:
        import macro_collect
        default_definitions = macro_collect.INDICATORS
    except ImportError:
        default_definitions = {}

    keys = ("gdp_growth", "inflation", "current_account", "reserves_months",
            "unemployment", "government_debt")
    labels = {
        "gdp_growth": "实际 GDP 增速", "inflation": "CPI 通胀",
        "current_account": "经常账户余额", "reserves_months": "储备覆盖进口",
        "unemployment": "失业率", "government_debt": "中央政府债务",
    }
    order = ("BN", "KH", "ID", "LA", "MY", "MM", "PH", "SG", "TH", "VN",
             "CN", "HK", "JP", "KR")
    economy_total = len(order)

    def valid_observations(row):
        valid = []
        if not isinstance(row, dict):
            return valid
        for obs in row.get("observations") or []:
            if not isinstance(obs, dict):
                continue
            try:
                year, value = int(obs.get("year")), float(obs.get("value"))
            except (TypeError, ValueError):
                continue
            if 1900 <= year <= 2200 and math.isfinite(value):
                valid.append((year, value))
        return valid

    def display_time(value):
        if not value:
            return "未知"
        text = str(value)
        if text.endswith("Z"):
            return text[:-1].replace("T", " ") + " UTC"
        return text.replace("T", " ")

    # --- 口径表：指标 / 定义 / 单位 / 覆盖 / 最新年份 ---
    spec_rows = []
    headers = ['<th scope="col">经济体</th>']
    for key in keys:
        spec = dict(default_definitions.get(key) or {})
        saved = definitions.get(key) or {}
        if isinstance(saved, dict):
            spec.update(saved)
        label = spec.get("label") or labels[key]
        unit = spec.get("unit") or ""
        definition = (spec.get("definition_zh") or spec.get("definition")
                      or "指标定义暂缺。")
        covered, years = [], []
        for code in order:
            row = ((countries.get(code) or {}).get("indicators") or {}).get(key) or {}
            valid = valid_observations(row)
            if valid:
                covered.append(code)
                years.append(max(y for y, _ in valid))
        year_text = "—"
        if years:
            lo, hi = min(years), max(years)
            year_text = str(lo) if lo == hi else "%d–%d" % (lo, hi)
        spec_rows.append(
            "<tr><th scope=\"row\">%s</th><td>%s</td><td>%s</td>"
            "<td>%d/%d</td><td>%s</td></tr>"
            % (html.escape(label), html.escape(definition), html.escape(unit or "—"),
               len(covered), economy_total, html.escape(year_text)))
        # 表头单行：只放指标名，单位已在上方口径表，避免两行表头
        headers.append('<th scope="col">%s</th>' % html.escape(label))
    headers.append('<th scope="col">主观测年</th>')

    caliber_table = (
        '<div class="macro-table-wrap" role="region" aria-label="指标口径表" tabindex="0">'
        '<table><thead><tr><th scope="col">指标</th><th scope="col">定义</th>'
        '<th scope="col">单位</th><th scope="col">覆盖</th>'
        '<th scope="col">最新观测年</th></tr></thead><tbody>%s</tbody></table></div>'
        % "".join(spec_rows))

    # --- 数据表：经济体 × 指标（年份只在偏离主观测年时标出，避免整列重复 2025）---
    body_rows = []
    for code in order:
        country = countries.get(code) or {}
        name = country.get("name") or COUNTRY_NAMES_ZH.get(code.lower(), code)
        # 主观测年 = 该经济体各指标最新观测年的众数
        tally = {}
        for key in keys:
            row = (country.get("indicators") or {}).get(key) or {}
            valid = valid_observations(row)
            if valid:
                y = max(v[0] for v in valid)
                tally[y] = tally.get(y, 0) + 1
        modal_year = max(tally, key=lambda y: tally[y]) if tally else None
        cells = ['<th scope="row">%s</th>' % html.escape(name)]
        for key in keys:
            row = (country.get("indicators") or {}).get(key) or {}
            valid = valid_observations(row)
            if not valid:
                cells.append('<td><span>—</span></td>')
                continue
            year, value = max(valid, key=lambda pair: pair[0])
            digits = row.get("digits", 1)
            try:
                value_text = ("%%.%df" % max(0, min(4, int(digits)))) % value
            except (TypeError, ValueError):
                value_text = "%.1f" % value
            stale = row.get("status") == "stale"
            # 只有偏离主观测年或沿用旧值时才显示年份，其余格保持干净
            mark = ""
            if stale or (modal_year is not None and year != modal_year):
                mark = '<small>%d%s</small>' % (year, "†" if stale else "")
            cells.append('<td><span>%s</span>%s</td>' % (html.escape(value_text), mark))
        cells.append('<td><span>%s</span></td>'
                     % (html.escape(str(modal_year)) if modal_year else "—"))
        body_rows.append("<tr>%s</tr>" % "".join(cells))

    refresh = snapshot.get("refresh") or {}
    source = snapshot.get("source") or {}
    status_map = {"ok": "完整", "partial": "部分更新", "failed": "更新失败"}
    status = status_map.get(refresh.get("status"), "状态未知")
    checked = display_time(refresh.get("attempted_at") or source.get("retrieved_at"))

    return (
        caliber_table
        + '<div class="macro-table-wrap macro-num" role="region" aria-label="10+3 年度宏观指标表" tabindex="0">'
        '<table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>'
        % ("".join(headers), "".join(body_rows))
        + '<p class="note">每格只显示数值，观测年统一标在行尾「主观测年」；只有偏离该年的'
        '指标才在格内标出年份（如旧数据），† 表示本轮抓取失败、沿用上次成功值。年度序列不是实时数据，'
        '各经济体最新年份不同，不能当作同年横截面比较。— 表示当前无可用观测，不代表零；中央政府债务指标覆盖有限。'
        '数据源 World Bank Indicators API，最近一轮抓取 %s（%s），'
        '指标代码与原始接口见 <a href="%s">方法论</a>。</p>'
        % (html.escape(checked), html.escape(status), href("/methodology.html"))
    )

def _macro_country_coverage_panel(material):
    coverage = (material or {}).get("country_coverage") or {}
    order = ("BN", "KH", "ID", "LA", "MY", "MM", "PH", "SG", "TH", "VN", "CN", "HK", "JP", "KR")
    rows = []
    for code in order:
        key = code.lower()
        entry = coverage.get(key) or {}
        count = int(entry.get("count") or 0)
        latest = entry.get("latest") or "—"
        rows.append('<li>%s<strong>%d</strong><small>近 45 日宏观信号 · 最近 %s</small></li>'
                    % (html.escape(COUNTRY_NAMES_ZH.get(key, code)), count, html.escape(latest)))
    return ('<ul class="macro-coverage">%s</ul>' % "".join(rows) +
            '<p class="note">按公开情报标题/摘要的宏观词规则统计，不代表该国风险评级或监测完整度；'
            '未命中表示当前筛选窗口内没有可识别条目。</p>')


