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
EVENTS = {
    "BOJ_HIKE": {
        "label": "日本央行加息",
        "groups": [
            ("日本央行", "加息"),
            ("日银", "加息"),
            ("BOJ", "hike"),
            ("BOJ", "raise"),
            ("Bank of Japan", "raise"),
            ("Bank of Japan", "hike"),
            ("Japan", "raise rates"),
            ("Japan", "rate hike"),
        ],
    },
    "BOJ_HOLD": {
        "label": "日本央行维持利率不变",
        "groups": [
            ("日本央行", "维持"),
            ("日银", "维持"),
            ("BOJ", "hold"),
            ("Bank of Japan", "hold"),
            ("Bank of Japan", "keep"),
        ],
    },
    "FED_CUT": {
        "label": "美联储降息",
        "groups": [("美联储", "降息"), ("Fed", "cut"), ("Fed", "cuts"),
                   ("Federal Reserve", "cut"), ("Federal Reserve", "cuts")],
    },
    "FED_HIKE": {
        "label": "美联储加息",
        "groups": [("美联储", "加息"), ("Fed", "hike"), ("Fed", "hikes"),
                   ("Fed", "raise"), ("Federal Reserve", "hike")],
    },
    "PBOC_CUT": {
        "label": "中国人民银行降准或降息",
        "groups": [("央行", "降准"), ("人民银行", "降息"), ("PBOC", "cut"),
                   ("PBOC", "reserve requirement")],
    },
    "ECB_CUT": {
        "label": "欧央行降息",
        "groups": [("欧央行", "降息"), ("ECB", "cut"), ("ECB", "cuts"),
                   ("European Central Bank", "cut")],
    },
    "US_CPI_CORE_ABOVE": {
        "label": "美国核心 CPI 同比高于阈值",
        "groups": [("核心CPI",), ("核心 CPI",), ("core CPI",), ("core inflation",)],
        "numeric": True,
    },
    "CN_GDP_BELOW": {
        "label": "中国 GDP 增速低于阈值",
        "groups": [("GDP",), ("经济增速",), ("经济增长",)],
        "numeric": True,
    },
    "US_TARIFF_CN": {
        "label": "美国对中国加征关税",
        "groups": [("关税", "中国"), ("tariff", "China")],
    },
    "TW_STRAIT_TENSION": {
        "label": "台海紧张升级",
        "groups": [("台海",), ("台湾海峡",), ("Taiwan Strait",)],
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


def _hit_group(text, groups):
    t = (text or "").lower()
    for group in groups:
        if all(_kw_in(t, kw) for kw in group):
            return group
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
        text = "%s %s" % (title, it.get("summary") or "")
        # 语气判定只看标题：摘要里常有「分析师预期…」这类背景句，会把真事件判掉。
        if not is_assertion(title):
            continue
        g = _hit_group(text, ev["groups"])
        if not g:
            continue
        if ev.get("numeric") and threshold is not None:
            nums = _numbers(text)
            if not any(n >= threshold for n in nums):
                continue
        hits.append(it)
        group = group or g
    return hits, group


def resolve(spec, items, due_grace=DEFAULT_GRACE, today=None):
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
    hits, group = match(items, p["key"], p["threshold"])
    if not hits:
        # 窗口内没有命中：过了宽限期就判「未发生」。注意数值阈值不成立也走这里，
        # 因为 match() 已把「有事件但数字没到阈值」过滤掉了——那是明确的否定证据。
        if today is not None and (today - due).days > due_grace:
            return {"status": "resolved", "occurred": False, "evidence": None,
                    "reason": "窗口内无匹配条目（含阈值不成立）"}
        return None
    auth = [h for h in hits if is_authoritative(h.get("link"))]
    if not auth:
        return {"status": "unresolvable", "occurred": None,
                "evidence": (hits[0].get("title") or "")[:160],
                "reason": "有匹配但来源不权威（%d 条）" % len(hits)}
    top = auth[0]
    return {"status": "resolved", "occurred": True,
            "evidence": (top.get("title") or "")[:160],
            "reason": "命中关键词组 %s，来源 %s" % ("/".join(group or ()), _host(top.get("link")))}


def window_items(store_mod, due, lookback=DEFAULT_LOOKBACK, grace=DEFAULT_GRACE):
    """取 [due-lookback, due+grace] 的条目。

    用 store.between() 而不是 window()：后者只能从「今天」往回数，一旦事件窗口
    已经过去（结算延迟、补跑）就永远查不到条目，事件会被误判为「未发生」。
    """
    from datetime import date, timedelta
    d0 = date.fromisoformat(str(due)[:10])
    lo = (d0 - timedelta(days=lookback)).isoformat()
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
    lo_o = d0.toordinal() - lookback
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
