#!/usr/bin/env python3
"""quarterly_report.py — 10+3 季度深度研究报告。

周报的节奏（7 天窗口、1 条一句话论点、4 条判断）决定了它的深度上限：
它回答「这周发生了什么、什么会让判断错」，回答不了「这个区域的周期走到哪、
结构性问题在哪、政策空间还有多少」。季度报告回答后者。

与周报的差别（不是把周报写长，而是换问题）：
  - 时间尺度：季度，不是周；市场数据取季度均值和季末水平，看趋势不看单日波动；
  - 结构：执行摘要 → 区域周期定位 → 逐经济体章节（13 成员 + 香港）→
          专题章 → 风险矩阵 → 政策建议 → 方法论附录；
  - 证据：年度面板（多年序列，可看趋势）+ 季度市场汇总 + 季度内新闻聚类；
  - 判断：季度判断仍带概率与结算命题，但期限是 1–2 个季度。

用法：
  python3 quarterly_report.py --date 2026-12-31
  python3 quarterly_report.py --date 2026-12-31 --force --out-dir /tmp/q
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

# 季度报告用的年度指标（比周报多，因为要看结构而非一周动态）
QUARTERLY_INDICATORS = (
    "gdp_growth", "inflation", "current_account", "reserves_months",
    "unemployment", "government_debt",
)

SYSTEM_PROMPT = """你是 10+3 区域宏观研究负责人，正在撰写一份**季度深度研究报告**，对标 IMF《World Economic Outlook》、AMRO《ASEAN+3 Regional Economic Outlook》、BIS 年度报告的分析深度。

读者是区域央行理事会成员、财政部高级官员与国际组织经济学家。他们不需要新闻摘要，需要的是：
(1) 区域周期现在处在什么位置，证据是什么；
(2) 各经济体的分化来自哪里，谁最脆弱，为什么；
(3) 结构性问题（不是本周波动）如何约束未来 2–4 个季度的政策空间；
(4) 什么会让这个判断错，多大概率错。

写作要求：
- 只用证据包里的编号引用，不引入外部事实或数字；证据不足写「证据不足」，不要编。
- 严格区分「材料事实」「分析推断」「假设」「预测」四种陈述，推断要写出传导链与关键假设。
- 年度指标是年度频率，观测年不同，**不能当季度或季度内数据用**；引用时必须带年份。
- 市场数据是季度汇总（季度均值/季末水平），用来说明趋势与定价，不要当单日行情。
- 用数字说话；每个判断都要能被证伪。
- 全部用中文，专业、克制，不写口号式总结。

结构（严格按此顺序，用二级标题 `##`）：

## 执行摘要
600–900 字。先说区域周期定位（一句判断 + 三个支撑事实），再说三个最重要的分化，
最后给政策含义。带引用。

## 区域周期定位
1200–1800 字，分 2–3 个小节（用三级标题 `###`）。用年度面板与季度市场数据说明：
增长动能、通胀路径、外部账户与储备、金融条件。给出区域整体判断，并指出这个判断
最脆弱的环节。带引用。

## 经济体分化
逐个经济体成段（13 个成员 + 中国香港单列），每个 150–260 字：
增长与通胀现状（带年份）、外部缓冲（经常账户/储备）、主要脆弱点、未来 2–4 季度
最值得观察的一个变量。没有数据的写「无可用观测」，不要跳过也不要编。

## 专题分析
1500–2500 字，围绕本季度最重要的一个结构性问题（如：美元周期与区域货币错配、
中国需求转向对东盟出口结构的影响、日本货币政策正常化的溢出、区域债务可持续性）。
要求：机制讲清楚、用证据校准、给出可检验的含义。

## 风险矩阵
一张表（表头固定），列：风险 | 概率 | 触发条件 | 区域影响 | 观察指标 | 证据。
4–6 行，概率合计不必等于 100%（这不是互斥情景，是并列风险）。

## 季度判断
一张表（表头固定 7 列），列：编号 | 判断 | 概率 | 期限 | 证伪阈值 | 结算命题 | 证据。
4–5 行，编号 Q1、Q2…。概率填 0–100 整数百分比；期限用「1个季度」「2个季度」；
结算命题必须是可机读表达式：
  - 市场序列式：`USDJPY <= 158 @2027-03-31` 或 `USDCNY 6.60–6.85 @2027-03-31`
  - 事件式：`event:FED_CUT@2027-03-31`（可用事件：BOJ_HIKE、BOJ_HOLD、FED_CUT、
    FED_HIKE、FED_HOLD、PBOC_CUT、PBOC_HOLD、ECB_CUT、US_CPI_CORE_ABOVE、CN_GDP_BELOW、US_TARIFF_CN、
    TW_STRAIT_TENSION）
  判断文字方向必须与结算命题一致（写「不降息」就不能配 `event:FED_CUT`）。

