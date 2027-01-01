#!/usr/bin/env python3
"""decide.py — 决策备忘录生成器。

输入一个问题，从情报库里检索相关材料，让 magpie 产出结构化的决策备忘录：
事实 → 不确定性 → 情景与概率 → 选项评估 → 建议与触发条件 → 证伪条件 → 复盘日期。

用法：
  decide.py "问题" [--days 30] [--slug my-slug] [--items 40]

输出：
  out/decisions/<日期>-<slug>.md    正文（含 JSON 块）
  out/decisions/<日期>-<slug>.json  机读版（scenarios/triggers/confidence）
"""
import argparse
import claims
import digest
import glob
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

import forecast
import frameworks
import llm
import log
import jsonio
import memo
import render
import score as scoring
import store
import wayback

HERE = os.path.dirname(os.path.abspath(__file__))

SYSTEM = (
    "你是一名决策分析师，风格接近情报机构的评估报告：区分事实与判断，给区间而不是点估计，"
    "明确写出什么证据会推翻结论。你不迎合提问者，也不假装确定。"
)

TEMPLATE = """决策问题：{question}

时间范围：未来 {horizon} 天。

可用情报（过去 {days} 天抓取，共 {n} 条，含来源与日期）：
{material}

最新硬数据（市场序列，数值与日期以表为准）：
{market_table}
{calibration}
**输出顺序硬要求**：先输出 JSON 代码块，再输出完整备忘录。
（JSON 在最前，即使后文被截断，结构数据也一定已给出。）

第一步，输出一个 JSON 代码块（```json ... ```），字段：
{{"scenarios":[{{"name":"...","prob":40}}],"triggers":[{{"id":"t1","description":"...","keywords":["..."],"keyword_groups":[["..."],["..."]],"exclude_keywords":["..."],"threshold":3,"type":"count|value","action":"...","series":"DFF","op":">=","window":1}}],"confidence":"low|medium|high","review_date":"YYYY-MM-DD"}}
触发条件里的 series / op / window 只用于 value 型：series 是市场序列名
（如 DFF、DGS10、USDCNY），op 是 >= / > / <= / < / ==（默认 >=），
window 是最近几条观测都要满足（默认 1）。
数值类触发条件若对应硬数据表里的序列，必须写上这三个字段，让系统能自动判定；
实在对应不上的才留空，系统会提示人工读数。
count 型必须给 keyword_groups：组内关键词是 OR（同义表达），组间是 AND
（必须同时成立的概念）。例如“盟友采纳出口管制”应写成
[["Netherlands","Japan","South Korea"],["adopts","aligns","implements"],
["export control","export restriction"]]，而不是把三组词平铺后任中一词。
keywords 保留为各组词的并集，供旧工具读取；exclude_keywords 用于排除已知的
同词异义噪声，没有就写 []。任一排除词命中即排除该材料，宁缺毋滥。
JSON 还必须含 "thesis" 字段（推导链的机读版，页面直接展示）：
{{"state":"用框架判断的当前状态，一句话，带硬数据数值","priced":"市场已定价什么（读自硬数据表）","view":"本备忘录的核心判断","edge":"与市场定价的分歧及依据；无分歧写「与市场一致」","chain":["A → B [n]","B → C [n]"],"drivers":[{{"variable":"变量名","series":"序列或空","range":"取值区间","scenario":"对应情景名"}}]}}
JSON 还必须含 "forecasts" 字段：3–5 条可由系统自动结算的二元子预测，
期限覆盖 7 天、30 天、{horizon} 天三档（各至少 1 条）；**其中至少 2 条的
resolution.date 必须在生成日起 14 天以内**（一条 2–7 天、一条 7–14 天）——
系统会到期自动结算并回流校准，短周期越快，校准越快。格式：
{{"id":"f1","question":"YYYY-MM-DD 10 年美债收益率 ≥ 4.50%","prob":35,
"resolution":{{"series":"DGS10","op":">=","value":4.5,"date":"YYYY-MM-DD"}}}}
series 只能用硬数据表里的日频序列（DFF、ECBDFR、DGS2、DGS10、US210、USDCNY、EURUSD、USDJPY、DTWEXBGS、
BRENT、WTI、HHGAS、USHY、VIX、T10YIE、DFII10），月频/周频序列（CPILFESL、PCEPILFE、DE10Y、JP10Y、COPPER、UNRATE、TP10）只作背景、不得用于子预测；
子预测应覆盖问题所属主线，不要全押美债与美元，
op 只能是 >= / > / <= / <，date 是结算日（生成日 + 期限）。prob 是命题为真的概率（0–100），
阈值要选在真正不确定的位置，不要出 99% 或 1% 的送分题。

第二步，紧接着输出完整备忘录，严格按以下结构（中文）：

# {question}

## 1. 问题与边界
说明这个决策真正要选的是什么、不包含什么。必须单独写一行「最晚决策点：YYYY-MM-DD」，
说明过了这一天再决定会损失什么。

## 2. 已知事实
先贴一张硬数据快照表：从上面“最新硬数据”里挑与本题相关的行，照抄数值和日期，
不要改数字、不要写表里没有的数。再列 5–8 条事实，每条格式：事实 ——（来源，日期）[n]，
n 是上面材料列表里的编号。只写材料里有的。

## 2A. 框架诊断
用上方「分析框架」逐条判断当前所处状态：每个关键变量照抄硬数据数值与日期，说明它在框架里意味着什么
（例如 r−g 的符号、政策相对泰勒规则偏紧/偏松、美元微笑处在哪一端）。缺数据的变量写「材料不足」。

## 2B. 市场定价与我们的分歧
先写市场已定价什么（只能读自硬数据表，如 2 年期相对政策利率、利差、波动率水平）；
再写本备忘录与市场的分歧在哪、依据是哪几条材料 [n]。这是本备忘录的核心洞察，不能空写；
确无分歧就写「与市场一致」并说明为什么仍值得跟踪。最后用 3–5 环写出传导链：A → B → C，每环带 [n] 或硬数据。

## 3. 关键不确定性
3–5 个变量。每个写：变量名、当前区间、判断依据、为什么它重要，以及它落在哪个区间对应哪个情景。

## 4. 情景
3 个互斥情景，给出概率（整数，合计 100）与每个情景下的关键观察点。
每个情景写明由哪条传导机制驱动；概率要由 §3 关键变量的取值区间推出，写出推导（如「DGS10 维持 4.6–5.0% 的概率约六成 → 情景 A 45%」），禁止无依据地给 40/45/55。
每个情景的关键观察点必须锚定到材料编号 [n] 或硬数据表里的具体数值，不能空写。

## 5. 选项评估
至少 3 个选项（含「不做决定」）。每个写：预期收益、最坏情况、可逆性、执行成本。

## 6. 建议与触发条件
明确推荐一个选项，并给 2–4 个触发条件：可观测指标 + 阈值 + 触发后的动作。
触发条件必须分两类：
- **count**：靠关键词命中条数判定，`threshold` 是条数（整数）。适合「某事件是否发生」。
  必须用 `keyword_groups` 拆开行为主体、动作和事件对象，避免「日本教育新闻」
  仅因含 Japan 就触发出口管制动告警；同义替代词才放同一组。
- **value**：靠指标数值判定，`threshold` 是数值。适合「通胀≥X%」「收益率≥Y%」这类；
  对应硬数据表里序列的，必须写 series / op / window，让系统自动判定，
  只有对应不上的才留空走人工读数。
不要用 count 类型表达数值指标，否则会出现「命中 12 条」这种无意义告警。

## 7. 反面证据与证伪条件
什么证据出现时，这份备忘录的结论应当被推翻。

## 8. 复盘日期
具体日期，以及届时需要回答的 2 个问题。
复盘日期必须等于「生成日 + {horizon} 天」附近（允许 ±3 天内浮动），
不要提前到几周之后——那会让情景在被验证前就失效。

## 9. 历史周期代价对照
找 1–2 个可比的历史 episode（如 2022 年激进加息周期、2013 年 taper tantrum、
2008 年金融危机、1994 年加息周期），写清当时发生了什么、代价是什么
（利率走了多少、利差扩了多少、持续了多久、谁付了代价），以及对当前决策的启示。
没有可靠材料支撑的 episode 就写「材料不足」，不编数字。

硬规则：
- 概率必须合计 100。
- 数字出处：没有依据的数字一律标注「（估计）」；§3 关键不确定性、§5 选项评估、
  §9 历史周期代价对照中出现的每一个金额 / 百分比 / bp 数字要逐个检查，必须二选一：
  紧跟材料引用 [n]，或在数字前标注「（估计）」；取自硬数据表并带上表中日期的数值视同有出处。
  无法溯源、也无法标注为估计的数字，改写为定性表述或删去，不得编造精确金额，
  也不得把估计写成既成数（如无出处的「企业外债违约率从 1.2% 升至 3.5%」）。
- 选项金额：§5 选项评估中的成本/收益金额一律是示意性测算，必须写成带「（估计）」的区间，
  如「（估计）X–Y 万美元」，有材料依据的在区间后加 [n]；禁止单点金额
  （如「前期费用约 200 万美元」）和精确到个位美元的假精确数。
- 市场数值：利率、汇率、利差、bp 只能照抄上方硬数据表，表是唯一来源；写到备忘录里的数值
  必须与表一致，不得凭记忆写，表里没有的数不得写成事实。禁止自创合成报价
  （如 SOFR+80bp、USD/CNY 6.70-6.80 这类表里没有的组合报价或区间），
  也不得借「（估计）」标注写入自创报价。
- 不编造来源、日期、机构；材料不足就写「材料不足」。
- 标〔背景·未命中检索〕的材料只是补位，与问题未必相关；不得作为「已知事实」的唯一依据。
- 每条事实、情景观察点、反面证据都必须带材料编号 [n]；材料列表每条
  已含来源、日期与原文链接——读者要能顺着 [n] 找到原文核对。没有 [n]
  支撑的判断必须写成判断，不得写成事实。
- 建议必须可执行，不能是「密切关注」这类空话。
- 决策主体校准：本备忘录的决策主体是省级主权外贷/转贷项目管理机构
  （借款执行与外债风险管理层面），不是央行或财政部最高决策层。§5 选项、§6 建议
  及触发后的动作只能落在定价基准、货币转换窗口、提款与承诺费节奏、对冲比例、
  预算风险准备等执行动作上；禁止以央行/财政部最高层口吻发令
  （如「暂停企业海外放款审批」「向香港窗口提供流动性」）。央行/财政部层面的政策变动
  只能写成外部情景或触发条件里的观察对象，不能写成本机构要采取的动作。
- JSON 块与备忘录正文中的情景、触发条件必须一致。
"""


