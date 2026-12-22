#!/usr/bin/env python3
"""quarterly_report.py — 10+3 区域季度研究报告（对标 AMRO AREO 的旗舰报告格式）。

格式取自 AMRO《ASEAN+3 Regional Economic Outlook》的实际结构（2026-12-22 核对
AREO 2025 第 1 章全文）：

  Highlights        章节开头 5–6 条圆点要点，先给结论
  I. / II. / III.   罗马数字分节 + 描述性标题（不是「执行摘要」这类功能名）
  Figure N.M        图表带编号、副标题、单位、Source、Note —— 图是主体，文字是解读
  Box N.M           专题框，独立议题深挖
  Appendix          逐经济体 × 指标 × 年份的指标表，估计/预测用 e/f 标记
  References

与周报的分工不变：周报回答「这周发生了什么」，本报告回答「周期走到哪、结构性约束
在哪、政策空间还有多少」。
"""
import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import llm  # noqa: E402
import log  # noqa: E402
import macro_journal  # noqa: E402
import macro_market  # noqa: E402
import render  # noqa: E402
import store  # noqa: E402

DEFAULT_OUT = os.path.join(HERE, "out", "quarterly")
DEFAULT_DATASET = os.path.join(HERE, "out", "macro", "indicators.json")
SNAPSHOT_URL = "https://api.worldbank.org/v2/"

QUARTERLY_INDICATORS = (
    "gdp_growth", "inflation", "current_account", "reserves_months",
    "unemployment", "government_debt",
)

# 附录指标表的行序（与 AREO Appendix 一致的四项核心指标）
APPENDIX_ROWS = (
    ("gdp_growth", "实际 GDP 增速", "%"),
    ("inflation", "CPI 通胀（期间平均）", "%"),
    ("current_account", "经常账户余额", "% GDP"),
    ("government_debt", "中央政府债务", "% GDP"),
)

SYSTEM_PROMPT = """你是 10+3 区域宏观研究负责人，正在撰写季度旗舰研究报告。格式对标 AMRO《ASEAN+3 Regional Economic Outlook》(AREO)、IMF《World Economic Outlook》。

读者是区域央行理事会成员、财政部高级官员与国际组织经济学家。他们不要新闻摘要，要的是：
(1) 区域周期处在什么位置，证据是什么；
(2) 各经济体分化来自哪里，谁最脆弱、为什么；
(3) 结构性约束如何限制未来 2–4 个季度的政策空间；
(4) 什么会让判断错，多大概率错。

写作规范（严格遵守）：
- 只用证据包里的编号引用，不引入外部事实或数字；证据不足写「证据不足」，不编。
- 严格区分「事实」「推断」「假设」「预测」；推断要写传导链与关键假设。
- 年度指标是年度频率、观测年不同，**不能当季度或季度内数据用**；引用必须带年份。
- 市场数据是季度汇总（季度均值/季末/季内变动），用来说明趋势与定价。
- 用数字说话；判断必须可证伪。
- 全部用中文。文体是研究报告，不是论文、不是博客：短句、具体、不用「我们认为」这类口水话。

结构（严格按此，用 `## ` 二级标题，不要写报告总标题）：

## Highlights
5–6 条圆点要点，每条以「- 」开头，40–90 字，一句话给结论 + 关键数字 + 证据编号。
这是全篇最先被读的部分：按重要性排序，第一条是区域周期定位，最后一条是政策含义。

## I. 区域经济形势：<用一句描述性副标题>
本节正文 1500–2200 字，分 3 个三级标题（`### `）。覆盖：增长动能（内需/外需分解）、
通胀路径、外部账户与储备、金融条件。每段先陈述事实再给推断。带引用。

## II. 区域前景与风险：<描述性副标题>
1200–1800 字。给出未来 2–4 个季度的基准判断，然后逐条列风险（用三级标题）。
每条风险写清：触发条件、传导渠道、对区域的影响、可观察指标。带引用。

## III. 政策重点：<描述性副标题>
1000–1500 字，分「货币政策」「财政政策」「结构性政策」三个三级标题。
每条政策建议写清：针对什么问题、依据什么证据、执行后会看到什么、不执行的代价。

## IV. 专题：<专题标题>
1500–2200 字。围绕本季度最重要的一个结构性问题深挖：机制讲清楚、用证据校准、
给出可检验的含义。可以分三级标题。

## 季度判断
一张表（表头固定 7 列）：
| 编号 | 判断 | 概率 | 期限 | 证伪阈值 | 结算命题 | 证据 |
|---|---|---|---|---|---|---|
| Q1 | 一句可检验的判断（≤50 字） | 60% | 1个季度 | 可观测阈值 | USDJPY <= 158 @2027-03-31 | [M1][D2] |
4–5 行，编号 Q1..Q5。概率填 0–100 整数百分比。期限用「1个季度」「2个季度」。
结算命题必须可机读：
  - 市场序列式：`USDJPY <= 158 @2027-03-31` 或 `USDCNY 6.60–6.85 @2027-03-31`
  - 事件式：`event:FED_CUT@2027-03-31`（可用：BOJ_HIKE、BOJ_HOLD、FED_CUT、FED_HIKE、
    FED_HOLD、PBOC_CUT、PBOC_HOLD、ECB_CUT、US_CPI_CORE_ABOVE、CN_GDP_BELOW、
    US_TARIFF_CN、TW_STRAIT_TENSION）
判断文字方向必须与结算命题一致（写「不降息」不能配 `event:FED_CUT`）。
判断要有信息量：至少一条押「变化」而非「现状延续」（阈值设在当前读数之外），
比较方向不要全部相同。

## 数据与方法
- 数据来源与频率、观测年分布、缺失处理；
- 判断如何被结算（到期按市场序列或权威新闻自动结算并计 Brier）；
- 本报告的局限（哪些问题这套证据回答不了）。
4–6 条要点，每条带引用。

证据包：
{evidence}
"""


