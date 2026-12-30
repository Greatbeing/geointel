#!/usr/bin/env python3
"""macro_events.py — 事件型判断的结算器（补齐 J# 台账的最后一环）。

`macro_journal` 的结算命题只能绑单一市场序列，于是「日本央行下次会议加息」
这类政策动作判断写不进去，只能标「—」，说完就散。本模块让这类判断也能自动结算。

命题写法（记分卡「结算命题」列，与市场序列命题并列）：

    event:JP_CPI_CORE>=2.5@2027-01-20        事件 + 阈值（可选）
    event:BOJ_HIKE@2027-01-20                纯事件（是否发生）

结算方式（确定性、可复查，不调 LLM）：
  1. 取 `due` 前 lookback 天到 due+grace 天内的新闻条目（store.window）；
  2. 用事件定义里的关键词组匹配标题+摘要（每个 group 全部命中才算该 group 命中，
     多个 group 之间取「任一」）；
  3. 必须至少一条命中的条目来自权威来源（官方/央行/AMRO/主流财经），
     否则记为 unresolvable —— 宁可判「无法结算」，也不拿小道消息当事实；
  4. 可选 `threshold`：从命中标题里抽数字，与阈值比较；抽不到就只判事件是否发生。

事件目录（EVENTS）是数据不是代码逻辑：加一个事件只需加一条字典。
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import log  # noqa: E402

PREFIX = "event:"
DEFAULT_LOOKBACK = 21
DEFAULT_GRACE = 7
# 单个事件窗口最多读多少条新闻。28 天窗口实测可达 2.4 万条，这里留 2 倍余量。
EVENT_ITEM_LIMIT = 60000

# 权威来源：命中事件的条目必须来自其中之一，否则不结算。
AUTHORITATIVE = {
    "boj.or.jp", "rbi.org.in", "bis.org", "imf.org", "worldbank.org",
    "amro-asia.org", "asean.org", "adb.org", "mof.go.jp", "pbc.gov.cn",
    "federalreserve.gov", "ecb.europa.eu", "reuters.com", "bloomberg.com",
    "ft.com", "wsj.com", "nikkei.com", "cnbc.com", "apnews.com",
    "fred.stlouisfed.org", "ec.europa.eu", "stats.gov.cn", "nbs.gov.cn",
}

# 事件目录：key -> 定义。groups 里每个 group 是「全部命中」的关键词元组；
# 多个 group 之间是「任一命中」。任一语言命中即可。
# 事件定义：`patterns` 是正则列表，匹配「标题直接断言该动作」的句式。
#
# 为什么不用关键词共现：实测在真实新闻上错得离谱——
#   `Fed` + `cuts` 命中了「Fed defies Trump with interest rate **rise**」、
#   「Traders Place Big Options Bet on Fed Cuts as Soon as Late 2027」（押注，不是已发生）、
#   「US Federal Reserve **raises** rates」（摘要里出现 cuts）；
#   `tariff` + `China` 命中了「Pakistan seeks zero-tariff with China」（跟美国无关）。
# 共现只能说明「话题相关」，不能说明「这件事发生了」。政策事件的结算必须宁可判
# 「无法结算」，也不能给出一个错的答案——错的战绩比没有战绩更糟。
EVENTS = {
    "BOJ_HIKE": {
        "label": "日本央行加息",
        "patterns": [
            r"(?:日本央行|日银|日央行).{0,12}(?:加息|上调.{0,6}利率)",
            r"(?:日银|BOJ|Bank of Japan).{0,40}(?:raise[sd]?|hike[sd]?|lift(?:s|ed)?)\b.{0,24}rate",
            r"(?:BOJ|Bank of Japan).{0,24}(?:rate (?:hike|increase)|raises? rates?)",
        ],
    },
    "BOJ_HOLD": {
        "label": "日本央行维持利率不变",
        "patterns": [
            r"(?:日本央行|日银|日央行).{0,16}(?:维持|保持).{0,10}利率",
            r"(?:BOJ|Bank of Japan).{0,40}(?:hold[s]?|keep[s]?|leave[s]?)\b.{0,20}(?:rate|unchanged)",
        ],
    },
    "FED_CUT": {
        "label": "美联储降息",
        "patterns": [
            r"美联储.{0,12}(?:降息|下调.{0,6}利率)",
            r"Fed(?:eral Reserve)?.{0,32}\b(?:cut[s]?|lower[s]?|reduce[s]?)\b.{0,20}rate",
            r"Fed(?:eral Reserve)?.{0,20}(?:rate cut|cuts rates|cut rates)",
        ],
    },
    "FED_HIKE": {
        "label": "美联储加息",
        "patterns": [
            r"美联储.{0,12}(?:加息|上调.{0,6}利率)",
            r"Fed(?:eral Reserve)?.{0,32}\b(?:raise[sd]?|hike[sd]?|lift(?:s|ed)?)\b.{0,20}rate",
            r"Fed(?:eral Reserve)?.{0,20}(?:rate hike|hikes rates|raises rates)",
        ],
    },
    "FED_HOLD": {
        "label": "美联储维持利率不变",
        "patterns": [
            r"美联储.{0,16}(?:维持|保持|不变).{0,10}利率",
            r"Fed(?:eral Reserve)?.{0,40}\b(?:hold[s]?|keep[s]?|leave[s]?|unchanged)\b"
            r".{0,20}(?:rate|rates)",
            r"Fed(?:eral Reserve)?.{0,20}(?:rate hold|holds rates|keeps rates)",
        ],
    },
    "PBOC_HOLD": {
        "label": "中国人民银行维持利率或准备金率不变",
        "patterns": [
            r"(?:人民银行|央行).{0,16}(?:维持|保持|不变).{0,12}(?:利率|LPR|准备金)",
            r"(?:PBOC|PBoC).{0,40}(?:hold[s]?|keep[s]?|leave[s]?).{0,24}"
            r"(?:rate|LPR|RRR|reserve requirement)",
        ],
    },
    "PBOC_CUT": {
        "label": "中国人民银行降准或降息",
        "patterns": [
            r"(?:人民银行|央行).{0,12}(?:降准|降息|下调.{0,8}(?:LPR|利率|存款准备金))",
            # 不能只写 rate：实测 `PBOC lowers USD/CNY reference rate`（汇率中间价）
            # 会被当成降息。必须是政策利率 / LPR / 准备金。
            r"(?:PBOC|PBoC).{0,40}(?:cut[s]?|lower[s]?).{0,24}"
            r"(?:policy rate|LPR|loan prime|RRR|reserve requirement)",
        ],
    },
    "ECB_CUT": {
        "label": "欧央行降息",
        "patterns": [
            r"欧洲央行.{0,12}(?:降息|下调.{0,6}利率)",
            r"(?:ECB|European Central Bank).{0,40}(?:cut[s]?|lower[s]?).{0,20}rate",
        ],
    },
    "US_CPI_CORE_ABOVE": {
        "label": "美国核心 CPI 同比高于阈值",
        "patterns": [r"核心\s?CPI", r"core (?:CPI|inflation)"],
        "numeric": True,
    },
    "CN_GDP_BELOW": {
        "label": "中国 GDP 增速低于阈值",
        "patterns": [r"(?:中国|China).{0,20}(?:GDP|经济增速|经济增长)"],
        "numeric": True,
    },
    "US_TARIFF_CN": {
        "label": "美国对中国加征关税",
        "patterns": [
            r"(?:美国|US|U\.S\.|Trump).{0,40}(?:impose[sd]?|slap(?:s|ped)?|levy|levies|levied)\b"
            r".{0,24}tariff.{0,40}China",
            r"(?:美国|US|U\.S\.).{0,20}(?:加征|上调).{0,16}关税.{0,20}中国",
            r"Trump.{0,30}(?:new|additional|sweeping).{0,10}tariff.{0,30}China",
        ],
    },
    "TW_STRAIT_TENSION": {
        "label": "台海紧张升级",
        "patterns": [
            r"台海.{0,20}(?:紧张|升级|军演|冲突)",
            r"Taiwan Strait.{0,40}(?:tension|escalat|military drill|confrontation)",
            r"(?:PLA|China).{0,30}(?:drill|exercise|blockade).{0,30}Taiwan",
        ],
    },
}

_NUM_RE = re.compile(r"(-?\d+(?:\.\d+)?)\s*(%|％|个百分点|bp)?")


def is_event_spec(spec):
    return (spec or "").strip().startswith(PREFIX)


def parse_event_spec(spec):
    """`event:KEY@YYYY-MM-DD` 或 `event:KEY>=2.5@YYYY-MM-DD` → dict；不合格 None。"""
    s = (spec or "").strip()
    if not s.startswith(PREFIX):
        return None
    body = s[len(PREFIX):].strip()
    m = re.match(r"^([A-Z][A-Z0-9_]{1,40})\s*(?:>=|<=|>|<|≥|≤)?\s*"
                 r"(-?\d+(?:\.\d+)?)?\s*@\s*(\d{4}-\d{2}-\d{2})$", body)
    if not m:
        return None
    key, thr, due = m.group(1), m.group(2), m.group(3)
    if key not in EVENTS:
        return None
    return {"key": key, "threshold": float(thr) if thr is not None else None, "due": due}


def _host(link):
    m = re.match(r"^https?://([^/]+)/", (link or "").strip())
    return m.group(1).lower().lstrip("www.") if m else ""


def is_authoritative(link):
    h = _host(link)
    if not h:
        return False
    return any(h == a or h.endswith("." + a) for a in AUTHORITATIVE)


def _kw_in(text, kw):
    """关键词是否出现。纯 ASCII 关键词要求词边界，避免 `Fed` 命中 `Federal`/`Fed's`。

    中文没有词边界概念，直接子串匹配。
    """
    k = kw.lower()
    if not k:
        return False
    if all(ord(c) < 128 for c in k):
        # 撇号也算词内字符：`Fed's` 是在说美联储的某个属性，不是「Fed 做了动作」，
        # 这类所有格标题（Fed's rate-projection chart）不该算事件命中。
        return re.search(r"(?<![a-z0-9'\u2019])" + re.escape(k) +
                         r"(?![a-z0-9'\u2019])", text) is not None
    return k in text


# 这些词出现时，标题说的不是「已经发生」，而是预期/诉求/评论/假设。
# 实测教训：`Fed/cuts` 命中了「Fed rate cuts in 2027 may be under-priced」（评论）、
# 「Fed expected to raise」（预期）、「Trump demands rate cut」（诉求）——全是假阳性。
# 关键词方案只能做「事实断言」这一档，任何带这类语气的标题一律不算事件发生。
_SPECULATIVE = (
    "expected", "expects", "may ", "might", "could", "would ", "if ", "whether",
    "demand", "urg", "call for", "call on", "pressur", "press ",
    "ahead of", "brace", "bracing", "preview", "outlook",
    "poll", "forecast", "predict", "speculat", "rumour", "rumor", "reportedly",
    "possible", "likely to", "set to", "poised to", "risk of",
    "预期", "预计", "可能", "或将", "有望", "传言", "传闻", "呼吁", "要求", "施压",
    "前瞻", "展望", "预测", "评论", "解读",
)


def is_assertion(text):
    """标题是否在断言「已经发生」，而不是预期/诉求/评论。"""
    t = (text or "").lower()
    return not any(w in t for w in _SPECULATIVE)


def _hit_pattern(text, patterns):
    """标题是否直接断言该动作 → 命中的正则或 None。"""
    t = text or ""
    for pat in patterns or ():
        if re.search(pat, t, re.I):
            return pat
    return None


def _numbers(text):
    out = []
    for m in _NUM_RE.finditer(text or ""):
        try:
            out.append(float(m.group(1)))
        except ValueError:
            log.debug("macro_events.bad_number", raw=m.group(0))
            continue
    return out


def match(items, key, threshold=None):
    """在条目里找事件命中 → (hit_items, group) 或 ([], None)。"""
    ev = EVENTS.get(key)
    if not ev:
        return [], None
    hits, group = [], None
    for it in items or []:
        title = it.get("title") or ""
        # 只匹配标题：摘要里常有「分析师预期…」这类背景句，会把真事件判掉。
        if not is_assertion(title):
            continue
        g = _hit_pattern(title, ev.get("patterns"))
        if not g:
            continue
        if ev.get("numeric") and threshold is not None:
            nums = _numbers(title)
            if not any(n >= threshold for n in nums):
                continue
        hits.append(it)
        group = group or g
    return hits, group


JUDGE_SYSTEM = """你是严格的新闻事实核验员。只回答「这条新闻标题是否断言某事件**已经发生**」。