_CLAIM_ID_MARK_RE = re.compile(r"（item_id=[^（）]+）")


def attach_claims(items):
    """给选中的材料挂上 claims 表里的数字断言（只读；不改条目顺序与 FTS 检索结果）。

    返回浅拷贝列表：有 claim 的条目带 "claims":[{item_id,value,unit,context}]，
    没有的不加该键、保持原样。查表失败只记日志并按无 claims 继续——claims 是补充
    证据，不能阻断备忘录生成。
    """
    ids = [it.get("id") for it in items if it.get("id")]
    try:
        by_item = claims.for_items(ids)
    except Exception as exc:  # noqa: BLE001 — claims 查表失败不阻断备忘录
        log.warn("decide.claims_lookup_failed", error=str(exc)[:200])
        by_item = {}
    if not by_item:
        return list(items)
    out = []
    for it in items:
        row = dict(it)
        got = by_item.get(it.get("id") or "")
        if got:
            row["claims"] = got
        out.append(row)
    return out


def _fmt_claim_value(value):
    """claim 数字按原值输出：整数不带 .0，小数保持最短可回读写法。"""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value)
    return str(int(f)) if f.is_integer() else repr(f)


def _claim_line(claim, item_id):
    """一条 claim 的摘要行：值+单位、原文上下文、item_id 回查线索。

    claims 是正则从原文抽的「数字+单位+上下文」，不是校验过的事实；
    这里只逐字转述原文片段，供模型引用时带 [n] 并让读者按 item_id 回查。
    """
    value = _fmt_claim_value(claim.get("value"))
    unit = str(claim.get("unit") or "").strip()
    if unit and (unit in ("%", "％") or any("\u4e00" <= ch <= "\u9fff" for ch in unit)):
        head = value + unit
    else:
        head = (value + " " + unit).strip()
    ctx = " ".join(str(claim.get("context") or "").split())
    tail = f"（item_id={item_id}）" if item_id else ""
    return f"  ↳ {head}｜{ctx}{tail}" if ctx else f"  ↳ {head}{tail}"


