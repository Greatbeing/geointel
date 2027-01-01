#!/usr/bin/env python3
"""macro_weekly_report.py — evidence-grounded 10+3 weekly research.

The report combines the repository's curated regional intelligence with the
versioned World Bank annual-indicator snapshot. The model may interpret evidence,
but may not add unsupported facts; each source is retained in a numbered index.

Usage:
  python3 macro_weekly_report.py
  python3 macro_weekly_report.py --date 2026-12-12 --force
"""
import argparse
import json
import math
import os
import re
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "out", "macro-weekly")
DATA_PATH = os.path.join(HERE, "out", "macro", "indicators.json")
sys.path.insert(0, HERE)
import llm  # noqa: E402
import log  # noqa: E402
import macro_market  # noqa: E402
import render  # noqa: E402
from render.common import _source_name  # noqa: E402
import store  # noqa: E402

REPORT_INDICATORS = ("gdp_growth", "inflation", "current_account",
                     "reserves_months", "government_debt")
CITATION_RE = re.compile(r"\[([EDM]\d+)\]")

SYSTEM_PROMPT = """你是 10+3 区域宏观与金融稳定研究员。只使用用户提供的证据包，不能引入外部事实、数字、国别评级或预测。必须区分「材料事实」与「分析推断」；推断写出可核验的传导链，不把相关性写成因果。年度宏观指标不是实时数据，必须注明观测年份；不同经济体数据年份不一致时不得称为同一时期比较。状态 current 表示有可用观测，stale 表示采集失败但沿用旧值，no-data 表示快照没有有效观测，unavailable 表示本轮抓取失败且没有旧值，snapshot-missing 表示整份快照不存在；这些状态不能互相替代，也不能把缺失值写成零。证据分三类：[E#] 本周新闻与官方发布，[D#] World Bank 年度指标，[M#] 市场定价数据（利率与利差变动单位为 bp，汇率/波动率/商品为 %，带观测日；月频序列为指数水平，报同比或较上月）。市场数据是真实定价，可直接用于方向与幅度的论证；但不同序列观测日可能不同（日频 vs 月频），引用时必须带上观测日或观测月。每个事实段、国别判断和传导判断至少引用一个证据编号 [E#]、[D#] 或 [M#]；每个正文段落（含判断段）都必须带引用编号，不能只在标题下列无编号的句子。不确定的地方写“材料不足”。不需要显示原文链接，证据索引会由程序生成。"""
SYSTEM_PROMPT += "\n\n范围说明：10+3 指东盟十国加中国、日本、韩国，共 13 个成员；中国香港是单独列示的经济体、不是成员国家，纳入监测但不占 10+3 名额，其数据不与中国内地合并或相互替代。"