def quarter_bounds(as_of):
    q = (as_of.month - 1) // 3 + 1
    start = date(as_of.year, 3 * (q - 1) + 1, 1)
    end_month = 3 * q
    end = (date(as_of.year, 12, 31) if end_month == 12
           else date(as_of.year, end_month + 1, 1) - timedelta(days=1))
    return start, end, "%dQ%d" % (as_of.year, q)


def _num(v, digits=1):
    try:
        return ("%." + str(digits) + "f") % float(v)
    except (TypeError, ValueError) as exc:
        log.debug("quarterly.bad_number", value=repr(v), error=str(exc))
        return ""


# ---------------------------------------------------------------- 证据层
def build_annual_evidence(snapshot, indicators=QUARTERLY_INDICATORS):
    """D# 年度面板：多年序列，看趋势而非单点。"""
    out = []
    countries = (snapshot or {}).get("countries") or {}
    definitions = (snapshot or {}).get("indicators") or {}
    if not countries:
        return [{"id": "D1", "kind": "data", "country": "10+3 区域",
                 "text": "World Bank 年度面板缺失，无法做趋势分析", "url": SNAPSHOT_URL}]
    n = 0
    for code in sorted(countries):
        c = countries[code]
        name = c.get("name") or code
        for key in indicators:
            row = (c.get("indicators") or {}).get(key) or {}
            spec = definitions.get(key) or {}
            obs = [o for o in (row.get("observations") or [])
                   if o.get("value") is not None and o.get("year")]
            if not obs:
                continue
            obs.sort(key=lambda o: int(o["year"]))
            latest, prev = obs[-1], (obs[-2] if len(obs) > 1 else None)
            digits, unit = spec.get("digits", 1), spec.get("unit") or ""
            label = spec.get("label") or key
            chg = ""
            if prev:
                chg = "，较上一观测年 %s（%s）%s" % (
                    _num(prev["value"], digits), prev["year"],
                    "上升" if latest["value"] > prev["value"]
                    else "下降" if latest["value"] < prev["value"] else "持平")
            series = "；".join("%s:%s" % (o["year"], _num(o["value"], digits))
                              for o in obs[-5:])
            n += 1
            out.append({
                "id": "D%d" % n, "kind": "data", "country": name, "country_code": code,
                "indicator": label, "year": int(latest["year"]), "unit": unit,
                "value": latest["value"], "code": row.get("code") or spec.get("code") or "",
                "text": "%s，%s：%s%s（观测年 %s%s）；近五年序列 %s"
                        % (name, label, _num(latest["value"], digits), unit,
                           latest["year"], chg, series),
                "url": SNAPSHOT_URL,
            })
    return out