def _claim_entries(item):
    """memo json 里 materials 条目的 claims 数组：只带证据字段；没有返回 []。"""
    out = []
    for c in item.get("claims") or []:
        if not isinstance(c, dict) or c.get("value") is None:
            continue
        out.append({
            "value": c.get("value"),
            "unit": c.get("unit") or "",
            "context": c.get("context") or "",
            "item_id": c.get("item_id") or item.get("id") or "",
        })
    return out


def _materials_meta(items):
    """memo json 的 materials 索引：编号→标题/来源/日期/链接，有 claim 的附 claims。"""
    out = []
    for i, it in enumerate(items, 1):
        entry = {"n": i, "title": (it.get("title") or "").strip(),
                 "source": it.get("source") or "",
                 "published": (it.get("published") or "")[:10],
                 "link": (it.get("link") or "").strip()}
        cl = _claim_entries(it)
        if cl:
            entry["claims"] = cl
        out.append(entry)
    return out


def material(items):
    lines = []
    for i, it in enumerate(items, 1):
        summary = (it.get("summary") or "")[:200].replace("\n", " ")
        link = (it.get("link") or "").strip()
        tail = " " + link if link else ""
        bg = "〔背景·未命中检索〕" if (it.get("matched") is False or it.get("fallback") is True) else ""
        lines.append(f"[{i}] {bg}({digest._source_display(it['source'])} · {it['published'][:10]}) {it['title']} — {summary}{tail}")
        for c in it.get("claims") or []:
            if isinstance(c, dict) and c.get("value") is not None:
                lines.append(_claim_line(c, str(c.get("item_id") or it.get("id") or "")))
    return "\n".join(lines)


