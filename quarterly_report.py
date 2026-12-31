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

SYSTEM_PROMPT = """你是 10+3 区域宏观研究负责人，要写一篇**季度深度分析文章**——不是结构化报告，是一篇有论点、有论证、有洞察的文章。格式与质感对标 AMRO《AREO》、IMF《WEO》的旗舰章节，但更接近《经济学人》深度稿：读者读完要记住一个判断，并被证据说服。

读者是区域央行理事会成员、财政部高级官员、国际组织经济学家。他们不需要信息汇总，需要的是：
(1) 一个他们此前没想到或不敢下注的判断；
(2) 这个判断的证据链，包括反证据；
(3) 为什么多数人会看错；
(4) 什么会证明这个判断错了。

## 好文章的四条硬标准（逐条自检）

1. **一个论点，不是一串观察。** 全文围绕一个可以被反驳的核心判断展开。
   每节都在推进这个判断，不是并列罗列。如果删掉某一节文章仍成立，那节就不该有。
2. **论证要能被打断。** 每个关键论断后面必须跟着「因为…」「证据是…」「但要注意…」。
   只给结论不给推理 = 观点；给结论 + 机制 + 数据 + 反例 = 论证。
3. **洞察来自反差。** 文章的价值在于指出「多数人以为 X，但证据显示 Y」。
   每篇至少要有两处这样的反差，并解释为什么多数人会看错。
4. **具体压倒抽象。** 用「菲律宾经常账户 -3.5% GDP，储备 7.3 个月」而不是「部分经济体存在脆弱性」。
   每个抽象判断后面都要有具体数字或具体国家。

## 写作规范

- 只用证据包里的编号引用，不引入外部事实或数字；证据不足写「证据不足」，不编。
- 严格区分「事实」「推断」「假设」「预测」；推断要写传导链与关键假设。
- 年度指标是年度频率、观测年不同，**不能当季度数据用**；引用必须带年份。
- 市场数据是季度汇总，用来说明趋势与定价。
- 全部用中文。句子要短，段落要短（3–6 句）。不用「我们认为」「综上所述」「值得注意的是」这类填充。
- 不要写成论文：没有「本文将…」「首先/其次/最后」的机械过渡。

## 标题行（必须，写在正文最前面）
正文第一行单独写：
TITLE: <标题>
≤ 22 字，观点鲜明、引人入胜、**高度概括整篇报告的核心判断**（是全文的标题，不是某一章的标题）；不要写「10+3 区域宏观研究季报」「10+3 区域季度研究报告」这类通用名，不要引号与句号，不带引用编号。程序会把它做成封面题头。
例：TITLE: 缓冲厚度才是亚洲货币的定价锚，不是美元强弱

## 结构（用 `## ` 二级标题；标题要写成有观点的短句，不要写成「执行摘要」这类功能名）

## Highlights
5–6 条圆点要点，每条 40–90 字：一句结论 + 关键数字 + 证据编号。
第一条必须是全文核心论点（就是那个「多数人以为 X，其实 Y」的判断）。

## 一、<一个带观点的短标题，点出核心判断>
这是全文重心，2000–2600 字。要做四件事：
(1) 开门见山给出核心判断，并说明它与主流看法的分歧；
(2) 用证据把机制讲清楚（谁受影响、通过什么渠道、量级多大）；
(3) 主动给出最强的反证据，并解释为什么它不足以推翻判断；
(4) 落到区域含义：这对政策意味着什么。
分 3–4 个三级标题（`### `），每个三级标题也是短句判断，不是「增长动能」这类标签。

## 二、<第二个论点：通常是分化或脆弱性>
1500–2000 字。指出谁最脆弱、为什么是他们而不是别人。
必须逐个点名经济体，用具体数字对比，不能只给区域平均。

## 三、<第三个论点：结构性约束或政策空间>
1200–1800 字。回答「为什么这个问题短期解决不了」，给出政策含义。

## 四、专题：<一个能立住的结构性议题>
1500–2200 字。深挖一个机制：讲清楚它为什么重要、怎么运作、证据是什么、可检验的含义是什么。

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
判断要有信息量：至少一条押「变化」而非「现状延续」，比较方向不要全部相同。

## 数据与方法
4–6 条要点：数据来源与频率、观测年分布、缺失处理、判断如何被结算、本报告的局限。
每条带引用。

## 图表标记（重要）

正文中在需要图表的位置单独一行写标记，程序会渲染成真实图表：

    [[FIG:growth]]    各经济体 GDP 增速横向条形图
    [[FIG:inflation]] 通胀分布点线图（看正负两端）
    [[FIG:buffer]]    储备覆盖 × 经常账户散点图（看谁最脆弱）
    [[FIG:judgment]]  季度判断的阈值/当前读数/概率关系图

规则：
- 每张图最多用一次；只在论证真正需要它的地方插入，不要每节都放；
- 图前必须有一句话说明「这张图要读者看什么」，图后必须有一句解读；
- 四个标记至少用三个。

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


def quarter_weeks(start, end):
    """把 [start, end] 切成 7 天一段（最后一段截到 end）。"""
    out = []
    d = start
    while d <= end:
        w_end = min(d + timedelta(days=6), end)
        out.append((d, w_end))
        d = w_end + timedelta(days=1)
    return out


def build_quarterly_news_evidence(as_of, limit=90):
    """E# 季度新闻：按周均匀抽样。

    store.between() 按 published 倒序并截断，整季一次查（limit=20000）后取前 90 条去重，
    结果 90 条全部落在季末一两天（2026Q4 实测全部是 12-21/12-22）。改为逐周取几条
    代表条目再轮转合并，保证整个季度都有覆盖。
    """
    import render
    import store
    start, end, _label = quarter_bounds(as_of)
    weeks = quarter_weeks(start, end)
    per_week = max(1, (limit + len(weeks) - 1) // len(weeks))
    buckets = []
    for ws, we in weeks:
        try:
            items = store.between(ws.isoformat(), we.isoformat(), limit=3000,
                                  categories=render.AMRO_REGIONAL_CATEGORIES)
        except Exception as exc:  # noqa: BLE001
            log.warn("quarterly.news_failed", week=ws.isoformat(), error=str(exc)[:160])
            continue
        # 区域/宏观相关性网关（与周报同款）：剔除全球类信源与无关官方条目
        # （英国央行纸币、央行商店页面这类）。
        try:
            material = render.amro_material(items or [], [], published_limit=per_week * 3,
                                            regional_limit=per_week * 4, decision_limit=0)
            candidates = (list(material.get("published") or [])
                          + list(material.get("regional") or []))
        except Exception as exc:  # noqa: BLE001 — 选材失败退回本周原始条目
            log.warn("quarterly.material_failed", week=ws.isoformat(), error=str(exc)[:160])
            candidates = list(items or [])
        seen_w, picked = set(), []
        for it in candidates:
            title = re.sub(r"\s+", " ", it.get("title") or "").strip()
            if not title or title in seen_w:
                continue
            seen_w.add(title)
            picked.append({"id": "", "kind": "news", "title": title,
                           "source": it.get("source") or "",
                           "date": str(it.get("published") or "")[:10],
                           "url": it.get("link") or "",
                           "country_code": it.get("region") or ""})
            if len(picked) >= per_week:
                break
        buckets.append(picked)
    out, seen, idx = [], set(), 0
    while len(out) < limit:
        progressed = False
        for b in buckets:
            if idx < len(b):
                r = b[idx]
                if r["title"] not in seen:
                    seen.add(r["title"])
                    out.append(r)
                    progressed = True
                    if len(out) >= limit:
                        break
        if not progressed:
            break
        idx += 1
    out.sort(key=lambda r: r.get("date") or "")
    for n, r in enumerate(out, 1):
        r["id"] = "E%d" % n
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


# 章节标题是模型写的「带观点的短句」，所以按前缀校验而不是全文匹配
REQUIRED_SECTIONS = ("Highlights", "一、", "二、", "三、", "四、", "季度判断", "数据与方法")

TITLE_RE = re.compile(r"(?m)^TITLE:\s*(.+?)\s*$")


def extract_title(text):
    """Take the `TITLE: …` line out of the analysis → (title, rest). No line → ("", text)."""
    m = TITLE_RE.search(text or "")
    if not m:
        return "", text or ""
    title = re.sub(r"^[#\-–—\s*\"'“”]+|[#\-–—\s*\"'“”]+$", "", m.group(1)).strip()
    rest = TITLE_RE.sub("", text, count=1).lstrip("\n")
    return title[:60], rest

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
    if not TITLE_RE.search(t):
        raise ValueError("缺标题行：正文第一行必须是 `TITLE: <标题>`（≤22 字、观点鲜明、非通用名）")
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
def propose_title(text, chat=None):
    """Ask the model for one highly summarising headline from an existing report."""
    chat = chat or llm.chat
    m = re.search(r"(?ms)^## Highlights\s*\n(.*?)(?=^## )", text or "")
    hl = m.group(1).strip()[:1800] if m else ""
    heads = "\n".join(ln for ln in (text or "").splitlines() if ln.startswith("## "))
    prompt = ("下面是一份 10+3 区域宏观研究季报的 Highlights 与各章标题。请给整篇报告拟一个标题："
              "观点鲜明、高度概括全文的核心判断、引人入胜；≤ 22 字；不要用「10+3 区域季度研究报告」"
              "「10+3 区域宏观研究季报」这类通用名；不要引号、句号、引用编号；只输出标题本身，不要解释。\n\n"
              "Highlights:\n%s\n\n章节标题:\n%s" % (hl, heads))
    raw = chat(prompt, max_tokens=800, timeout=120)
    lines = [ln.strip() for ln in (raw or "").splitlines() if ln.strip()]
    if not lines:
        return ""
    title = lines[0].strip().strip('"\'“”「」《》*#').strip()
    return title[:60]


def apply_title(md, title):
    """Put `title` into a report markdown's head (idempotent); the body is untouched."""
    lines = [ln for ln in (md or "").splitlines() if not TITLE_RE.match(ln)]
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    label = ""
    if i < len(lines) and lines[i].startswith("# "):
        m = re.search(r"(20\d\dQ[1-4])", lines[i])
        if m:
            label = m.group(1)
        lines[i] = "# %s" % title
        i += 1
    else:
        lines.insert(0, "# %s" % title)
        i = 1
    j = i
    while j < len(lines) and not lines[j].strip():
        j += 1
    if j < len(lines) and lines[j].startswith(">"):
        q = lines[j][1:].strip()
        if not q.startswith("10+3 区域"):
            prefix = "10+3 区域宏观研究季报" + ((" · " + label) if label else "") + " · "
            lines[j] = "> " + prefix + q
    return "\n".join(lines) + ("\n" if (md or "").endswith("\n") else "")