REPORT_PROMPT = """你是 10+3 区域宏观与金融稳定研究负责人，正在写一份对标顶流官方旗舰报告（AMRO《ASEAN+3 Regional Economic Outlook》、IMF《Regional Economic Outlook》、BIS 季报）的周度研究。

读者是区域央行/财政部的资深经济学家。他们要的是：(1) 一个明确的、可被证伪的中心判断；(2) 证据如何支撑它；(3) 什么会让它错；(4) 下周看什么来确认或推翻。不要写成新闻摘要或数据罗列。

证据包有三类编号：[E#] 本周新闻与官方发布；[D#] World Bank 年度指标（年度频率，观测年不同，不能当周内数据用）；[M#] 市场定价数据（利率/利差用 bp，汇率/波动率/商品用 %，带观测日；月频序列带同比或较上月）。引用只能用证据包里真实存在的编号。

严格按以下 Markdown 结构输出（不要写报告总标题，不要写证据索引，程序会自动加）：

## 本期论点
第一行：**短标题**——加粗、≤22 字、判断式、有锋芒、不写句号、不带引用编号。
  它要能单独当标题用，读者扫一眼就知道本期最要紧的判断与分歧在哪。
  例：**美元重定价压亚洲货币，BOJ 加息难救日元** / **风险定价自满，波动率被低估**
第二行另起一段：展开说明（≤70 字，带引用）——给出支撑该短标题的关键数字与事实。
随后输出一张判断记分卡表格，表头固定为 7 列（顺序不能变）：
| 编号 | 判断 | 概率 | 期限 | 证伪阈值 | 结算命题 | 证据 |
|---|---|---|---|---|---|---|
| J1 | 一句可被检验的判断（≤50 字） | 65% | 1个月 | 一个可观测的、可验证的阈值或条件 | USDJPY <= 158 @2027-01-20 | [M#][E#] |
要求：编号 J1、J2…（3–4 行）。
- 「概率」填 0–100 的整数百分比（带 %），是你认为该判断成立的概率；必须给数字，不要写高/中/低。
- 「证伪阈值」必须是可观测的（某个市场水平、某个政策动作、某类数据的方向），不能写“需继续观察”。
- 「结算命题」是一条能由单一市场序列机械判定的表达式，格式固定：`序列代码 比较符 阈值 @结算日`（比较符用 >=、<=、>、< 之一，例 `USDJPY <= 158 @2027-01-20`），或区间式 `序列代码 下限–上限 @结算日`（例 `USDCNY 6.60–6.80 @2027-03-20`）。序列代码只能用本周市场快照里的代码（DFF、DGS2、DGS10、US210、DFII10、T10YIE、TP10、ECBDFR、JP10Y、DE10Y、DTWEXBGS、EURUSD、USDJPY、USDCNY、USDIDR、USDTHB、USDMYR、USDPHP、USDSGD、USDKRW、VIX、USHY、BRENT、WTI、HHGAS、COPPER、CPILFESL、PCEPILFE、UNRATE）。结算日从报告截止日算起（1周=+7天、1个月=+30天、1个季度=+90天），写成 YYYY-MM-DD。系统到期会按行情自动结算这条命题并计 Brier；每一行都必须给出可解析的结算命题（不要填「—」）：写不成单序列命题的判断就别放进记分卡，换一条可检验的。
- 政策动作类判断（加息/降息/维持/关税/台海等）用**事件命题**写法：`event:事件名@YYYY-MM-DD`，事件名只能是：BOJ_HIKE（日本央行加息）、BOJ_HOLD（日本央行维持）、FED_CUT、FED_HIKE、PBOC_CUT、ECB_CUT、US_CPI_CORE_ABOVE、CN_GDP_BELOW、US_TARIFF_CN、TW_STRAIT_TENSION；需要阈值时写 `event:US_CPI_CORE_ABOVE>=3.0@2027-01-20`。系统按到期窗口内的权威新闻自动结算。
- 「判断」的文字方向必须和「结算命题」一致：写「不降息」就不要配 `event:FED_CUT`（那是「降息发生了」才成立）；否定式判断请改写成肯定式（如「美联储维持利率不变」配 `event:BOJ_HOLD` 类），或改用市场序列命题。
- 每行末尾保留证据编号。

## 本周核心判断
3–4 条，每条以数字编号开头（`1. …`）。每条先写 **事实**：…（引证），再写 **推断**：…（引证）。这是全篇最重要的一节：每条判断要给出方向、能用证据里的数字就用数字、以及它对区域的含义。

## 传导机制与宏观含义
2–4 条，每条严格用「`1. **冲击：… → 变量：… → 经济体/区域影响：… → 可观察后果：…**。理论框架：…；关键假设：… [编号]`」的格式。优先用证据包里真实存在的市场定价（[M#]）来校准方向与幅度；材料不足就写“材料不足”，不要编。

## 风险情景与证伪条件
先给一张情景概率表（必须给出概率，三行合计 100%，表头固定）：
| 情景 | 概率 | 触发条件 | 区域影响 | 证据 |
|---|---|---|---|---|
| 基准 | 55% | … | … | [M#][E#] |
| 上行 | 20% | … | … | … |
| 下行 | 25% | … | … | … |
随后 3–5 条要点，每条写清楚「什么观测出现会推翻或强化上面哪条 J 编号判断」，并给出可核对的阈值或事件（可用 [M#] 当前水平作基准）。

## 下周监测清单
5–8 条，每条以「- 」开头，格式：**指标/事件**：关注什么方向、当前基准值（如有）、为什么重要、对应哪条判断（J1…）[编号]。已公布但无细节的数据（仅有标题）也列出并注明待核实。

## 数据口径与限制
3–5 条要点（每条以「- 」开头、一句话），逐条说明：数据频率与最新观测年、跨经济体年份不一致、缺失值/无观测指标、市场各序列观测日不齐（不同序列最新日期不同）、信息覆盖边界、以及本报告非官方观点。每条带引用。

硬约束：
- 每个事实或推断段落至少含一个有效 [E#]/[D#]/[M#] 引用；不引用未提供的编号；不重复写采集任务说明。
- 区分事实与推断；推断写出传导链与关键假设，不把相关性写成因果。
- 用数字说话（引用证据里的数字），直接给判断，不写空话。
- 全部用中文；表格必须用标准 Markdown 管道符格式。
- 记分卡每一行的「结算命题」列都必须按上述格式写成可解析的表达式（系统据此自动结算），不要填「—」。
- 判断卡要有信息量：至少一条判断押「变化」而非「现状延续」（阈值必须设在当前读数之外）；比较方向不要全部相同（例如不要四条都是 >=）；不要把当前读数原样当阈值。

证据包：
{evidence}
"""