def grounding_material(items):
    """接地校验用的材料文本：与提示词同一份材料，但去掉 item_id 标识符。

    claim 的值与原文上下文是证据数字，应当进入 grounding 的允许集；item_id 是
    标识符（sha1 十六进制里会夹带数字），不是论据，去掉后避免这些数字被误放行。
    """
    return _CLAIM_ID_MARK_RE.sub("", material(items))


def valid_meta(meta):
    """结构完整性：至少 2 个情景、至少 1 个触发条件，且不是「情报不足」的退化输出。"""
    scen = meta.get("scenarios") or []
    trig = meta.get("triggers") or []
    if len(scen) < 2 or not trig:
        return False
    names = " ".join(str(s.get("name", "")) for s in scen if isinstance(s, dict))
    return not ("情报不足" in names or "无法评估" in names)


def market_table():
    """最新硬数据表（market_series），供模板注入。没有数据时返回一句说明，不编数字。"""
    try:
        import market_collect
        latest = store.latest_market()
    except Exception:  # noqa: BLE001 — 市场表不可用也不阻断备忘录生成
        return "（市场数据暂不可用，以下备忘录不得引用任何利率/汇率数值。）"
    if not latest:
        return "（市场数据暂不可用，以下备忘录不得引用任何利率/汇率数值。）"
    lines = ["| 指标 | 最新值 | 日期 | 来源 |", "|---|---|---|---|"]
    for name in market_collect.SERIES:
        row = latest.get(name)
        if not row:
            continue
        info = market_collect.SERIES[name]
        lines.append("| %s | %s | %s | %s |" % (
            info["label"], info["fmt"].format(row["value"]), row["date"], row["source"]))
    return "\n".join(lines)


def previous_memo(out_dir, slug, today_str):
    """同一 slug 最近的一份更早备忘录：返回 (文件名, data dict)；没有返回 (None, None)。

    只认日期严格早于 today_str 的文件，避免把今天已生成的那份当成「上期」。
    """
    best = None
    try:
        names = sorted(os.listdir(out_dir))
    except OSError:
        return None, None
    for name in names:
        if not name.endswith(".json"):
            continue
        m = re.match(r"^(\d{4}-\d\d-\d\d)-(.+)\.json$", name)
        if not m or m.group(2) != slug or m.group(1) >= str(today_str)[:10]:
            continue
        if best is None or m.group(1) > best[0]:
            best = (m.group(1), name)
    if not best:
        return None, None
    try:
        with open(os.path.join(out_dir, best[1]), encoding="utf-8") as f:
            return best[1], json.load(f)
    except Exception:  # noqa: BLE001
        return best[1], None


def delta_block(prev):
    """上期对照段：注入提示词，让模型对概率变化给出理由，而不是每次从零编一套。

    prev 为 (文件名, data) 或 None。首版只说明「无上期可比」，不要求写变化段。
    """
    if not prev or not prev[1]:
        return "上期对照：这是该问题的首版备忘录，没有上一版可比，不需要写变化段。\n\n"
    fname, data = prev
    scen = data.get("scenarios") or []
    lines = " / ".join(
        "%s %s%%" % (s.get("name", "?"), s.get("prob", "?"))
        for s in scen if isinstance(s, dict)) or "（上期无情景数据）"
    return (
        "上期对照（%s）：%s。\n"
        "请在正文第 1 节末尾写一小段「较上期变化」：逐个情景说明概率是上调、下调还是不变，"
        "以及变化的证据理由（必须引用本次材料的 [n] 编号）；若本次情景名称与上期不同，"
        "说明新旧情景的对应关系。禁止无理由地改概率。\n\n"
        % (fname, lines))


def build_prompt(question, horizon, days, items, prev=None, pillar=None):
    """拼一条备忘录的完整提示词：问题 + 情报材料 + 最新硬数据表 + 主线框架 + 上期对照。"""
    prompt = TEMPLATE.format(question=question, horizon=horizon, days=days,
                             n=len(items), material=material(items),
                             market_table=market_table(),
                             calibration=_calibration_block())
    marker = "**输出顺序硬要求**"
    if marker in prompt:
        prompt = prompt.replace(marker, frameworks.block(pillar) + delta_block(prev) + marker, 1)
    else:
        prompt = frameworks.block(pillar) + delta_block(prev) + prompt
    return prompt


def _calibration_block():
    """P2：历史子预测的校准偏差回流到 prompt；样本不足或出错时为空。"""
    try:
        fb = forecast.prompt_feedback()
    except Exception:  # noqa: BLE001 — 回流失败不阻断备忘录
        fb = ""
    return ("\n历史校准反馈：\n" + fb + "\n") if fb else ""