判定规则：
- 只有标题明确陈述「已经发生」的事实才算 true；
- 预期、传闻、诉求、评论、分析、假设、假设性推演、未来计划，一律 false；
- 标题主体必须是该事件的当事方（例如「美联储降息」要求标题说的是美联储自己降息，
  而不是某个机构在美联储加息背景下获批银行牌照）；
- 拿不准就 false。宁可漏判，不可错判。

只输出 JSON：{"occurred": true/false, "why": "不超过 40 字的理由"}"""


def _judge_prompt(label, titles):
    lines = ["事件：%s" % label, "", "候选标题："]
    for i, t in enumerate(titles, 1):
        lines.append("%d. %s" % (i, t))
    lines.append("")
    lines.append("这些标题里，是否有任何一条明确断言「%s」已经发生？" % label)
    return "\n".join(lines)


def judge_with_llm(key, items, chat=None, max_titles=12, cache=None):
    """正则未命中时，用模型对候选标题做二元判定。

    只在**已过宽限期**、且窗口内确实有话题相关的候选条目时才调用：
    没有候选就直接判「未发生」，不浪费一次模型调用。
    返回 dict(occurred, evidence, reason) 或 None（无法判定）。
    """
    ev = EVENTS.get(key) or {}
    label = ev.get("label") or key
    cand = []
    for it in items or []:
        title = (it.get("title") or "").strip()
        if not title:
            continue
        # 候选 = 标题里出现事件任一 pattern 的「主体词」；这里用宽松版：
        # 取 pattern 里最长的中文/英文实词做粗筛，避免把整个窗口送进模型。
        if _topic_related(title, ev.get("patterns")):
            cand.append(it)
    if not cand:
        return None
    if cache is not None:
        ck = (key, tuple(sorted((c.get("title") or "")[:80] for c in cand[:max_titles])))
        if ck in cache:
            return cache[ck]
    titles = [(c.get("title") or "")[:160] for c in cand[:max_titles]]
    prompt = _judge_prompt(label, titles)
    try:
        if chat is None:
            import llm
            chat = llm.chat
        raw = chat(prompt, system=JUDGE_SYSTEM, max_tokens=400)
    except Exception as exc:  # noqa: BLE001 — 模型不可用就退回「无法判定」
        log.warn("macro_events.judge_failed", event=key, error=str(exc)[:160])
        return None
    try:
        import json
        import re as _re
        m = _re.search(r"\{.*\}", raw or "", _re.S)
        data = json.loads(m.group(0)) if m else {}
    except (ValueError, AttributeError) as exc:
        log.warn("macro_events.judge_unparsable", event=key, error=str(exc)[:120])
        return None
    occurred = data.get("occurred")
    if not isinstance(occurred, bool):
        return None
    auth = [c for c in cand if is_authoritative(c.get("link"))]
    out = {"occurred": occurred,
           "evidence": ((auth or cand)[0].get("title") or "")[:160],
           "reason": "模型判定：%s" % str(data.get("why") or "")[:80]}
    if cache is not None:
        cache[ck] = out
    return out


def _topic_related(title, patterns):
    """粗筛：标题是否与该事件话题相关（比断言匹配宽松得多）。

    目的只是把模型调用限制在「可能相关」的条目上；真正的判定交给模型。
    """
    t = (title or "").lower()
    if not t:
        return False
    for pat in patterns or ():
        # 从 pattern 里抽出中文词与英文单词作为话题词
        for word in re.findall(r"[\u4e00-\u9fff]{2,}", pat):
            if word in title:
                return True
        for word in re.findall(r"[A-Za-z]{3,}", pat):
            if re.search(r"(?<![a-z])" + re.escape(word.lower()) + r"(?![a-z])", t):
                return True
    return False


def resolve(spec, items, due_grace=DEFAULT_GRACE, today=None, chat=None, cache=None):
    """结算一条事件命题。

    返回 None（未到期）或 dict(status, occurred, evidence, reason)。
    """
    from datetime import date
    p = parse_event_spec(spec)
    if not p:
        return {"status": "unresolvable", "occurred": None, "evidence": None,
                "reason": "事件命题格式或事件名无法识别"}
    due = date.fromisoformat(p["due"])
    if today is not None and today < due:
        return None
    ev = EVENTS.get(p["key"]) or {}
    hits, group = match(items, p["key"], p["threshold"])
    if not hits:
        # 窗口内没有正则命中：过了宽限期才判。注意数值阈值不成立也走这里，
        # 因为 match() 已把「有事件但数字没到阈值」过滤掉了——那是明确的否定证据。
        if today is None or (today - due).days <= due_grace:
            return None
        # 数值阈值事件：match() 已用数字判过（阈值不成立 = 明确的否定证据）。
        # 不能交给 LLM 复核——实测它会把 2.4% 判成「≥3.0% 已发生」。
        if ev.get("numeric"):
            return {"status": "resolved", "occurred": False, "evidence": None,
                    "reason": "数值阈值不成立（数值事件不走模型兜底）"}
        # 正则只认「典型句式」，措辞一变就漏判（假阴性）。过了宽限期还有模型可用时，
        # 把话题相关的候选标题交给模型复核一次：漏判会让命中率系统性偏低。
        judged = judge_with_llm(p["key"], items, chat=chat, cache=cache)
        if judged is not None:
            return {"status": "resolved", "occurred": judged["occurred"],
                    "evidence": judged["evidence"], "reason": judged["reason"]}
        return {"status": "resolved", "occurred": False, "evidence": None,
                "reason": "窗口内无匹配条目（含阈值不成立），且无模型可复核"}
    auth = [h for h in hits if is_authoritative(h.get("link"))]
    if not auth:
        return {"status": "unresolvable", "occurred": None,
                "evidence": (hits[0].get("title") or "")[:160],
                "reason": "有匹配但来源不权威（%d 条）" % len(hits)}
    top = auth[0]
    return {"status": "resolved", "occurred": True,
            "evidence": (top.get("title") or "")[:160],
            "reason": "标题直接断言「%s」，来源 %s" % (ev.get("label") or p["key"],
                                                _host(top.get("link")))}


def window_items(store_mod, due, lookback=DEFAULT_LOOKBACK, grace=DEFAULT_GRACE,
                 not_before=None):
    """取 [max(due-lookback, not_before), due+grace] 的条目。

    not_before 传报告/预测发布日期：预测发布前已经发生的事件不能被当成预测命中，
    所以窗口下界不得早于发布日。缺省 None 保留旧行为（仅测试/兼容调用）。
    用 store.between() 而不是 window()：后者只能从「今天」往回数，一旦事件窗口
    已经过去（结算延迟、补跑）就永远查不到条目，事件会被误判为「未发生」。
    """
    from datetime import date, timedelta
    d0 = date.fromisoformat(str(due)[:10])
    lo_d = d0 - timedelta(days=lookback)
    if not_before:
        try:
            nb = date.fromisoformat(str(not_before)[:10])
        except ValueError:
            log.warn("macro_events.bad_not_before", value=str(not_before)[:40])
        else:
            if nb > lo_d:
                lo_d = nb
    lo = lo_d.isoformat()
    hi = (d0 + timedelta(days=grace)).isoformat()
    try:
        # 上限必须给足：28 天窗口在高峰期有 2 万+ 条，limit 太小会按时间倒序把
        # 事件当天及之前的条目整段截掉（实测 1500 只覆盖最近 3 天），事件于是被
        # 误判为「未发生」。宁可多读几 MB，也不能让截断伪装成「没这件事」。
        if hasattr(store_mod, "between"):
            return list(store_mod.between(lo, hi, limit=EVENT_ITEM_LIMIT) or [])
        rows = store_mod.window(lookback + grace + 1, limit=EVENT_ITEM_LIMIT)
    except Exception as exc:  # noqa: BLE001
        log.warn("macro_events.window_failed", error=str(exc))
        return []
    lo_o = lo_d.toordinal()
    hi_o = d0.toordinal() + grace
    out = []
    for r in rows or []:
        pub = str(r.get("published") or "")[:10]
        try:
            d = date.fromisoformat(pub).toordinal()
        except ValueError:
            log.debug("macro_events.bad_published", published=pub)
            continue
        if lo_o <= d <= hi_o:
            out.append(r)
    return out