def build_quarterly_market_evidence(as_of):
    """M# 季度市场证据：季度均值 + 季末 + 季内变动。"""
    start, end, label = quarter_bounds(as_of)
    try:
        rows = macro_market.build_market_evidence()
    except Exception as exc:  # noqa: BLE001
        log.warn("quarterly.market_evidence_failed", error=str(exc))
        return []
    out = []
    for i, r in enumerate(rows, 1):
        series = r.get("series") or ""
        try:
            hist = store.market_history(series, limit=400)
        except Exception as exc:  # noqa: BLE001
            log.debug("quarterly.history_failed", series=series, error=str(exc)[:100])
            hist = []
        qvals = []
        for d, v in hist or []:
            try:
                dd = date.fromisoformat(str(d)[:10])
            except ValueError:
                log.debug("quarterly.bad_market_date", value=str(d)[:20])
                continue
            if start <= dd <= end and isinstance(v, (int, float)):
                qvals.append((dd, float(v)))
        qnote = ""
        if qvals:
            avg = sum(v for _d, v in qvals) / len(qvals)
            last = max(qvals, key=lambda x: x[0])
            first = min(qvals, key=lambda x: x[0])
            qnote = "；%s 季度均值 %s、季末 %s、季内变动 %+.2f" % (
                label, _num(avg, 2), _num(last[1], 2), last[1] - first[1])
        out.append({
            "id": "M%d" % i, "kind": "market", "series": series,
            "label": r.get("label") or series,
            "text": "%s（%s）= %s；最新观测 %s%s"
                    % (r.get("label") or series, series, r.get("value_text") or "",
                       r.get("date") or "", qnote),
            "url": r.get("url") or "",
        })
    return out


def build_quarterly_news_evidence(as_of, limit=90):
    """E# 季度新闻：季度内去重取代表条目。"""
    start, end, _label = quarter_bounds(as_of)
    try:
        items = store.between(start.isoformat(), end.isoformat(), limit=20000,
                              categories=render.AMRO_REGIONAL_CATEGORIES)
    except Exception as exc:  # noqa: BLE001
        log.warn("quarterly.news_failed", error=str(exc))
        return []
    seen, out = set(), []
    for it in items or []:
        title = re.sub(r"\s+", " ", it.get("title") or "").strip()
        if not title or title in seen:
            continue
        seen.add(title)
        out.append({"id": "E%d" % (len(out) + 1), "kind": "news",
                    "title": title, "source": it.get("source") or "",
                    "date": str(it.get("published") or "")[:10],
                    "url": it.get("link") or "",
                    "country_code": it.get("region") or ""})
        if len(out) >= limit:
            break
    return out


def build_packet(as_of, dataset=DEFAULT_DATASET):
    snapshot = {}
    try:
        with open(dataset, encoding="utf-8") as f:
            snapshot = json.load(f)
    except (OSError, ValueError) as exc:
        log.warn("quarterly.dataset_unreadable", path=dataset, error=str(exc))
    return (build_quarterly_news_evidence(as_of)
            + build_annual_evidence(snapshot)
            + build_quarterly_market_evidence(as_of))


def evidence_text(packet):
    lines = []
    for r in packet:
        if r.get("kind") == "news":
            lines.append("[%s] %s · %s · %s" % (r["id"], r.get("title"),
                                                r.get("source"), r.get("date")))
        else:
            lines.append("[%s] %s" % (r["id"], r.get("text") or ""))
    # 明确列出可用编号区间：证据包 2 万字，模型会记错边界而编出不存在的编号
    for kind in ("E", "D", "M"):
        ids = [r["id"] for r in packet if (r.get("id") or "").startswith(kind)]
        if not ids:
            continue
        nums = sorted(int(re.sub(r"\D", "", i) or 0) for i in ids)
        lines.append("")
        lines.append("可用 %s# 编号：%s1 到 %s%d（共 %d 条，没有更大的编号）"
                     % (kind, kind, kind, max(nums), len(nums)))
    return "\n".join(lines)


def _id_max(packet):
    out = []
    for kind in ("E", "D", "M"):
        nums = [int(re.sub(r"\D", "", r.get("id") or "") or 0)
                for r in packet if (r.get("id") or "").startswith(kind)]
        out.append(max(nums) if nums else 0)
    return tuple(out)