# 与 market_collect.FORECASTABLE 保持一致（tests/test_series_g1.py 校验）；日频才能自动结算
FORECAST_SERIES = {"DFF", "ECBDFR", "DGS2", "DGS10", "US210", "USDCNY", "EURUSD", "USDJPY",
                   "DTWEXBGS", "BRENT", "WTI", "HHGAS", "USHY", "VIX",
                   "T10YIE", "DFII10"}


def clean_forecasts(raw, now):
    """只留格式合格、序列已知、结算日在生成日之后的子预测；id 去重。"""
    out, seen = [], set()
    for f in raw or []:
        f = forecast.normalize(f, known_series=FORECAST_SERIES)
        if not f or f["id"] in seen:
            continue
        if f["resolution"]["date"] <= now.date().isoformat():
            continue
        seen.add(f["id"])
        out.append(f)
    return out


def clean_thesis(raw):
    """A2：推导链机读版。只留字符串字段与合规的 chain/drivers；不合格返回 None。"""
    if not isinstance(raw, dict):
        return None
    out = {k: str(raw[k]).strip()[:400] for k in ("state", "priced", "view", "edge")
           if isinstance(raw.get(k), str) and raw[k].strip()}
    chain = [str(c).strip()[:200] for c in (raw.get("chain") or []) if isinstance(c, str) and c.strip()]
    if chain:
        out["chain"] = chain[:6]
    drivers = []
    for d in raw.get("drivers") or []:
        if isinstance(d, dict) and d.get("variable"):
            drivers.append({k: str(d.get(k) or "")[:120] for k in ("variable", "series", "range", "scenario")})
    if drivers:
        out["drivers"] = drivers[:6]
    return out or None


def _parse_memo_date(value):
    """把 review_date 解析成 date；缺失或不合法返回 None（不抛异常）。"""
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def auto_score_memo(memo_path, scores_path=None):
    """给 memo 评结构分并写入 scores.jsonl（Week 5）。

    生成时即登记结构分，review.py / calibration 页立即可用，不再靠
    事后手工补跑 score.py --all。失败向上抛，由调用方兜住：评分挂了
    不能把已经落盘的备忘录作废。scores_path 缺省用仓库根的 scores.jsonl，
    测试可注入临时路径。返回 (分数, 扣分列表)。
    """
    m = memo.load_memo(memo_path)
    s, deductions = scoring.structural_score(m)
    if scores_path:
        scoring.record_structural(m, s, deductions, path=scores_path)
    else:
        scoring.record_structural(m, s, deductions)
    return s, deductions