def _parse_published(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).date()
    except (TypeError, ValueError):
        return None

def _within_days(item, start_day, end_day):
    published = _parse_published(item.get("published"))
    return published is not None and start_day <= published <= end_day

def _usable_observation(row):
    if not isinstance(row, dict) or row.get("value") is None:
        return False
    try:
        year = int(row.get("year"))
        value = float(row.get("value"))
    except (TypeError, ValueError):
        return False
    return 1900 <= year <= 2200 and math.isfinite(value)

def build_data_evidence(snapshot):
    """Return D# evidence for available observations and explicit coverage gaps."""
    out = []
    countries = (snapshot or {}).get("countries") or {}
    definitions = (snapshot or {}).get("indicators") or {}
    if not countries:
        return [{"id": "D1", "kind": "data", "country_code": "",
                 "country": "10+3 区域", "indicator_key": "snapshot",
                 "indicator": "World Bank 年度指标快照", "code": "", "value": None,
                 "year": None, "unit": "", "previous": None,
                 "status": "snapshot-missing", "missing_reason": "采集快照不存在或不可读取",
                 "retrieved_at": None, "url": "https://api.worldbank.org/v2/"}]
    for code, country in countries.items():
        metrics = country.get("indicators") or {}
        for key in REPORT_INDICATORS:
            row = metrics.get(key) or {}
            spec = definitions.get(key) or {}
            observations = [o for o in (row.get("observations") or [])
                            if _usable_observation(o)]
            observations.sort(key=lambda o: int(o.get("year") or 0))
            indicator_code = row.get("code") or spec.get("code") or ""
            source_url = row.get("source_url")
            if not source_url and indicator_code:
                source_url = (f"https://api.worldbank.org/v2/country/{code}/"
                              f"indicator/{indicator_code}?format=json")
            common = {
                "id": f"D{len(out) + 1}", "kind": "data", "country_code": code,
                "country": country.get("name") or code,
                "indicator_key": key, "indicator": row.get("label") or spec.get("label") or key,
                "code": indicator_code, "unit": row.get("unit") or spec.get("unit") or "",
                "status": row.get("status") or ("unknown" if key not in metrics else "no-data"),
                "retrieved_at": row.get("retrieved_at"),
                "url": source_url or "https://api.worldbank.org/v2/",
            }
            if not observations:
                common.update({"value": None, "year": None, "previous": None,
                               "missing_reason": ("指标记录缺失" if key not in metrics
                                                  else "快照无有效观测值")})
                out.append(common)
                continue
            latest = observations[-1]
            previous = observations[-2] if len(observations) > 1 else None
            common.update({"value": latest.get("value"), "year": int(latest.get("year")),
                           "previous": ({"value": previous.get("value"),
                                         "year": int(previous.get("year"))} if previous else None)})
            out.append(common)
    return out