# ---------------------------------------------------------------- 生成
def generate(packet, chat=None, max_tokens=32000):
    if not packet:
        raise ValueError("证据包为空，拒绝生成季度报告")
    chat = chat or llm.chat
    prompt = SYSTEM_PROMPT.format(evidence=evidence_text(packet))
    text = chat(prompt, system=SYSTEM_PROMPT[:1200], max_tokens=max_tokens)
    for attempt in range(3):
        try:
            validate(text, packet)
            return text.strip()
        except ValueError as exc:
            if attempt == 2:
                raise
            log.warn("quarterly.quality_retry", attempt=attempt + 1, error=str(exc)[:200])
            text = chat(prompt + "\n\n【上一稿质检未通过】" + str(exc) +
                        "\n可用编号范围见证据包末尾（E1–E%d、D1–D%d、M1–M%d），"
                        "不得使用超出范围的编号。" % _id_max(packet) +
                        "\n请重新输出完整报告，只修这些问题：补上证据编号、补齐缺失章节、"
                        "把结算命题写成可解析格式。不要缩短内容。",
                        system=SYSTEM_PROMPT[:1200], max_tokens=max_tokens)
    return text.strip()


REQUIRED_SECTIONS = ("Highlights", "I.", "II.", "III.", "IV.", "季度判断", "数据与方法")

# 模型常把引用写成 `D32；`、`（M11）`；统一归一化成 `[D32]` 再校验。
_BRACKETED = re.compile(r"\[([EDM]\d+)\]")
_BARE_CITE = re.compile(r"(?<![\w\[])([EDM])(\d+)(?![\w\]])")


def normalize_citations(text):
    """把裸编号引用归一化成 [D32]；已带方括号的原样保留。"""
    t = text or ""
    keep = []

    def _stash(m):
        keep.append(m.group(1))
        return "\x00%d\x00" % (len(keep) - 1)

    t = _BRACKETED.sub(_stash, t)
    t = _BARE_CITE.sub(lambda m: "[%s%s]" % (m.group(1), m.group(2)), t)
    for idx, token in enumerate(keep):
        t = t.replace("\x00%d\x00" % idx, "[%s]" % token)
    return t


def validate(text, packet):
    """硬质检：章节齐备 + 引用有效 + 判断卡可解析 + 极性一致。"""
    t = normalize_citations(text or "")
    missing = [s for s in REQUIRED_SECTIONS if ("## " + s) not in t]
    if missing:
        raise ValueError("缺章节：%s" % "、".join(missing))
    ids = {r["id"] for r in packet}
    used = set(re.findall(r"\[([EDM]\d+)\]", t))
    bad = sorted(used - ids)
    if bad:
        raise ValueError("引用了不存在的证据编号：%s" % "、".join(bad[:8]))
    if not used:
        raise ValueError("全文没有任何证据引用")
    if not re.search(r"(?m)^-\s+\S", t.split("## Highlights")[-1].split("## ")[0]):
        raise ValueError("Highlights 必须是圆点要点列表")
    rows = macro_journal.parse_scorecard(t)
    if not rows:
        raise ValueError("缺「季度判断」记分卡")
    parsed = []
    for r in rows:
        st = macro_journal.parse_settle(r.get("spec")) or {}
        if not st:
            raise ValueError("季度判断 %s 的结算命题不可解析：%s"
                             % (r["id"], r.get("spec")))
        parsed.append({"id": r["id"], "claim": r.get("claim"),
                       "op": st.get("op"), "event": st.get("event")})
    pol = macro_journal.polarity_issues(parsed)
    if pol:
        raise ValueError("；".join(pol))
    return True