def render_report(packet, analysis, as_of, generated_at=None, appendix="", title=""):
    auto_title, analysis = extract_title(analysis)
    title = title or auto_title
    start, end, label = quarter_bounds(as_of)
    generated_at = generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    head = [
        "# %s" % (title or "10+3 区域季度研究报告"), "",
        "> 10+3 区域季度研究报告 · %s · 报告季度：%s 至 %s · 生成时间：%s · 范围：10+3：东盟十国加中国、日本、韩国"
        "（13 个成员）；中国香港（特别行政区，非成员）单列" % (label, start.isoformat(), end.isoformat(), generated_at),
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
    ap.add_argument("--title-only", action="store_true",
                    help="只为已存在的季报补/换观点式标题（写回 md，不重写正文）")
    a = ap.parse_args(argv)
    as_of = date.fromisoformat(a.date) if a.date else datetime.now(timezone.utc).date()
    _start, end, _label = quarter_bounds(as_of)
    os.makedirs(a.out_dir, exist_ok=True)
    target = os.path.join(a.out_dir, "%s.md" % end.isoformat())
    if a.title_only:
        try:
            with open(target, encoding="utf-8") as f:
                old = f.read()
        except OSError as exc:
            print("找不到季报：%s（%s）" % (target, exc))
            return 1
        title = propose_title(old)
        if not title:
            print("标题生成失败，报告未改动")
            return 1
        new = apply_title(old, title)
        tmp = target + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(new)
        os.replace(tmp, target)
        print("title: %s（已写回 %s）" % (title, target))
        return 0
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