def build_news_evidence(items, start_day, end_day):
    """Filter and diversify current macro articles before assigning stable E# ids."""
    rows = [item for item in (items or []) if _within_days(item, start_day, end_day)]
    selected = render.amro_material(rows, [], published_limit=24,
                                    regional_limit=52, decision_limit=0)
    out = []
    for item in selected["published"] + selected["regional"]:
        out.append({
            "id": f"E{len(out) + 1}", "kind": "news",
            "title": item.get("title") or "（无标题）",
            "source": _source_name(item.get("source")),
            "date": (item.get("published") or "")[:10],
            "country_code": item.get("region") if item.get("region") in render.COUNTRY_CODES else "",
            "summary": re.sub(r"\s+", " ", item.get("summary") or "").strip()[:900],
            "url": item.get("link") or "",
        })
    return out

def build_evidence_packet(items, snapshot, start_day, end_day):
    news = build_news_evidence(items, start_day, end_day)
    data = build_data_evidence(snapshot)
    return news + data

def _evidence_text(packet):
    lines = []
    for row in packet:
        if row["kind"] == "market":
            lines.append(f"[{row['id']}] {row.get('text') or row.get('label', '')}")
        elif row["kind"] == "news":
            line = (f"[{row['id']}] 新闻 | {row['date'] or '日期未提供'} | {row['source']} | "
                    f"标题：{row['title']}")
            if row.get("country_code"):
                line += f" | 官方源标记经济体：{row['country_code']}"
            if row.get("summary"):
                line += f" | 摘要：{row['summary']}"
            lines.append(line)
        else:
            if row.get("value") is None:
                lines.append(
                    f"[{row['id']}] 年度数据覆盖状态 | {row['country']} | {row['indicator']}："
                    f"{row.get('missing_reason') or '无可用数值'}；状态 {row.get('status') or 'unknown'} | "
                    "World Bank Indicators API")
                continue
            prev = row.get("previous")
            prior = (f"；前次 {prev['year']} 年 {prev['value']}{row['unit']}"
                     if prev else "；无前次有效观测")
            freshness = "（上次抓取失败，沿用旧值）" if row.get("status") == "stale" else ""
            lines.append(
                f"[{row['id']}] 年度数据 | {row['country']} | {row['indicator']} "
                f"({row['code']}) = {row['value']}{row['unit']}，观测年 {row['year']}"
                f"{prior}{freshness} | World Bank Indicators API")
    return "\n".join(lines) if lines else "（本周无可用宏观证据）"


LIMITATION_HEAD = "## 数据口径与限制"


def format_limitations(text):
    """把「数据口径与限制」整理成均衡条目，提升可读性；引用编号原样保留。

    模型常把该节写成一大段（含多组 [D#]），页面上挤成一块难以逐条核对。
    做法：按「；」「。」断句，再按长度贪心合并成条目（每条不超过 ~70 字），
    不增删任何事实与编号；已是列表则原样返回。
    """
    if not text or LIMITATION_HEAD not in text:
        return text
    head, _sep, tail = text.partition(LIMITATION_HEAD)
    m = re.search(r"(?m)^## ", tail)
    section, rest = (tail[:m.start()], tail[m.start():]) if m else (tail, "")
    body = section.strip()
    if not body or body.lstrip().startswith(("- ", "* ")):
        return text
    sentences = [x.strip() for x in re.split(r"[；;。]", body) if x.strip()]
    if len(sentences) < 2:
        return text
    lines, cur = [], ""
    for sent in sentences:
        cand = (cur + "；" + sent) if cur else sent
        if cur and len(cand) > 70:
            lines.append(cur)
            cur = sent
        else:
            cur = cand
    if cur:
        lines.append(cur)
    rendered = [("- " + x.rstrip("；;。") + "。") for x in lines if x.strip()]
    if len(rendered) < 2:
        return text
    return head + LIMITATION_HEAD + chr(10) + chr(10).join(rendered) + chr(10) + chr(10) + rest