## 政策建议
800–1200 字，分「区域层面」「国别层面」两块。每条建议要写清：针对什么问题、
依据什么证据、如果执行会看到什么、不执行会付出什么。不写空泛建议。

## 方法论与数据说明
- 数据来源与频率、观测年分布、缺失处理；
- 判断如何被结算（季度判断到期按市场序列或权威新闻自动结算并计 Brier）；
- 本报告的局限（哪些问题这套证据回答不了）。
每条带引用。

证据包：
{evidence}
"""


def quarter_bounds(as_of):
    """as_of 所在季度 → (start, end, label)。"""
    q = (as_of.month - 1) // 3 + 1
    start = date(as_of.year, 3 * (q - 1) + 1, 1)
    end_month = 3 * q
    if end_month == 12:
        end = date(as_of.year, 12, 31)
    else:
        end = date(as_of.year, end_month + 1, 1) - timedelta(days=1)
    return start, end, "%dQ%d" % (as_of.year, q)


def _num(v, digits=1):
    try:
        return ("%." + str(digits) + "f") % float(v)
    except (TypeError, ValueError) as exc:
        log.debug("quarterly.bad_number", value=repr(v), error=str(exc))
        return ""


# ---------------------------------------------------------------- 证据层
def build_annual_evidence(snapshot, indicators=QUARTERLY_INDICATORS):
    """D# 年度面板证据：多年序列 + 变化，用于看趋势而非单点。"""
    out = []
    countries = (snapshot or {}).get("countries") or {}
    definitions = (snapshot or {}).get("indicators") or {}
    if not countries:
        return [{"id": "D1", "kind": "data", "country": "10+3 区域",
                 "text": "World Bank 年度面板缺失，无法做趋势分析",
                 "url": SNAPSHOT_URL}]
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
            latest = obs[-1]
            prev = obs[-2] if len(obs) > 1 else None
            digits = spec.get("digits", 1)
            unit = spec.get("unit") or ""
            label = spec.get("label") or key
            v = _num(latest["value"], digits)
            chg = ""
            if prev:
                chg = "，较上一观测年 %s（%s）%s" % (
                    _num(prev["value"], digits), prev["year"],
                    "上升" if latest["value"] > prev["value"] else "下降"
                    if latest["value"] < prev["value"] else "持平")
            # 多年序列，让模型能看趋势
            series = "；".join("%s:%s" % (o["year"], _num(o["value"], digits))
                              for o in obs[-5:])
            n += 1
            out.append({
                "id": "D%d" % n, "kind": "data", "country": name, "country_code": code,
                "indicator": label, "year": int(latest["year"]), "unit": unit,
                "value": latest["value"], "code": row.get("code") or spec.get("code") or "",
                "text": "%s，%s：%s%s（观测年 %s%s）；近五年序列 %s"
                        % (name, label, v, unit, latest["year"], chg, series),
                "url": SNAPSHOT_URL,
            })
    return out


def build_quarterly_market_evidence(as_of):
    """M# 季度市场证据：季度均值 + 季末水平 + 环比，看趋势不看单日。"""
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
            drift = last[1] - first[1]
            qnote = "；%s 季度均值 %s、季末 %s、季内变动 %+.2f" % (
                label, _num(avg, 2), _num(last[1], 2), drift)
        out.append({
            "id": "M%d" % i, "kind": "market", "series": series,
            "label": r.get("label") or series,
            "text": "%s（%s）= %s%s；最新观测 %s%s"
                    % (r.get("label") or series, series, r.get("value_text") or "",
                       "", r.get("date") or "", qnote),
            "url": r.get("url") or "",
        })
    return out


def build_quarterly_news_evidence(as_of, limit=90):
    """E# 季度新闻：季度内按主题聚类，取代表条目（不是逐条罗列）。"""
    start, end, label = quarter_bounds(as_of)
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
    """季度证据包：E# 新闻 + D# 年度面板 + M# 季度市场。"""
    snapshot = {}
    try:
        with open(dataset, encoding="utf-8") as f:
            snapshot = json.load(f)
    except (OSError, ValueError) as exc:
        log.warn("quarterly.dataset_unreadable", path=dataset, error=str(exc))
    news = build_quarterly_news_evidence(as_of)
    data = build_annual_evidence(snapshot)
    market = build_quarterly_market_evidence(as_of)
    return news + data + market


def evidence_text(packet):
    lines = []
    for r in packet:
        if r.get("kind") == "news":
            lines.append("[%s] %s · %s · %s" % (r["id"], r.get("title"),
                                                r.get("source"), r.get("date")))
        else:
            lines.append("[%s] %s" % (r["id"], r.get("text") or ""))
    # 明确列出可用编号区间。证据包有 190+ 条、2 万字，模型在长上下文里会记错边界
    # 而编出不存在的编号（实测编出 M45，而 M 只到 M29）。把区间写在最后，
    # 比在开头说一句「只能用提供的编号」有效得多。
    for kind in ("E", "D", "M"):
        ids = [r["id"] for r in packet if (r.get("id") or "").startswith(kind)]
        if not ids:
            continue
        nums = sorted(int(re.sub(r"\D", "", i) or 0) for i in ids)
        lines.append("")
        lines.append("可用 %s# 编号：%s1 到 %s%d（共 %d 条，没有更大的编号）"
                     % (kind, kind, kind, max(nums), len(nums)))
    return "\n".join(lines)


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