def run_question(q, out_dir, now):
    """生成一条备忘录，返回 (slug, ok, detail)。"""
    question = q["question"]
    days = int(q.get("days", 30))
    horizon = int(q.get("horizon", 90))
    items_n = int(q.get("items", 120))
    slug = q.get("slug") or hashlib.sha1(question.encode()).hexdigest()[:6]
    name = f"{now.strftime('%Y-%m-%d')}-{slug}"

    if os.path.exists(os.path.join(out_dir, name + ".md")):
        return slug, True, f"skip (exists: {name}.md)"

    items = attach_claims(store.search(question, limit=items_n, days=days))
    if not items:
        return slug, False, "no intel available; run collect first"

    prev = previous_memo(out_dir, slug, now.strftime("%Y-%m-%d"))
    prompt = build_prompt(question, horizon, days, items, prev=prev, pillar=q.get("pillar"))
    # JSON 块已被挪到模板最前：即使正文被截断，结构数据也一定先落盘，
    # 所以直接用 64k 预算，不需要「先 32k 再翻倍」这条兜底。
    # 拿不到合规 JSON 时把校验原因回灌让模型改（复用 PR #68 complete_json 的思路）；
    # 两轮修不好写死信留证，并如实返回失败，不产出残缺备忘录。
    def _short_forecasts(candidate):
        """结算日在生成日 +14 天以内的子预测条数（L2：反馈要快）。"""
        n = 0
        for f in candidate.get("forecasts") or []:
            d = str((((f or {}).get("resolution") or {}).get("date") or ""))[:10]
            try:
                dd = datetime.strptime(d, "%Y-%m-%d").date()
            except ValueError as exc:
                log.debug("decide.bad_forecast_date", value=d, error=str(exc)[:80])
                continue
            if 0 < (dd - now.date()).days <= 14:
                n += 1
        return n

    def _check_loose(candidate):
        if valid_meta(candidate):
            return True, ""
        scen = len(candidate.get("scenarios") or [])
        trig = len(candidate.get("triggers") or [])
        return False, (
            "需要至少 2 个互斥情景（当前 %d 个）和至少 1 个触发条件（当前 %d 个），"
            "且情景名不能是「情报不足」或「无法评估」" % (scen, trig))

    def _check(candidate):
        ok, why = _check_loose(candidate)
        if not ok:
            return False, why
        n_short = _short_forecasts(candidate)
        if n_short < 2:
            return False, ("forecasts 里结算日在 14 天内的子预测只有 %d 条，至少要 2 条"
                           "（供系统两周内就结算、回报校准）" % n_short)
        return True, ""

    try:
        meta, body = llm.chat_json(prompt, system=SYSTEM, check=_check, timeout=480,
                                   max_tokens=64000, repair_attempts=2,
                                   kind="decide.meta", return_raw=True)
    except llm.StructuredOutputError as exc:
        # 短周期不达标不该让整份备忘录消失：退回宽松校验再试一次，并留痕
        log.warn("decide.short_forecast_unsatisfied", slug=slug, error=str(exc)[:200])
        try:
            meta, body = llm.chat_json(prompt, system=SYSTEM, check=_check_loose,
                                       timeout=480, max_tokens=64000,
                                       repair_attempts=2, kind="decide.meta",
                                       return_raw=True)
        except llm.StructuredOutputError as exc2:
            return slug, False, "LLM output incomplete: %s" % exc2
    # 复核日兜底：horizon 90 天的备忘录若把 review_date 写到 3 周后，
    # 情景还没被验证就失效，复盘得分失真。偏差 >7 天一律校正为生成日+horizon，
    # 并把模型原值留在 review_date_raw，便于事后核查模型是否跑偏。
    review_fixed = None
    raw_review = meta.get("review_date")
    want = (now.date() + timedelta(days=horizon))
    got = _parse_memo_date(raw_review)
    if got is None or abs((got - want).days) > 7:
        meta["review_date_raw"] = raw_review
        meta["review_date"] = want.isoformat()
        review_fixed = (raw_review, meta["review_date"])
    meta["forecasts"] = clean_forecasts(meta.get("forecasts"), now)
    try:
        meta["short_forecasts"] = sum(
            1 for f in meta["forecasts"]
            if 0 < (datetime.strptime(str(f["resolution"]["date"])[:10], "%Y-%m-%d").date()
                    - now.date()).days <= 14)
    except Exception as exc:  # noqa: BLE001 — 统计失败不影响落盘
        log.debug("decide.short_forecast_stat_failed", error=str(exc)[:120])
        meta["short_forecasts"] = None
    meta["thesis"] = clean_thesis(meta.get("thesis"))
    # 触发器写法体检（移植自 PR #68）：只记录、不阻断。一份 triggers 写得不完美、
    # 但正文完整的备忘录，远比因为触发器不合格而丢掉整篇判断有价值。
    # 结果同时进 meta（可追溯）与日志（可统计）。
    try:
        import trigger_lint
        _lint = trigger_lint.lint_triggers(meta.get("triggers") or [])
        meta["trigger_lint"] = _lint.to_dict()
        if _lint.findings:
            log.warn("decide.trigger_lint", errors=len(_lint.errors),
                     warns=len(_lint.warns), codes=_lint.codes())
    except Exception as exc:  # noqa: BLE001 — 体检失败不影响备忘录本身
        log.debug("decide.trigger_lint_failed", error=str(exc)[:200])
    meta.update({
        "question": question,
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "horizon_days": horizon,
        "items_used": len(items),
        "previous_memo": prev[0] if prev else None,
        "previous_scenarios": (prev[1] or {}).get("scenarios") if prev and prev[1] else None,
        "sources": sorted({it["source"] for it in items}),
        # 可追溯性：编号 → 标题/来源/发布时间/原文链接，正文里的 [n] 可逐条核对；
        # 有 claim 的条目附 claims（数字+单位+上下文+item_id），没有就不加该键
        "materials": _materials_meta(items),
    })
    # 接地校验（只提示，不阻断）：§2/§9 里既不在材料里、也不在硬数据表里的数字记下来，
    # 让「编数字」在战绩页上可见，而不是等到复盘时才发现。
    grounding = None
    try:
        grounding = scoring.check_grounding(
            meta, body, materials_text=grounding_material(items),
            market_values={k: v.get("value") for k, v in store.latest_market().items()})
        meta["grounding"] = grounding
    except Exception:  # noqa: BLE001
        grounding = None
    try:  # A4：分析分（推导质量），与结构分并列；失败不阻断
        import analysis_score
        _as, _ad = analysis_score.analysis_score(meta, body)
        meta["analysis"] = {"score": _as, "deductions": [{"points": p, "reason": r} for p, r in _ad]}
    except Exception as exc:  # noqa: BLE001
        # 分析分算不出来不阻断落盘，但要留痕：否则读者会以为这份 memo 是 0 分
        log.warn("decide.analysis_score_failed", error=str(exc)[:200])
    # P3：材料链接 Wayback 存档（不阻断主流程；GEOINTEL_WAYBACK_ENABLED=1 才生效）
    try:
        wb_map = wayback.archive_materials(meta.get("materials") or [])
        if wb_map:
            # 把存档 URL 写回 materials 条目，供战绩页/知识库可溯源性审计使用
            for m_entry in meta.get("materials") or []:
                link = m_entry.get("link")
                if link and link in wb_map and wb_map[link]:
                    m_entry["archived"] = wb_map[link]
            archived_n = sum(1 for v in wb_map.values() if v)
            log.info("decide.wayback_archived", slug=slug,
                     total=len(wb_map), archived=archived_n)
    except Exception as exc:  # noqa: BLE001
        log.warn("decide.wayback_failed", slug=slug, error=str(exc)[:200])

    jsonio.dump_json(os.path.join(out_dir, name + ".json"), meta, indent=1)

    header = ("---\n"
              f"question: {question}\n"
              f"generated_at: {now.strftime('%Y-%m-%dT%H:%M:%SZ')}\n"
              f"horizon_days: {horizon}\n"
              f"items_used: {len(items)}\n"
              "---\n\n")
    memo_path = os.path.join(out_dir, name + ".md")
    with open(memo_path, "w", encoding="utf-8") as _f:
        _f.write(header + body.strip() + "\n")
    detail = f"written: {name}.md  scenarios={len(meta.get('scenarios') or [])} " \
             f"triggers={len(meta.get('triggers') or [])} " \
             f"forecasts={len(meta['forecasts'])}"
    if review_fixed:
        detail += f"  review_date {review_fixed[0]!r} -> {review_fixed[1]}"
    if grounding and grounding.get("unsupported_numbers"):
        bad = grounding["unsupported_numbers"]
        detail += ("  grounding: %d 个数字在材料里找不到出处（前 3 个：%s）"
                   % (len(bad), ", ".join(str(x) for x in bad[:3])))
    # Week 5：落盘即评结构分；失败不阻断备忘录，只留提示。
    try:
        s, deductions = auto_score_memo(memo_path)
        detail += f"  structural={s}/100"
        for pts, reason in deductions:
            print(f"  {slug} 扣分 -{pts}：{reason}", flush=True)
    except Exception as e:  # noqa: BLE001
        detail += f"  scoring failed: {type(e).__name__} {e}"
    return slug, True, detail