def validate_citations(text, packet):
    """Reject invented IDs and uncited prose blocks; with evidence, require citations."""
    valid = {row["id"] for row in packet}
    used = set(CITATION_RE.findall(text or ""))
    unknown = sorted(used - valid)
    if unknown:
        raise ValueError("报告引用了不存在的证据编号：" + ", ".join(unknown))
    if packet and not used:
        raise ValueError("报告未引用任何证据编号，拒绝发布无依据研判")
    # 只校验实质正文段落：列表项、表格、引用块、标题行不算独立判断段，
    # 不因格式噪声误杀整篇报告；每个 prose 段仍必须至少带一个证据编号。
    uncited = []
    for block in (text or "").split("\n\n"):
        stripped = (block or "").strip()
        # 首屏短标题是**加粗单独成段的一行**，它本身是标题不是判断段，不需要引用
        # （展开段紧跟其后并带引用）。否则每周都会因为标题没引用被拒。
        if re.fullmatch(r"\*\*[^*\n]{2,36}\*\*", stripped):
            continue
        prose = "\n".join(line for line in block.splitlines()
                          if line.strip()
                          and not line.lstrip().startswith("#")
                          and not line.lstrip().startswith(("-", "*", "|", ">"))
                          and not re.match(r"^\d+[.、)]", line.strip()))
        if prose.strip() and packet and not CITATION_RE.search(prose):
            uncited.append(prose.strip())
    if uncited:
        raise ValueError("报告存在未引用的正文段落，拒绝发布：" + " / ".join(b[:60] for b in uncited[:3]))
    return used

def _evidence_index(packet):
    lines = ["## 证据索引"]
    if not packet:
        return "\n".join(lines + ["本周没有可核验的宏观情报或结构化指标。"])
    for row in packet:
        url = row.get("url") or ""
        link = f"[{row['id']}]({url})" if url.startswith("https://") else f"[{row['id']}]"
        if row["kind"] == "market":
            lines.append(f"- {link} · {row.get('text') or row.get('label', '')}")
        elif row["kind"] == "news":
            title = row["title"].replace("\n", " ")
            lines.append(f"- {link} · {title} · {row['source']} · {row['date'] or '日期未提供'}")
        else:
            if row.get("value") is None:
                lines.append(f"- {link} · {row['country']}，{row['indicator']}："
                             f"无可用值 · 状态 {row.get('status') or 'unknown'} · "
                             f"{row.get('missing_reason') or '无可用观测'}")
                continue
            prev = row.get("previous")
            prior = (f"；前值 {prev['value']}{row['unit']}（{prev['year']}）" if prev else "")
            lines.append(
                f"- {link} · {row['country']}，{row['indicator']}："
                f"{row['value']}{row['unit']}（{row['year']}）{prior} · "
                f"World Bank 指标 {row['code']} · 状态 {row['status']}")
    return "\n".join(lines)

def _insert_market_snapshot(body, packet):
    """把确定性的《本周市场快照》表插进正文（在「本周核心判断」之后、「传导机制」之前）。

    表由 M# 市场证据直接生成，不经模型转述，数字不会走样。无市场证据时原样返回。
    """
    market = [r for r in (packet or []) if r.get("kind") == "market"]
    if not market or "本周市场快照" in (body or ""):
        return body
    snap = macro_market.snapshot_markdown(market)
    if not snap:
        return body
    m = re.search(r"(?m)^## 传导机制", body or "")
    if m:
        return body[:m.start()] + snap + "\n\n" + body[m.start():]
    return (body or "").rstrip() + "\n\n" + snap + "\n"


def render_report(packet, analysis, start_day, end_day, generated_at=None, scope=None):
    generated_at = generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    validate_citations(analysis, packet)
    # 范围说明一律中文上页面；外部注入的英文 scope 也归一到同一口径。
    if not scope or "ASEAN 10" in scope or "10+3" in scope:
        scope = render.SCOPE_ZH_CANON
    header = (
        f"# 10+3宏观研究周报｜截至 {end_day.isoformat()}\n\n"
        f"> 监测区间：{start_day.isoformat()} 至 {end_day.isoformat()} · "
        f"生成时间：{generated_at} · 范围：{scope}\n\n"
        "> 本报告为自动化研究辅助材料，不代表 AMRO 官方观点；事实与推断以文内证据编号为准。\n\n")
    body = format_limitations((analysis or "").strip())
    body = _insert_market_snapshot(body, packet)
    if not body:
        body = "## 本周核心判断\n\n材料不足：本周未取得可支持区域判断的有效证据。\n\n## 数据口径与限制\n\n无可用证据，不能据此推断区域经济状况。"
    return header + body + "\n\n" + _evidence_index(packet) + "\n"