def _id_max(packet):
    """证据包里 E/D/M 各自的最大编号，用于重试时告诉模型边界。"""
    out = []
    for kind in ("E", "D", "M"):
        nums = [int(re.sub(r"\D", "", r.get("id") or "") or 0)
                for r in packet if (r.get("id") or "").startswith(kind)]
        out.append(max(nums) if nums else 0)
    return tuple(out)


REQUIRED_SECTIONS = ("执行摘要", "区域周期定位", "经济体分化", "专题分析",
                     "风险矩阵", "季度判断", "政策建议", "方法论与数据说明")


# 模型常把引用写成 `D32；`、`（M11）`、`[D1、D2]` 而不是严格的 `[D32]`。
# 实测：一份 15,676 字的合格报告因全部写成 `D32；` 被判「没有任何证据引用」而丢弃。
# 这里统一归一化成 `[D32]` 再校验——判定标准应该是「有没有引用、引用对不对」，
# 不是「方括号用得规不规范」。
_BRACKETED = re.compile(r"\[([EDM]\d+)\]")
_BARE_CITE = re.compile(r"(?<![\[A-Za-z0-9])([EDM])(\d+)(?![\]0-9])")


def normalize_citations(text):
    """把裸编号引用（D32、M11、E7）归一化成 [D32]；已带方括号的原样保留。"""
    t = text or ""
    # 先把已有的 [X#] 换成占位符，避免裸编号规则二次包装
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
    """季度报告的硬质检：章节齐备 + 引用有效 + 判断卡可解析。"""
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
    rows = macro_journal.parse_scorecard(t)
    if not rows:
        raise ValueError("缺「季度判断」记分卡")
    for r in rows:
        if macro_journal.parse_settle(r.get("spec")) is None:
            raise ValueError("季度判断 %s 的结算命题不可解析：%s"
                             % (r["id"], r.get("spec")))
    pol = macro_journal.polarity_issues([{
        "id": r["id"], "claim": r.get("claim"),
        "op": (macro_journal.parse_settle(r.get("spec")) or {}).get("op"),
        "event": (macro_journal.parse_settle(r.get("spec")) or {}).get("event"),
    } for r in rows])
    if pol:
        raise ValueError("；".join(pol))
    return True


def render_report(packet, analysis, as_of, generated_at=None):
    start, end, label = quarter_bounds(as_of)
    generated_at = generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    head = ["# 10+3 季度深度研究报告｜%s" % label, "",
            "> 报告季度：%s 至 %s · 生成时间：%s · 范围：10+3：东盟十国加中国、日本、韩国"
            "（13 个成员），另单列中国香港经济体" % (start.isoformat(), end.isoformat(),
                                                    generated_at), "",
            "> 本报告为自动化研究辅助材料，不代表 AMRO 官方观点；"
            "事实、推断与预测以文内证据编号为准。", ""]
    body = [analysis.strip(), "", "## 证据索引", ""]
    for r in packet:
        if r.get("kind") == "news":
            body.append("- [%s](%s) · %s · %s · %s"
                        % (r["id"], r.get("url") or "", r.get("title"),
                           r.get("source"), r.get("date")))
        elif r.get("kind") == "market":
            body.append("- [%s](%s) · %s" % (r["id"], r.get("url") or "",
                                             r.get("text") or r.get("label")))
        else:
            body.append("- [%s](%s) · %s" % (r["id"], r.get("url") or "",
                                             r.get("text") or ""))
    return "\n".join(head + body) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="10+3 季度深度研究报告")
    ap.add_argument("--date", help="报告基准日（默认今天，YYYY-MM-DD）")
    ap.add_argument("--out-dir", default=DEFAULT_OUT)
    ap.add_argument("--dataset", default=DEFAULT_DATASET)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--chat", help="调试用：从文件读模型输出，不调 LLM")
    a = ap.parse_args(argv)
    as_of = date.fromisoformat(a.date) if a.date else datetime.now(timezone.utc).date()
    start, end, label = quarter_bounds(as_of)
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
    if a.chat:
        with open(a.chat, encoding="utf-8") as f:
            analysis = f.read()
        validate(analysis, packet)
    else:
        analysis = generate(packet)
    report = render_report(packet, analysis, as_of)
    with open(target, "w", encoding="utf-8", newline="") as f:
        f.write(report)
    print("已生成：%s（%d 字）" % (target, len(report)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