def run_questions(path):
    """questions.json 模式：逐条生成，跳过已存在的，状态写回。"""
    with open(path, encoding="utf-8") as _f:
        qs = json.load(_f)
    if isinstance(qs, dict):
        qs = qs.get("questions", [])
    out_dir = os.path.join(HERE, "out", "decisions")
    os.makedirs(out_dir, exist_ok=True)
    now = datetime.now(timezone.utc)
    results = []
    for q in qs:
        slug, ok, detail = run_question(q, out_dir, now)
        results.append({"slug": slug, "question": q["question"], "ok": ok, "detail": detail})
        print(f"  {slug}: {detail}", flush=True)
    jsonio.dump_json(path + ".state.json", results, indent=1)
    bad = [r for r in results if not r["ok"]]
    if bad:
        print(f"{len(results) - len(bad)}/{len(results)} ok, {len(bad)} failed", file=sys.stderr)
        return 2
    print(f"{len(results)}/{len(results)} ok", flush=True)
    render.build()
    return 0


def latest_days(out_dir):
    """slug -> 最新备忘录日期（用于轮转时挑最久没更新的问题）。"""
    latest = {}
    for path in glob.glob(os.path.join(out_dir, "*.json")):
        name = os.path.basename(path)[:-5]
        m = re.match(r"^(\d{4}-\d\d-\d\d)-(.+)$", name)
        day, slug = (m.group(1), m.group(2)) if m else ("", name)
        if slug not in latest or day > latest[slug]:
            latest[slug] = day
    return latest


def _rotation_questions(path, fallback):
    """按 questions.json 现有题重建 state 的题单；文件读不到时退回调用方传入的 qs。

    补题（replenish）之后若还没轮转过，调用方的 qs 可能是旧快照（曾出现 state 10 行
    而 questions.json 已 15 题）；以磁盘上的 questions.json 为准即可自愈。
    """
    data = jsonio.load_json(path, None)
    if isinstance(data, dict):
        data = data.get("questions")
    if isinstance(data, list):
        return [q for q in data if isinstance(q, dict) and q.get("question")]
    return list(fallback or [])