def structure_warnings(text):
    """v2 研究结构的软质检（只告警不阻断）：记分卡 / 情景概率 / 判断编号。"""
    out = []
    t = text or ""
    if "本期论点" not in t:
        out.append("缺「本期论点」")
    if not re.search(r"\|\s*J1\s*\|", t):
        out.append("缺判断记分卡（J1 行）")
    if "情景" not in t or not re.search(r"\|\s*\d{1,3}\s*%\s*\|", t):
        out.append("缺情景概率表")
    if not re.search(r"J[1-4]", t.split("下周监测清单")[-1] if "下周监测清单" in t else ""):
        out.append("监测清单未对应 J 编号")
    return out


def journal_issues(text):
    """记分卡结算命题的硬质检：有 J 行时必须有可解析的结算命题。无 J 行返回 []。"""
    try:
        import macro_journal
        rows = macro_journal.parse_scorecard(text)
    except Exception as exc:  # noqa: BLE001
        log.warn("weekly.journal_parse_failed", error=str(exc))
        return []
    if not rows:
        return []
    bad = [r["id"] for r in rows if macro_journal.parse_settle(r.get("spec")) is None]
    if bad:
        return ["记分卡 %s 行缺少可解析的「结算命题」（格式：USDJPY <= 158 @2027-01-20 或 USDCNY 6.60–6.80 @2027-03-20）"
                % "、".join(bad)]
    # 判断文字与命题方向必须一致：否定式判断配肯定式事件命题会反向计分。
    parsed = []
    for r in rows:
        st = macro_journal.parse_settle(r.get("spec")) or {}
        parsed.append({"id": r["id"], "claim": r.get("claim"), "op": st.get("op"),
                       "event": st.get("event"), "series": st.get("series")})
    pol = macro_journal.polarity_issues(parsed)
    if pol:
        return pol
    return []


def generate_analysis(packet, chat=None):
    if not packet:
        return ("## 本周核心判断\n\n材料不足：本周未取得可核验的宏观情报或结构化数据。\n\n"
                "## 数据口径与限制\n\n无可用证据，不能据此推断区域经济状况。")
    chat = chat or llm.chat
    prompt = REPORT_PROMPT.format(evidence=_evidence_text(packet))
    try:
        import macro_journal
        fb = "\n\n".join(x for x in (macro_journal.prompt_feedback(),
                                     macro_journal.card_feedback()) if x)
    except Exception as exc:  # noqa: BLE001 — 校准反馈缺失不阻断生成
        log.warn("weekly.journal_feedback_failed", error=str(exc))
        fb = ""
    if fb:
        prompt = prompt + "\n\n" + fb
    text = chat(prompt, system=SYSTEM_PROMPT, max_tokens=12000)
    # 模型偶尔漏写引用：把缺引用的段落反馈回去，让它用证据包里真实存在的编号补齐；
    # 最多重试两次，仍不合格就拒绝发布——绝不伪造引用、绝不让无依据段落上线。
    for attempt in range(3):
        try:
            validate_citations(text, packet)
            try:
                warns = structure_warnings(text)
            except Exception:  # noqa: BLE001 - 软质检永远不阻断发布
                warns = []
            if warns:
                log.warn("weekly.structure_incomplete", missing="; ".join(warns))
            issues = journal_issues(text)
            if issues and attempt < 2:
                text = chat(prompt + "\n\n【上一稿质检未通过】" + "；".join(issues) +
                            "\n请只修改记分卡：按格式把「结算命题」列补成可解析的表达式"
                            "（序列代码 比较符 阈值 @YYYY-MM-DD，或 序列代码 下限–上限 @YYYY-MM-DD），"
                            "其他内容不要改。",
                            system=SYSTEM_PROMPT, max_tokens=12000)
                continue
            if issues:
                log.warn("weekly.journal_spec_missing", missing="; ".join(issues))
            return text.strip()
        except ValueError as exc:
            if attempt == 2:
                raise
            feedback = (
                "\n\n【上一稿质检未通过】" + str(exc) +
                "\n请重新输出完整报告正文，只做一件事：给每个缺少证据编号的正文段落补上"
                "证据包里真实存在的 [E#] 或 [D#] 编号（不得新造编号、不得改动其它内容、"
                "不得删掉段落）。没有证据支撑的判断改写为「材料不足」并引用最接近的可用证据。")
            text = chat(prompt + feedback, system=SYSTEM_PROMPT, max_tokens=12000)
    return text.strip()