# ---------------------------------------------------------------- 附录
def build_appendix(snapshot, indicators=APPENDIX_ROWS):
    """附录指标表：逐经济体 × 4 指标 × 最近 4 年（含观测年标注）。"""
    countries = (snapshot or {}).get("countries") or {}
    definitions = (snapshot or {}).get("indicators") or {}
    if not countries:
        return ""
    years = set()
    for c in countries.values():
        for key, _lbl, _u in indicators:
            for o in ((c.get("indicators") or {}).get(key) or {}).get("observations") or []:
                if o.get("value") is not None and o.get("year"):
                    years.add(int(o["year"]))
    if not years:
        return ""
    cols = sorted(years)[-4:]
    rows = []
    for code in sorted(countries, key=lambda c: (countries[c].get("name") or c)):
        c = countries[code]
        name = c.get("name") or code
        cells = []
        for key, _lbl, _unit in indicators:
            row = (c.get("indicators") or {}).get(key) or {}
            spec = definitions.get(key) or {}
            obs = {int(o["year"]): o["value"]
                   for o in (row.get("observations") or [])
                   if o.get("value") is not None and o.get("year")}
            vals = [_num(obs[y], spec.get("digits", 1)) if y in obs else "—" for y in cols]
            cells.append("| %s | %s |" % (spec.get("label") or key, " | ".join(vals)))
        rows.append("| **%s** | | | | |" % name)
        rows.extend(cells)
    head = ("| 经济体 / 指标 | " + " | ".join(str(y) for y in cols) + " |\n"
            "|---|---:|---:|---:|---:|")
    return head + "\n" + "\n".join(rows)


# ---------------------------------------------------------------- 渲染
def render_report(packet, analysis, as_of, generated_at=None, appendix=""):
    start, end, label = quarter_bounds(as_of)
    generated_at = generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    head = [
        "# 10+3 区域季度研究报告｜%s" % label, "",
        "> 报告季度：%s 至 %s · 生成时间：%s · 范围：10+3：东盟十国加中国、日本、韩国"
        "（13 个成员），另单列中国香港经济体" % (start.isoformat(), end.isoformat(), generated_at),
        "",
        "> 本报告为自动化研究辅助材料，不代表 AMRO 官方观点；"
        "事实、推断与预测以文内证据编号为准。", "",
    ]
    body = [analysis.strip(), ""]
    if appendix:
        body += ["## 附录：主要宏观经济与金融指标", "",
                 "> 数据来源：World Bank 年度指标。数值为各年观测值，「—」表示该年无观测；"
                 "各经济体最新观测年不同，不可当作同年横截面比较。", "",
                 appendix, ""]
    body += ["## 证据索引", ""]
    for r in packet:
        if r.get("kind") == "news":
            body.append("- [%s](%s) · %s · %s · %s"
                        % (r["id"], r.get("url") or "", r.get("title"),
                           r.get("source"), r.get("date")))
        else:
            body.append("- [%s](%s) · %s" % (r["id"], r.get("url") or "",
                                             r.get("text") or r.get("label")))
    return "\n".join(head + body) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="10+3 区域季度研究报告")
    ap.add_argument("--date", help="报告基准日（默认今天，YYYY-MM-DD）")
    ap.add_argument("--out-dir", default=DEFAULT_OUT)
    ap.add_argument("--dataset", default=DEFAULT_DATASET)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--chat", help="调试用：从文件读模型输出，不调 LLM")
    a = ap.parse_args(argv)
    as_of = date.fromisoformat(a.date) if a.date else datetime.now(timezone.utc).date()
    _start, end, _label = quarter_bounds(as_of)
    os.makedirs(a.out_dir, exist_ok=True)
    target = os.path.join(a.out_dir, "%s.md" % end.isoformat())
    if os.path.exists(target) and not a.force:
        print("已存在，跳过（--force 覆盖）：%s" % target)
        return 0
    packet = build_packet(as_of, a.dataset)
    print("季度证据包：E# %d、D# %d、M# %d，共 %d 条"
          % (sum(1 for r in packet if r["kind"] == "news"),
             sum(1 for r in packet if r["kind"] == "data"),
             sum(1 for r in packet if r["kind"] == "market"), len(packet)))
    snapshot = {}
    try:
        with open(a.dataset, encoding="utf-8") as f:
            snapshot = json.load(f)
    except (OSError, ValueError) as exc:
        log.warn("quarterly.appendix_dataset_failed", error=str(exc))
    appendix = build_appendix(snapshot)
    if a.chat:
        with open(a.chat, encoding="utf-8") as f:
            analysis = f.read()
        validate(analysis, packet)
    else:
        analysis = generate(packet)
    report = render_report(packet, analysis, as_of, appendix=appendix)
    with open(target, "w", encoding="utf-8", newline="") as f:
        f.write(report)
    print("已生成：%s（%d 字）" % (target, len(report)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