def write_rotation_state(path, out_dir, qs, latest, today_slug=None, detail=""):
    """轮转模式的状态文件：每个问题的最新备忘录日期 + 本次轮到谁。

    旧版只有 run_questions 写 state.json，每日轮转从不更新，文件会永远停在
    第一次全量运行的那天（线上曾停在 2026-11-21），读者会误以为系统没在跑。
    每次按 questions.json 现有题重建，避免补题后 state 停在旧题数。
    """
    rows = []
    for q in _rotation_questions(path, qs):
        slug = q.get("slug") or hashlib.sha1(q["question"].encode()).hexdigest()[:6]
        rows.append({"slug": slug, "question": q["question"],
                     "latest_memo": latest.get(slug) or "",
                     "generated_today": slug == today_slug, "detail": detail if slug == today_slug else ""})
    try:
        jsonio.dump_json(path + ".state.json", rows, indent=1)
    except OSError as exc:
        # 静默写失败 = 轮转状态丢失，下次会误判「今天已生成」，必须留痕
        log.error("decide.rotation_state_write_failed",
                  path=path + ".state.json", error=str(exc))


# 每题最多做几版。做满即退役——否则固定题池会被 run_rotate 每 10 天原地轮一遍
# （实测 ifi-rates-fx 已做 8 次、global-policy-rates 12-13 与 12-23 重复）。
MAX_ROUNDS = 2


def memo_counts(out_dir):
    """slug -> 已生成的备忘录数量（按 out/decisions 的文件名统计）。"""
    counts = {}
    for path in glob.glob(os.path.join(out_dir, "*.json")):
        name = os.path.basename(path)[:-5]
        m = re.match(r"^\d{4}-\d\d-\d\d-(.+)$", name)
        if m:
            counts[m.group(1)] = counts.get(m.group(1), 0) + 1
    return counts


def _slug_of(q):
    return q.get("slug") or hashlib.sha1(q["question"].encode()).hexdigest()[:6]


def run_rotate(path):
    """每日轮转：只生成「最久没更新」的一个问题。

    问题集里的题分摊到每天，站点每天都有新备忘录，单次只占一个模型的生成时间。
    """
    with open(path, encoding="utf-8") as _f:
        qs = json.load(_f)
    if isinstance(qs, dict):
        qs = qs.get("questions", [])
    if not qs:
        print("no questions", file=sys.stderr)
        return 2
    out_dir = os.path.join(HERE, "out", "decisions")
    os.makedirs(out_dir, exist_ok=True)
    latest = latest_days(out_dir)
    counts = memo_counts(out_dir)

    def age(q):
        return latest.get(_slug_of(q), "")

    pool = [q for q in qs if counts.get(_slug_of(q), 0) < MAX_ROUNDS]
    if not pool:
        # 题池耗尽（每题都做满 MAX_ROUNDS 版）→ 让 LLM 基于近期材料出新题
        try:
            import question_pool
            added = question_pool.replenish(path, n=5, out_dir=out_dir)
            log.info("decide.replenish", added=len(added or []))
            if added:
                with open(path, encoding="utf-8") as _f:
                    qs = json.load(_f)
                if isinstance(qs, dict):
                    qs = qs.get("questions", [])
                pool = [q for q in qs if counts.get(_slug_of(q), 0) < MAX_ROUNDS]
        except Exception as exc:  # noqa: BLE001
            log.warn("decide.replenish_failed", error=str(exc)[:200])
    if not pool:
        # 补题失败也不能断更：退回全部题里最久没更新的那题
        pool = qs

    q = min(pool, key=age)
    slug, ok, detail = run_question(q, out_dir, datetime.now(timezone.utc))
    print(f"  {slug}: {detail}", flush=True)
    write_rotation_state(path, out_dir, qs, latest_days(out_dir), today_slug=slug, detail=detail)
    if not ok:
        return 2
    render.build()
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="?")
    ap.add_argument("--questions", default="")
    ap.add_argument("--rotate", action="store_true",
                    help="配合 --questions：只生成最久没更新的一个问题")
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--horizon", type=int, default=90)
    ap.add_argument("--items", type=int, default=120)
    ap.add_argument("--slug", default="")
    ap.add_argument("--pillar", default="",
                    help="主线名（同 --questions 里每题的 pillar），注入分析框架卡片")
    ap.add_argument("--out-dir", default=os.path.join(HERE, "out", "decisions"))
    args = ap.parse_args()

    if args.questions:
        return run_rotate(args.questions) if args.rotate else run_questions(args.questions)

    if not args.question:
        ap.error("question is required (or use --questions)")
    now = datetime.now(timezone.utc)
    slug, ok, detail = run_question(
        {"question": args.question, "days": args.days, "horizon": args.horizon,
         "items": args.items, "slug": args.slug,
         "pillar": args.pillar or None}, args.out_dir, now)
    print(detail, flush=True)
    render.build()
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