def make_report(items, snapshot, as_of=None, days=7, chat=None, generated_at=None,
                market=None):
    as_of = as_of or datetime.now(timezone.utc).date()
    start_day = as_of - timedelta(days=days - 1)
    packet = build_evidence_packet(items, snapshot, start_day, as_of)
    if market is None:
        try:
            market = macro_market.build_market_evidence()
        except Exception as exc:  # noqa: BLE001 — 市场层缺失不阻断周报
            log.warn("weekly.market_evidence_failed", error=str(exc))
            market = []
    packet = packet + list(market or [])
    analysis = generate_analysis(packet, chat=chat)
    return render_report(packet, analysis, start_day, as_of,
                         generated_at=generated_at, scope=(snapshot or {}).get("scope"))

def _write_atomic(path, content):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".macro-report-", dir=os.path.dirname(os.path.abspath(path)))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
        os.replace(temp, path)
    finally:
        try:
            os.unlink(temp)
        except FileNotFoundError:
            log.debug("weekly.temp_already_removed", path=temp)

def main(argv=None):
    ap = argparse.ArgumentParser(description="Generate evidence-grounded 10+3 weekly macro report")
    ap.add_argument("--days", type=int, default=7, help="calendar-day report window")
    ap.add_argument("--date", help="report end date YYYY-MM-DD (default: UTC today)")
    ap.add_argument("--out-dir", default=OUT_DIR, help="Markdown report archive directory")
    ap.add_argument("--dataset", default=DATA_PATH, help="World Bank snapshot JSON")
    ap.add_argument("--force", action="store_true", help="regenerate an existing report for the same date")
    args = ap.parse_args(argv)
    if args.days < 1 or args.days > 31:
        print("--days 必须在 1 至 31 之间。", file=sys.stderr)
        return 2
    try:
        as_of = date.fromisoformat(args.date) if args.date else datetime.now(timezone.utc).date()
    except ValueError:
        print("日期格式错误，使用 YYYY-MM-DD。", file=sys.stderr)
        return 2
    target = os.path.join(args.out_dir, f"{as_of.isoformat()}.md")
    if os.path.exists(target) and not args.force:
        print(f"已存在，跳过重复生成：{target}")
        return 0
    snapshot = {}
    try:
        with open(args.dataset, encoding="utf-8") as f:
            snapshot = json.load(f)
    except (OSError, ValueError):
        snapshot = {}
    start_day = as_of - timedelta(days=args.days - 1)
    try:
        items = store.window(days=args.days + 1, limit=1800,
                             categories=render.AMRO_REGIONAL_CATEGORIES)
        items = [row for row in items if _within_days(row, start_day, as_of)]
        report = make_report(items, snapshot, as_of, args.days)
    except Exception as exc:  # noqa: BLE001 - retain failure, never publish an ungrounded report
        print(f"周报生成失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    _write_atomic(target, report)
    print(f"已生成：{target}")
    try:
        import macro_journal
        r = macro_journal.sync()
        print("判断记分卡台账：新增 %(added)d，结算 %(settled)d，共 %(total)d 条" % r)
    except Exception as exc:  # noqa: BLE001 — 台账失败不影响周报发布
        log.warn("weekly.journal_sync_failed", error=str(exc))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
