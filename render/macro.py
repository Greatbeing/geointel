"""render.macro -- 10+3 宏观研究板块：机构材料筛选、区域信号、周报/季报面板、图证。

OUT/SITE 与 _figure_library 钩子在调用时经 common.pkg() 读取 render 包属性，
测试 monkeypatch render.OUT / render._figure_library 仍然生效。
"""
import html
import json
import math
import os
import re
from datetime import date, datetime, timezone

import log
import score
from md import md2html
from site_paths import href
from site_shell import page

from .common import (
    _fmt_brier, _source_count, _source_name, _strip_publisher, load_json, pkg, write,
)


# ---- 10+3 宏观研究板块 ----
# 10+3 = 东盟十国 + 中国、日本、韩国（13 个成员）；中国香港作为单列经济体一并研究。
# 口径说明：AMRO 与东盟秘书处的会议文件、报告、讲话，是 10+3 宏观叙事的一手材料；
# 区域内的增长、物价、利率、外部账户变化是另一端。板块把两端放在一页上，再接上
# 自己已经写下的判断——读机构材料的人容易脱离当地事实，读新闻的人容易脱离框架。
INSTITUTION_CATEGORIES = ("amro", "asean3")
# 东盟秘书处一天十几条礼节性新闻（会见、访问、视频大赛），不是宏观研究材料。
# 只收命中研究/数据词的条目；AMRO 的产出本身是研究品，不过滤。
INSTITUTION_TERMS = (
    "report", "outlook", "survey", "assessment", "bulletin", "review",
    "study", "paper", "analysis", "statistics", "index", "data",
    "inflation", "growth", "gdp", "fiscal", "monetary", "budget", "debt",
    "economy", "economic", "financial", "trade", "investment", "forecast",
    "projection", "annual", "quarterly", "consultation", "connectivity",
)
# Google News 会返回空标题或页面标题（"Reserves Template - data.bnm.gov.my"）。
JUNK_TERMS = ("template", " - data.", "cookie", "subscribe", "newsletter",
              "privacy policy", "terms of use", "home -", "- data", "data - ",
              "index of", "site map", "404",
              # 网站栏目/索引页被 Google News 当成文章抓回：标题是页面名，不是新闻。
              # 每条都带固定短语或分隔符，尽量不误伤正常标题里的单词。
              "property details",   # 房产站栏目页，无新闻内容
              "annual report - ",   # 年报下载/索引页（"Annual Report - <机构>"）
              "quarterly - ",       # 季报索引页
              " - department of",   # 政府部门站内页（"... - Department of Statistics"）
              # 注意：monetary policy committee 的利率决定是正当政策新闻，不能当垃圾词。
              # 礼节性外事报道：命中宏观词纯属巧合（如代表团里有 Growth Lab）
              "received a delegation", "welcomed a delegation", "courtesy call",
              "courtesy visit", "paid a visit", "meets with", "meeting with",
              "award ceremony", "opening ceremony", "annual dinner")
# 国别官方源（央行 / 统计局 / 财政部）用 region 存国家代码，分组不靠标题里的国名，
# 否则「Bank of Thailand」这类标题会把条目落到 other。
COUNTRY_CODES = {
    "id": "Indonesia", "th": "Thailand", "my": "Malaysia", "sg": "Singapore",
    "ph": "Philippines", "vn": "Vietnam", "bn": "Brunei", "kh": "Cambodia",
    "la": "Laos", "mm": "Myanmar", "cn": "China", "hk": "Hong Kong",
    "jp": "Japan", "kr": "Korea",
}
COUNTRY_NAMES_ZH = {
    "bn": "文莱", "kh": "柬埔寨", "id": "印度尼西亚", "la": "老挝",
    "my": "马来西亚", "mm": "缅甸", "ph": "菲律宾", "sg": "新加坡",
    "th": "泰国", "vn": "越南", "cn": "中国内地", "hk": "中国香港",
    "jp": "日本", "kr": "韩国",
}
REGION_GROUP_TO_CODE = {
    "indonesia": "id", "thailand": "th", "malaysia": "my", "singapore": "sg",
    "philippines": "ph", "vietnam": "vn", "viet nam": "vn", "brunei": "bn",
    "cambodia": "kh", "laos": "la", "lao pdr": "la", "myanmar": "mm",
    "china": "cn", "mainland china": "cn", "china mainland": "cn",
    "hong kong": "hk", "hong kong sar": "hk", "hong kong, china": "hk",
    "hong kong sar, china": "hk", "japan": "jp", "korea": "kr",
}
# 区域信号只从财政/宏观/国际金融类信源里取，聚合类世界新闻不进板块。
AMRO_REGIONAL_CATEGORIES = ("official", "finance", "ifi", "macro_policy",
                             "policy", "trade")

# 区域侧：10+3（东盟十国 + 中国、日本、韩国）成员与区域机制，另含中国香港单列经济体。
REGION_TERMS = (
    "asean", "asean+3", "asean3", "cmim", "chiang mai", "aftn",
    "indonesia", "vietnam", "viet nam", "thailand", "philippines",
    "malaysia", "singapore", "cambodia", "laos", "lao pdr",
    "myanmar", "brunei", "hong kong sar, china", "hong kong, china",
    "hong kong", "hong kong sar", "japan", "korea", "mainland china", "china",
)
# 宏观侧：成员国名单独出现不足以说明是宏观新闻（体育、社会新闻也会出现），
# 必须再命中一个宏观变量词才进板块。变量覆盖增长、物价、货币、外部账户、劳动力。
# 宏观变量词分两档：核心词单独成立；弱词只对官方源（央行/统计局/财政部）成立。
# 不分档的话，「税收养了煤老板的私人飞机」这种报道靠一个 tax 就进板块了。
CORE_MACRO_TERMS = (
    "fiscal", "budget", "debt", "deficit", "spending", "subsidy",
    "growth", "gdp", "output", "recession", "stimulus", "productivity",
    "inflation", "cpi", "ppi", "deflation", "prices",
    "monetary", "interest rate", "policy rate", "central bank", "rate cut",
    "rate hike", "liquidity", "credit", "loan", "lending", "financing",
    "bond", "yield", "rating", "spread",
    "currency", "exchange rate", "capital flow", "reserves", "current account",
    "export", "import", "unemployment", "labour", "wage", "consumption",
    "retail sales", "industrial production", "manufacturing", "pmi",
)
WEAK_MACRO_TERMS = (
    "tax", "trade", "tariff", "surplus", "investment", "infrastructure",
    "housing", "property", "index", "indicator", "statistics", "outlook",
    "forecast", "estimates", "survey", "quarterly", "annual report",
    "fiscal year", "data",
)
# 判断侧：问题用中文写，所以匹配中文主题词，而不是成员国名。
DECISION_TERMS = (
    "东盟", "asean", "amro", "cmim", "财政", "主权", "债务", "外债",
    "汇率", "利率", "世界银行", "亚行", "亚投行", "国际金融组织", "多边开发银行",
)


# ---- G3：区域透镜配置驱动 ----
# 10+3 板块口径以 lenses/asean3.json 为准；文件缺失或损坏时退回上面的内置值，不让页面挂掉。
LENS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lenses")


def load_lens(lens_id):
    path = os.path.join(LENS_DIR, f"{lens_id}.json")
    try:
        with open(path, encoding="utf-8") as f:
            consts = json.load(f).get("constants") or {}
    except (OSError, ValueError):
        return {}
    return {k: (tuple(v) if isinstance(v, list) else v) for k, v in consts.items()}


ASEAN3_LENS = load_lens("asean3")
for _k, _v in ASEAN3_LENS.items():
    if _k in globals():
        globals()[_k] = _v


def _hit(text, terms):
    """词项命中：ASCII 词要求词边界（同 watch.hit），CJK 词仍用子串。

    裸子串会把 "BIS" 命中到 "Guinea-Bissau"、"data" 命中到 "database"；
    英文词尾允许可选复数 s（export control → export controls）。
    """
    t = (text or "").lower()
    for w in terms:
        wl = w.lower()
        if not wl:
            continue
        if all(ord(c) < 128 for c in wl):
            tail = r"s?" if not wl.endswith("s") else ""
            if re.search(r"(?<![a-z0-9])" + re.escape(wl) + tail + r"(?![a-z0-9])", t):
                return True
        elif wl in t:
            return True
    return False


def _region_group(it):
    """条目归属哪个经济体。国别官方源直接读 region 代码，其余按标题文本匹配。"""
    code = it.get("region") if isinstance(it, dict) else None
    if code in COUNTRY_CODES:
        return code
    blob = (it.get("title") or "") + " " + (it.get("summary") or "")
    t = blob.lower()
    for w in REGION_TERMS:
        if w in t:
            return w
    return "other"


def _country_code_for_item(it):
    """Map a selected signal to the 10+3 members plus separately listed Hong Kong economy."""
    group = _region_group(it)
    return group if group in COUNTRY_NAMES_ZH else REGION_GROUP_TO_CODE.get(group, "")


def _diversify(rows, per_group=2):
    """按成员轮转取数：单一经济体的新闻再多也只占 per_group 条。

    不这么做，中国/日本的宏观新闻会把区域一节刷满，板块标题里的
    「10+3」就名不副实了。
    """
    buckets, order = {}, []
    for it in rows:
        g = _region_group(it)
        if g not in buckets:
            buckets[g], _ = [], order.append(g)
        if len(buckets[g]) < per_group:
            buckets[g].append(it)
    out = []
    while any(buckets[g] for g in order):
        for g in order:
            if buckets[g]:
                out.append(buckets[g].pop(0))
    return out


def _acceptable(it):
    """标题质量门槛：空标题、纯机构名、模板页、订阅页不进板块。"""
    title = (it.get("title") or "").strip()
    if len(title) < 15 or title[0] in "-–—":
        return False
    low = title.lower()
    return not any(w in low for w in JUNK_TERMS)


try:
    from taxonomy import GLOBAL_ONLY_SOURCES as _GLOBAL_ONLY
except Exception:  # noqa: BLE001
    _GLOBAL_ONLY = frozenset()


def amro_material(items, decisions, published_limit=12, regional_limit=26,
                  decision_limit=8):
    """从条目与决策里挑出板块的三组材料。纯函数，便于单测。"""
    amro_items, asean_items, regional = [], [], []
    country_coverage = {code: {"count": 0, "latest": ""} for code in COUNTRY_NAMES_ZH}
    for it in items:
        if not _acceptable(it):
            continue
        if it.get("source") in _GLOBAL_ONLY:
            continue  # 全球主干信源不进 10+3 板块
        # 匹配用去掉出版方的标题：Google News 标题尾部的社名常含宏观词
        # （"Monetary Authority of Singapore"），会制造假命中；展示仍用原标题。
        blob = _strip_publisher(it.get("title") or "") + " " + (it.get("summary") or "")
        cat = it.get("category")
        if cat == "amro":
            amro_items.append(it)
        elif cat == "asean3":
            if _hit(blob, INSTITUTION_TERMS):
                asean_items.append(it)
        else:
            official = it.get("region") in COUNTRY_CODES
            in_region = official or _hit(blob, REGION_TERMS)
            # 官方源的摘要常是机构模板话术（含 monetary/statistics 等词），
            # 只看去掉出版方后缀的标题；非官方新闻仍用标题+摘要，保住召回率。
            macro_blob = _strip_publisher(it.get("title") or "") if official else blob
            macro = _hit(macro_blob, CORE_MACRO_TERMS) or (
                official and _hit(macro_blob, WEAK_MACRO_TERMS))
            if in_region and macro:
                regional.append(it)
                code = _country_code_for_item(it)
                if code:
                    country_coverage[code]["count"] += 1
                    published = it.get("published") or ""
                    if published > country_coverage[code]["latest"]:
                        country_coverage[code]["latest"] = published
    key = lambda i: i.get("published") or ""
    amro_items.sort(key=key, reverse=True)
    asean_items.sort(key=key, reverse=True)
    # AMRO 是研究机构，排前面；秘书处研究类条目补位，不让礼节新闻占满一屏。
    published = amro_items + asean_items
    # 先按日期排，保证轮转时每个经济体拿到的是最新两条。
    regional.sort(key=key, reverse=True)
    related = [d for d in decisions if _hit(d.get("question") or "", DECISION_TERMS)]
    regional = _diversify(regional, per_group=2)
    # 轮转决定「收哪些」（覆盖各经济体），日期决定「怎么读」：
    # 最终列表再按日期倒序，避免渲染后日期在 10-28 与 12-09 之间来回跳。
    regional.sort(key=key, reverse=True)
    shown = {
        "published": published[:published_limit],
        "regional": regional[:regional_limit],
        "decisions": related[:decision_limit],
    }
    # 计数用「本节实际列出多少条」，与括号里的数字对得上；材料池大小不上面。
    shown["counts"] = (len(shown["published"]), len(shown["regional"]),
                       len(shown["decisions"]))
    # 口径句里的上限直接用参数，不再手写第二份数字（手写数曾和实物对不上）。
    shown["published_limit"] = published_limit
    shown["regional_limit"] = regional_limit
    shown["decision_limit"] = decision_limit
    shown["country_coverage"] = country_coverage
    return shown


def _load_items(days=45, limit=1500):
    """读板块材料：机构分类直查 + 财政/宏观类信源的时间窗。

    不能只取全站最近 N 条：聚合源一天几百条，会把窗口挤满，AMRO 这类
    低频但重要的源就被截断在外（实测 38 条里只剩 6 条）。
    """
    try:
        import store
        if not os.path.exists(store.DB):
            return []
        inst = []
        for cat in INSTITUTION_CATEGORIES:
            inst.extend(store.by_category(cat, limit=120, days=120))
        return inst + store.window(days=days, limit=limit,
                                   categories=AMRO_REGIONAL_CATEGORIES)
    except Exception:
        return []


def _is_english(text):
    letters = [c for c in (text or "") if c.isalpha()]
    if not letters:
        return False
    return sum(1 for c in letters if c.isascii()) / len(letters) > 0.9


def _item_rows(rows, tr=None):
    """板块条目行。tr: {原题: 中文译文}（translate.py 的缓存映射）。

    有译文时显示中文、原题放进链接 title 属性（悬停可核对，翻译不吞原文）；
    没有译文（LLM 不可用或新标题未翻）保持英文原题，绝不断站。
    """
    tr = tr or {}
    out = []
    for it in rows:
        day = (it.get("published") or "")[:10]
        title = it.get("title") or ""
        zh = tr.get(title) or ""
        show = zh or title
        lang = ' lang="en"' if (_is_english(title) and not zh) else ""
        hover = (' title="%s"' % html.escape(title)) if zh else ""
        out.append(
            '<li><div class="when">%s</div><div><p class="what"%s>'
            '<a href="%s"%s>%s</a></p><p class="note"%s>%s</p></div></li>'
            % (html.escape(day or "—"), lang, html.escape(it.get("link") or "#"),
               hover, html.escape(show), lang,
               html.escape(_source_name(it.get("source")))))
    return "".join(out) or "<li>暂无</li>"


def _decision_rows(entries):
    out = []
    for e in entries:
        bits = []
        if e.get("conf"):
            bits.append("置信度 %s" % html.escape(e["conf"]))
        if e.get("score") is not None:
            bits.append("结构分 %s/100" % e["score"])
        if (e.get("extra") or {}).get("review_date"):
            bits.append("复盘 %s" % e["extra"]["review_date"])
        out.append(
            '<li><div class="when">%s</div><div><p class="what">'
            '<a href="%s">%s</a></p><p class="note">%s</p></div></li>'
            % (html.escape(e.get("day") or "—"), e["url"],
               html.escape(e.get("question") or ""), " · ".join(bits) or "—"))
    return "".join(out) or "<li>暂无</li>"


def _prob_bars(scenarios, tr=None):
    """情景概率分布条：纯 HTML/CSS，不引入 JS。"""
    out = []
    for sc in scenarios or []:
        name = str(sc.get("name") or "—")
        name = (tr or {}).get(name) or name
        prob = sc.get("prob")
        try:
            w = max(0, min(100, int(round(float(prob)))))
            shown = "%g" % float(prob)
        except (TypeError, ValueError):
            w, shown = 0, "—"
        out.append(
            '<div class="sc-row"><span class="sc-n">%s</span>'
            '<span class="sc-bar"><i style="width:%d%%"></i></span>'
            '<span class="sc-p">%s%%</span></div>'
            % (html.escape(name), w, html.escape(shown)))
    return "".join(out) or '<p class="note">未记录情景。</p>'


def _macro_judgement_cards(entries, active, tr=None):
    """在役宏观判断：每题一张卡，主情景 + 概率分布 + 复盘日。"""
    cards = []
    for e in entries:
        name = (e.get("name") or "").strip()
        slug = name.split("-", 3)[-1] if name else ""
        if active is not None and slug not in active:
            continue
        extra = e.get("extra") or {}
        scen = extra.get("scenarios") or []
        top = max(scen, key=lambda s: s.get("prob") or 0) if scen else None
        bits = []
        if e.get("day"):
            bits.append(html.escape(e["day"]))
        if e.get("conf"):
            bits.append("置信度 %s" % html.escape(e["conf"]))
        if extra.get("review_date"):
            bits.append("复盘 %s" % html.escape(str(extra["review_date"])))
        lead_name = (tr or {}).get(top.get("name")) or top.get("name") if top else None
        lead = ("主情景：%s %s%%" % (lead_name, top.get("prob"))) if top else "主情景：待记录"
        cards.append(
            '<article class="judge-card"><h3><a href="%s">%s</a></h3>'
            '<p class="when">%s</p>%s'
            '<p class="card-lead">%s</p></article>'
            % (e.get("url") or "#", html.escape(e.get("question") or name),
               " · ".join(bits), _prob_bars(scen, tr), html.escape(lead)))
    if not cards:
        return '<p class="note">当前没有在役的宏观判断。</p>'
    return '<div class="judge-grid">%s</div>' % "".join(cards)


def _macro_settlement(score_rows, question_map, tr=None, active=None):
    """决策结局：只统计在役题的最新版本，与「当前判断」口径一致。

    每道在役题可能有若干历史版本；结局只认最新版（若最新版已复盘），
    否则显示待对账。退役题的旧结局留在台账页，不混进研究台。
    提前登记（early）的演练结果不计入已对账/Brier，保留列出并标「演练」。
    """
    latest = {}
    for r in score_rows:
        q = r.get("question") or ""
        if not _hit(q, DECISION_TERMS):
            continue
        slug = r.get("slug") or re.sub(r"^\d{4}-\d\d-\d\d-", "", str(r.get("memo") or ""))
        if active is not None and slug not in active:
            continue
        # memo 名含日期，字典序大的就是最新版
        if slug not in latest or (r.get("memo") or "") > (latest[slug].get("memo") or ""):
            latest[slug] = r
    reviewed, pending, early = [], [], []
    for r in latest.values():
        if r.get("outcome"):
            if score.is_early_outcome(r["outcome"]):
                early.append(r)
            else:
                reviewed.append(r)
        else:
            pending.append(r)
    briers = [r["outcome"]["brier"] for r in reviewed
              if isinstance(r["outcome"].get("brier"), (int, float))]
    stats = ["已对账 <strong>%d</strong> 份" % len(reviewed),
             "待对账 <strong>%d</strong> 份" % len(pending)]
    if early:
        stats.append("演练 <strong>%d</strong> 份（未到复核日提前登记，不计入）" % len(early))
    stats.append("累计 Brier <strong>%s</strong>" % (
        _fmt_brier(sum(briers) / len(briers)) if briers else "—"))
    parts = ['<p class="note">%s。结局由人在复核日登记，系统不猜「发生了什么」；'
             '未到期的先欠着。</p>' % " · ".join(stats)]
    shown = reviewed + early
    if shown:
        items = []
        for r in shown:
            o = r["outcome"]
            is_early = score.is_early_outcome(o)
            scen = r.get("scenarios") or []
            top = max(scen, key=lambda s: s.get("prob") or 0) if scen else None
            verdict = "命中" if o.get("top_hit") else "未命中"
            if is_early:
                verdict += "（演练）"
            items.append(
                '<li><div class="when">%s</div><div><p class="what">'
                '<a href="%s">%s</a></p><p class="note">预测 %s · 实际 %s · Brier %s · %s</p>'
                '</div></li>'
                % (html.escape(r.get("memo_date") or ""),
                   href("/decisions/%s.html" % (r.get("memo") or "")),
                   html.escape(question_map.get(r.get("memo")) or q or r.get("memo") or ""),
                   html.escape(str((tr or {}).get(top.get("name")) or top.get("name")) if top else "—"),
                   html.escape(str(o.get("occurred") or "—")),
                   _fmt_brier(o.get("brier")), verdict))
        parts.append('<ul class="index-list">%s</ul>' % "".join(items))
    elif pending:
        due = sorted(r.get("review_date") or "" for r in pending if r.get("review_date"))
        soon = due[0] if due else "—"
        parts.append(
            '<p class="lede">首批宏观判断尚未到期。最近复核日 <strong>%s</strong>，'
            '届时逐条登记实际走向并计算 Brier；在此之前不写「预测准不准」。</p>' % html.escape(soon))
    return "".join(parts)


SCOPE_ZH_CANON = "10+3：东盟十国加中国、日本、韩国（13 个成员），另单列中国香港经济体"
_SCOPE_OLD_RE = re.compile(r"ASEAN\+3[：:][^·\n]*?14 个经济体[^·\n]*")


def _normalize_scope(text):
    """旧周报里写死的范围口径（ASEAN+3…14 个经济体）统一为 10+3 口径。

    历史报告正文保留原样，只把「范围」这一行归一，避免同站点两套说法。
    """
    return _SCOPE_OLD_RE.sub(SCOPE_ZH_CANON, text or "")


# 汇率信号阈值（确定性、公开，页面脚注与这里同源）：
#   1 个月 |Δ|≥2% → 波动；3 个月对美元贬值 ≥4% → 本币压力；≥6% → 贬值压力。
FX_ABS_1M = 2.0
FX_DEP_3M = 4.0
FX_DEP_3M_HIGH = 6.0


def _fx_signals(chg):
    """把一条汇率变动翻成信号，返回 (labels, meanings)。

    chg 来自 market_collect.fx_changes：正 = 美元升值 = 本币贬值（对本国是压力）。
    先判 ≥6% 再判 ≥4%——原实现把 ≥4% 写在前面，让「贬值压力」永远不可达。
    """
    labels, meanings = [], []
    m1 = (chg or {}).get("30d")
    m3 = (chg or {}).get("90d")
    if m1 is not None and abs(m1) >= FX_ABS_1M:
        labels.append("波动")
        meanings.append("1 个月变动 ≥2%")
    if m3 is not None and m3 >= FX_DEP_3M_HIGH:
        labels.append("贬值压力")
        meanings.append("3 个月对美元贬值 ≥6%")
    elif m3 is not None and m3 >= FX_DEP_3M:
        labels.append("本币压力")
        meanings.append("3 个月对美元贬值 ≥4%")
    return labels, meanings


def _pct_text(x):
    return "—" if x is None else "%+.2f%%" % x


def _macro_fx_panel():
    """10+3 区域汇率 + 风险信号：**一张表**。

    原来这里是两张表（「区域汇率」与「宏观风险信号」），列的是同样的六个数字；
    信号表还把 1周/1月/3月 重列一遍，无触发时六行全是「—」。现在信号并成
    最后一列，无触发显示「—」，下面一行写明本期触发数。
    无数据时返回空串（调用方整节隐藏，不留空标题）。
    """
    try:
        import market_collect
        rows = market_collect.regional_rows()
    except Exception:  # noqa: BLE001 — 数据缺失不阻断页面
        return ""
    if not rows:
        return ""
    out = ['<div class="macro-table-wrap" role="region" '
           'aria-label="10+3 区域汇率与风险信号" tabindex="0">',
           '<table class="mh-fx"><thead><tr>'
           '<th scope="col">货币</th><th scope="col">最新</th><th scope="col">日期</th>'
           '<th scope="col">1周</th><th scope="col">1月</th><th scope="col">3月</th>'
           '<th scope="col">信号</th></tr></thead><tbody>']
    fired = []
    for r in rows:
        ch = r.get("chg") or {}
        labels, _meanings = _fx_signals(ch)
        if labels:
            fired.append((r.get("label") or "", " ".join(labels)))
        cls = ' class="risk-high"' if labels else ""
        out.append(
            '<tr%s><th scope="row">%s%s</th><td>%s</td><td>%s</td>'
            '<td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>'
            % (cls, html.escape(r.get("label") or ""),
               "（旧）" if r.get("stale") else "",
               html.escape(str(r.get("value_text") or r.get("value") or "")),
               html.escape(str(r.get("date") or "")),
               _pct_text(ch.get("7d")), _pct_text(ch.get("30d")), _pct_text(ch.get("90d")),
               html.escape(" ".join(labels) if labels else "—")))
    out.append("</tbody></table></div>")
    if fired:
        out.append('<p class="mh-fx-sum">本期 <strong>%d</strong> / %d 个货币触发阈值信号：%s。</p>'
                   % (len(fired), len(rows),
                      "、".join("%s（%s）" % (html.escape(n), html.escape(t))
                                for n, t in fired)))
    else:
        out.append('<p class="mh-fx-sum">本期 %d 个货币均未触发阈值信号。</p>' % len(rows))
    out.append(
        '<p class="note">信号由确定性阈值判定：1 个月 |Δ|≥2%% 记「波动」，'
        '3 个月对美元贬值 ≥4%% 记「本币压力」、≥6%% 记「贬值压力」；— 表示在阈值内。'
        '变动为正 = 美元升值、本币贬值。数据截至各序列最新观测日。'
        '全球利率与美元指数见 <a href="%s">每日简报「核心利率 / 汇率」</a>。</p>'
        % href("/index.html"))
    return "".join(out)


def _macro_fx_pointer():
    """首页指向宏观页的汇率栏目（首页不再重复那张 10+3 区域汇率表）。"""
    return ('<p class="note mh-fx-pointer">10+3 区域汇率与风险信号 → '
            '<a href="%s#fx">区域宏观研究</a></p>' % href("/macro.html"))


def _macro_kpi_strip():
    """宏观页「关键读数」：三块一眼能看的数。

    - 3 个月最大变动（哪个货币、多少）
    - 触发阈值信号的货币数
    - 有实际 GDP 增速的经济体数
    """
    try:
        import market_collect
        rows = market_collect.regional_rows()
    except Exception:  # noqa: BLE001 — 缺数据就不出这一条
        rows = []
    tiles = []
    best = None
    for r in rows:
        v = (r.get("chg") or {}).get("90d")
        if v is None:
            continue
        if best is None or abs(v) > abs(best[0]):
            best = (v, r.get("label") or "")
    if best:
        tiles.append('<div class="mh-kpi"><b>%+.2f%%</b>'
                     '<span>3 个月最大变动 · %s</span></div>'
                     % (best[0], html.escape(best[1])))
    if rows:
        n_fired = sum(1 for r in rows if _fx_signals(r.get("chg"))[0])
        tiles.append('<div class="mh-kpi"><b>%d<small> / %d</small></b>'
                     '<span>货币触发风险信号</span></div>' % (n_fired, len(rows)))
    snapshot = load_json(os.path.join(pkg().OUT, "macro", "indicators.json")) or {}
    countries = snapshot.get("countries") or {}
    have_gdp = sum(1 for c in countries.values()
                   if ((c.get("indicators") or {}).get("gdp_growth") or {}).get("observations"))
    if countries:
        tiles.append('<div class="mh-kpi"><b>%d<small> / %d</small></b>'
                     '<span>经济体有实际 GDP 增速</span></div>'
                     % (have_gdp, len(countries)))
    if not tiles:
        return ""
    return '<div class="mh-kpis">%s</div>' % "".join(tiles)


def _macro_indicator_panel(path=None):
    """10+3 年度指标：紧凑口径表 + 数据表（不再逐指标铺卡片）。"""
    path = path or os.path.join(pkg().OUT, "macro", "indicators.json")
    snapshot = load_json(path) or {}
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


def _md_ol_items(block):
    """把 markdown 有序列表拆成条目文本（支持跨行；空行止）。"""
    items, cur = [], None
    for line in (block or "").splitlines():
        m = re.match(r"^\s*\d+\.\s+(.*)$", line)
        if m:
            if cur is not None:
                items.append(cur.strip())
            cur = m.group(1)
        elif cur is not None:
            if not line.strip():
                items.append(cur.strip())
                cur = None
            else:
                cur += " " + line.strip()
    if cur is not None:
        items.append(cur.strip())
    return items


def _cite_html(text):
    """转义 + 把 [E4] / [D21] 这类证据编号做成弱化样式。"""
    return re.sub(r"\[([EDM]\d+)\]", r'<span class="mh-cite">[\1]</span>',
                  html.escape(text or ""))


def _split_chain(text):
    """拆周报的传导机制条目。

    原文形如：
      **冲击：… → 变量：… → 经济体/区域影响：… → 可观察后果：…**。理论框架：…；关键假设：…
    返回 (steps, tail) 或 None；steps = [(label, text), ...]。
    """
    m = re.match(r"^\*\*(.+?)\*\*\s*[。.]?\s*(.*)$", text or "", re.S)
    if not m:
        return None
    steps = []
    for seg in m.group(1).split("→"):
        seg = seg.strip()
        if not seg:
            continue
        mm = re.match(r"^([^：:]{1,24})[：:]\s*(.+)$", seg, re.S)
        steps.append((mm.group(1).strip(), mm.group(2).strip()) if mm else ("", seg))
    if len(steps) < 2:
        return None
    return steps, m.group(2).strip()



def _md_list_items(block):
    """markdown 列表条目（有序 `1. ` 与无序 `- ` 都认；支持跨行；空行止）。"""
    items, cur = [], None
    for line in (block or "").splitlines():
        m = re.match(r"^\s*(?:\d+[.)]|[-*+])\s+(.*)$", line)
        if m:
            if cur is not None:
                items.append(cur.strip())
            cur = m.group(1)
        elif cur is not None:
            if not line.strip():
                items.append(cur.strip())
                cur = None
            else:
                cur += " " + line.strip()
    if cur is not None:
        items.append(cur.strip())
    return items


def _judge_parts(item):
    """一条判断 → [(label, text), ...]。支持一条里同时含「事实」+「推断」两段。"""
    m = re.match(r"^\*\*(.{1,10}?)\*\*\s*[:：]\s*(.+)$", item or "", re.S)
    if not m:
        return [("", item or "")]
    label, rest = m.group(1).strip(), m.group(2).strip()
    if label != "推断":
        mm = re.search(r"\*\*(推断|分析推断)\*\*\s*[:：]\s*", rest)
        if mm:
            return [(label, rest[:mm.start()].strip()), ("推断", rest[mm.end():].strip())]
    return [(label, rest)]


def _thesis_parts(block):
    """「本期论点」块 → (总纲文本, 记分卡 HTML)。缺块返回 ("", "")。"""
    if not (block or "").strip():
        return "", ""
    lines = block.splitlines()[1:]  # 去掉标题行
    para, tbl = [], []
    for ln in lines:
        t = ln.strip()
        if t.startswith("|"):
            tbl.append(t)
        elif t and not tbl and not t.startswith("#"):
            para.append(t)
    thesis = " ".join(para)
    score_html = ""
    if len(tbl) >= 2:
        score_html = '<div class="mh-score-wrap">%s</div>' % md2html("\n".join(tbl))
    return thesis, score_html


def _scenario_table(block):
    """「风险情景与证伪条件」块里的第一张表 → HTML（含概率条）。没有返回 ""。"""
    tbl = [ln.strip() for ln in (block or "").splitlines() if ln.strip().startswith("|")]
    if len(tbl) < 3:
        return ""
    return '<div class="mh-scenario-wrap">%s</div>' % md2html("\n".join(tbl))

def _mj_fmt(series, value):
    """按市场序列的 fmt 格式化读数（SERIES 与 REGIONAL_FX 都认）。"""
    try:
        import market_collect
        info = (market_collect.SERIES.get(series)
                or market_collect.REGIONAL_FX.get(series) or {})
        if info.get("fmt"):
            return info["fmt"].format(value)
    except Exception as exc:  # noqa: BLE001
        log.debug("render.mj_fmt_failed", series=series, error=str(exc)[:120])
    return ("%g" % value) if isinstance(value, (int, float)) else "—"


def _mj_cond_text(e):
    """结算命题的口语化：`USDJPY ≤ 158`、`USDCNY 6.60–6.80` 或事件名。"""
    if e.get("op") == "event":
        label = e.get("event") or ""
        try:
            import macro_events
            label = (macro_events.EVENTS.get(label) or {}).get("label") or label
        except Exception as exc:  # noqa: BLE001
            log.debug("render.mj_event_label_failed", error=str(exc)[:120])
        if isinstance(e.get("lo"), (int, float)):
            return "事件 · %s（≥ %g）" % (label, e["lo"])
        return "事件 · %s" % label
    sym = {">=": "≥", "<=": "≤", ">": ">", "<": "<"}.get(e.get("op") or "", e.get("op") or "")
    s = e.get("series") or ""
    if e.get("op") == "range":
        return "%s %s–%s" % (s, _mj_fmt(s, e.get("lo")), _mj_fmt(s, e.get("hi")))
    return "%s %s %s" % (s, sym, _mj_fmt(s, e.get("lo")))


def _quarterly_files():
    """out/quarterly/*.md 按日期倒序 → [(day, path)]。"""
    d = os.path.join(pkg().OUT, "quarterly")
    try:
        names = [n for n in os.listdir(d) if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.md", n)]
    except OSError as exc:
        log.debug("render.quarterly_dir_missing", error=str(exc)[:120])
        return []
    names.sort(reverse=True)
    return [(n[:-3], os.path.join(d, n)) for n in names]


def _quarter_label(day):
    """2026-12-31 → 2026Q4。"""
    try:
        d = date.fromisoformat(day)
    except ValueError:
        log.debug("render.quarter_label_bad_date", day=str(day)[:20])
        return day
    return "%dQ%d" % (d.year, (d.month - 1) // 3 + 1)


def _strip_report_head(text):
    """去掉报告正文的 H1 与头部引用块：独立页已由 page() 渲染标题与 kicker，
    不剥掉会重复出现一次「10+3 区域季度研究报告」和两行元信息。"""
    lines = (text or "").splitlines()
    i = 0
    # 跳过 H1
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines) and lines[i].startswith("# "):
        i += 1
    # 跳过紧跟的引用块（元信息）
    while i < len(lines) and (not lines[i].strip() or lines[i].lstrip().startswith(">")):
        i += 1
    rest = "\n".join(lines[i:])
    # 没有可剥的头部时原样返回（含尾部换行），避免调用方比较时出现无意义差异
    return rest if i else (text or "")


def _quarter_toc(text):
    """从报告正文抽二级/三级标题 → 目录条目 [(level, title, anchor)]。"""
    out = []
    for line in (text or "").splitlines():
        m = re.match(r"^(#{2,3})\s+(.*)$", line)
        if not m:
            continue
        title = re.sub(r"\*\*|__|`", "", m.group(2)).strip()
        if not title or title == "证据索引":
            continue
        anchor = re.sub(r"[^\w\u4e00-\u9fff-]+", "-", title).strip("-")[:60].lower()
        out.append((len(m.group(1)), title, anchor))
    return out


def _quarter_meta(text):
    """从报告头部引用块抽「报告季度 / 生成时间」。"""
    meta = {}
    for line in (text or "").splitlines()[:12]:
        if not line.startswith(">"):
            continue
        for key in ("报告季度", "生成时间", "范围"):
            m = re.search(key + r"[：:]\s*([^·>]+)", line)
            if m:
                meta.setdefault(key, m.group(1).strip())
    return meta


_QUARTER_GENERIC = ("10+3 区域季度研究报告", "10+3 Regional Quarterly Report")


def _quarter_title(text):
    """文章标题（观点式、高度概括全文）：取正文 H1；H1 是通用名或缺失时返回空串。

    不再退到第一章标题——那是某一章的标题，不是全文标题。没有标题的旧报告用
    quarterly_report.py --title-only 补，或重新生成（提示词要求 TITLE 行）。
    """
    for line in (text or "").splitlines():
        m = re.match(r"^#\s+(.+)$", line)
        if m:
            h1 = re.sub(r"\*\*|__|`", "", m.group(1)).strip()
            if h1 and not any(h1.startswith(g) for g in _QUARTER_GENERIC):
                return h1
            return ""
    return ""


def _quarter_cover(day, label, meta, toc, n_src, title=None):
    """报告封面：刊头 + 文章标题 + 期次 + 元信息 + 目录。专业报告的第一页。"""
    heading = title or ""
    toc_html = "".join(
        '<li class="ql-toc-l%d"><a href="#%s">%s</a></li>'
        % (min(lv, 3), html.escape(anchor, quote=True), html.escape(title))
        for lv, title, anchor in toc)
    meta_rows = "".join(
        '<div class="ql-meta-row"><dt>%s</dt><dd>%s</dd></div>'
        % (html.escape(k), html.escape(v))
        for k, v in (("报告季度", meta.get("报告季度") or label),
                     ("发布", day),
                     ("范围", meta.get("范围") or "10+3 十三个成员 · 中国香港单列"),
                     ("证据条目", "%d 条（E# 情报 / D# 年度面板 / M# 市场定价）" % n_src)))
    return (
        '<section class="ql-cover">'
        '<p class="ql-kicker">10+3 REGIONAL QUARTERLY · 季度深度研究</p>'
        + (('<h2 class="ql-title">%s</h2>' % html.escape(heading)) if heading else "")
        + '<p class="ql-sub">%s · 10+3 区域宏观研究季报 · 周期定位、经济体分化、专题分析与季度判断</p>'
        '<dl class="ql-meta">%s</dl>'
        '<nav class="ql-toc"><p class="ql-toc-h">目录</p><ol>%s</ol></nav>'
        '</section>' % (html.escape(label), meta_rows, toc_html))


def _quarterly_panel():
    """季报：报告式封面 + 目录 + 正文，融入区域宏观研究页。"""
    files = _quarterly_files()
    if not files:
        return ""
    latest_day, latest_path = files[0]
    try:
        with open(latest_path, encoding="utf-8") as f:
            raw = f.read()
    except OSError as exc:
        log.warn("render.quarterly_unreadable", path=latest_path, error=str(exc)[:160])
        return ""
    label = _quarter_label(latest_day)
    meta = _quarter_meta(raw)
    toc = _quarter_toc(raw)
    n_src = len(re.findall(r"(?m)^- \[[EDM]\d+\]", raw))

    # 每期独立页（供打印/分享/归档），仍在 /quarterly/ 下，但导航不再单列
    rows = []
    for day, path in files:
        dlabel = _quarter_label(day)
        url = "/quarterly/%s.html" % day
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
        except OSError as exc:
            log.warn("render.quarterly_page_unreadable", path=path, error=str(exc)[:160])
            continue
        dtoc = _quarter_toc(text)
        dmeta = _quarter_meta(text)
        dsrc = len(re.findall(r"(?m)^- \[[EDM]\d+\]", text))
        dtitle = _quarter_title(text)
        body = ('<p class="note"><a href="%s#quarterly">返回区域宏观研究</a> · '
                '<a href="%s">往期季报</a></p>%s%s'
                % (href("/macro.html"), href("/quarterly/index.html"),
                   _quarter_cover(day, dlabel, dmeta, dtoc, dsrc, title=dtitle),
                   _md_with_figures(_strip_report_head(text))))
        doc_title = ("%s · 10+3 区域宏观研究季报 · geointel" % dtitle) if dtitle else None
        write("quarterly/%s.html" % day,
              page("10+3 区域宏观研究季报", "%s · 季度深度研究" % dlabel, body,
                   "macro", big=False, urlpath=url, doc_title=doc_title))
        row = ('<li><a href="%s">%s · %s</a> <span class="note">%s</span></li>'
               % (href(url), html.escape(dlabel), html.escape(dtitle), html.escape(day))
               if dtitle else
               '<li><a href="%s">%s</a> <span class="note">%s</span></li>'
               % (href(url), html.escape(dlabel), html.escape(day)))
        rows.append(row)
    write("quarterly/index.html",
          page("10+3 区域宏观研究季报 · 往期", "季报 · 报告索引",
               '<p class="lede">按季度归档的 10+3 区域深度研究：周期定位、逐经济体分化、'
               '专题分析、风险矩阵、季度判断与政策建议。每期判断带概率与可机读结算命题，'
               '到期由系统自动结算并计 Brier。</p><ul class="index-list">%s</ul>'
               % ("".join(rows) or "<li>暂无季报。</li>"),
               "macro", big=False, urlpath="/quarterly/index.html"))

    # 已废弃的独立入口页：季报并入宏观页后不再生成，但旧文件会留在 docs/ 里，
    # 带着过期导航，CI 的「导航只能有一种」门禁会因此失败。主动清掉。
    stale = os.path.join(pkg().SITE, "quarterly.html")
    if os.path.exists(stale):
        try:
            os.remove(stale)
            log.info("render.quarterly_entry_removed", path=stale)
        except OSError as exc:
            log.warn("render.quarterly_entry_remove_failed", error=str(exc)[:160])

    cover = _quarter_cover(latest_day, label, meta, toc, n_src, title=_quarter_title(raw))
    body_html = _md_with_figures(_strip_report_head(raw))
    more = ""
    if len(files) > 1:
        more = ('<p class="note">往期：%s · <a href="%s">全部季报</a></p>'
                % ("、".join('<a href="%s">%s</a>'
                             % (href("/quarterly/%s.html" % d),
                                html.escape(_quarter_label(d)))
                             for d, _p in files[1:5]),
                   href("/quarterly/index.html")))
    return (
        '<section class="ql-report" id="quarterly">'
        '<div class="ql-band"><span>季度深度研究</span>'
        '<span class="ql-band-r">%s</span></div>'
        '%s%s'
        '<p class="note ql-foot">本页为最新一期季报全文。'
        '<a href="%s">单独打开 %s（便于打印与分享）</a> · '
        '<a href="%s">全部季报</a></p>%s</section>'
        % (html.escape(label), cover, body_html,
           href("/quarterly/%s.html" % latest_day), html.escape(label),
           href("/quarterly/index.html"), more))


def _macro_journal_panel():
    """判断记分卡台账：周报 J 编号判断的概率 · 可机读结算命题 · 到期结果 · Brier 校准。"""
    try:
        import macro_journal
        entries = macro_journal.load_journal()
    except Exception as exc:  # noqa: BLE001
        log.warn("render.macro_journal_failed", error=str(exc)[:200])
        return ""
    if not entries:
        return ""
    try:
        import store
        latest = store.latest_market()
    except Exception as exc:  # noqa: BLE001
        log.warn("render.mj_latest_market_failed", error=str(exc)[:200])
        latest = {}
    today = datetime.now(timezone.utc).date()
    try:
        st = macro_journal.summary(entries)
    except Exception as exc:  # noqa: BLE001
        log.warn("render.mj_summary_failed", error=str(exc)[:200])
        st = {"resolved": 0, "hits": 0, "open": 0, "unspecified": 0,
              "hit_rate": None, "mean_brier": None}

    rows = []
    for e in sorted(entries, key=lambda x: (x.get("report") or "", x.get("id") or ""),
                    reverse=True):
        eid = "%s · %s" % ((e.get("report") or "")[5:], e.get("id") or "")
        prob = e.get("prob")
        prob_txt = ("%g%%" % prob) if isinstance(prob, (int, float)) else "—"
        spec = _mj_cond_text(e) if (e.get("series") or e.get("op") == "event") else "—"
        due = e.get("due") or "—"
        cur = "—"
        lv = (latest or {}).get(e.get("series") or "")
        if lv and isinstance(lv.get("value"), (int, float)):
            cur = "%s <small>%s</small>" % (html.escape(_mj_fmt(e["series"], lv["value"])),
                                             html.escape(str(lv.get("date") or "")[5:]))
        if e.get("op") == "event" and e.get("evidence"):
            cur = "%s" % html.escape(str(e["evidence"])[:60])
        status = e.get("status")
        if status == "resolved":
            hit = e.get("occurred")
            res = ('<span class="mj-tag %s">%s</span> <small>Brier %s</small>'
                   % ("mj-hit" if hit else "mj-miss", "命中" if hit else "未命中",
                      ("%.3f" % e["brier"]) if e.get("brier") is not None else "—"))
        elif status == "unresolvable":
            res = '<span class="mj-tag mj-wait">无法结算</span>'
        elif status == "open":
            try:
                days = (date.fromisoformat(due) - today).days
            except ValueError:
                log.debug("render.mj_bad_due", due=due)
                days = None
            res = '<span class="mj-tag mj-wait">%s</span>' % (
                "今日到期" if days is not None and days <= 0 else
                ("%d 天后" % days if days is not None else "在役"))
        else:
            res = '<span class="mj-tag mj-wait">未绑定命题</span>'
        rows.append(
            '<tr><td class="mj-id">%s</td><td class="mj-claim">%s</td><td class="num">%s</td>'
            '<td class="mj-spec">%s</td><td class="num">%s</td><td class="num">%s</td>'
            '<td>%s</td></tr>'
            % (html.escape(eid), html.escape(e.get("claim") or ""), html.escape(prob_txt),
               html.escape(spec), html.escape(due), cur, res))

    # 标志性图形：取第一条有当前读数的在役判断，画「阈值线 + 当前点 + 概率条」。
    # 这是本页独有的视觉行为——把「判断 → 可证伪 → 会被对账」一眼说清。
    life_svg = ""
    try:
        import charts
        for e in sorted(entries, key=lambda x: (x.get("report") or "", x.get("id") or "")):
            if e.get("status") != "open" or not e.get("series"):
                continue
            lv = (latest or {}).get(e.get("series") or "")
            if not lv or not isinstance(lv.get("value"), (int, float)):
                continue
            life_svg = charts.figure(
                "4", "一条判断的完整生命：给定概率、当前读数与证伪阈值",
                "（%s · %s）" % (e.get("series"), _mj_cond_text(e)),
                charts.judgment_life({
                    "claim": e.get("claim") or "", "prob": e.get("prob") or 0,
                    "series": e.get("series"), "op": e.get("op"),
                    "lo": e.get("lo"), "hi": e.get("hi"),
                    "cur": lv.get("value"), "due": e.get("due") or "",
                    "thr_text": _mj_fmt(e.get("series"), e.get("lo")),
                    "cur_text": _mj_fmt(e.get("series"), lv.get("value")),
                }),
                "行情接口 · 判断台账",
                "虚线为证伪阈值；实心点为当前读数；底部横条为给定概率。"
                "到期按行情自动结算并计 Brier。",
                legend_items=[(charts.ACCENT, "证伪阈值"), (charts.C3, "当前读数")])
            break
    except Exception as exc:  # noqa: BLE001
        log.warn("render.journal_life_chart_failed", error=str(exc)[:160])

    parts = [
        '<section class="mh-journal" id="journal">'
        '<div class="mh-hero-top"><h2>判断记分卡台账</h2>'
        '<span class="mh-range">到期按行情自动结算 · 计 Brier</span></div>'
        '<p class="mh-jlede">周报每期给出 3–4 条带编号的 J 判断，写明概率、期限、证伪阈值，'
        '并绑定一条可机读的结算命题（如 <code>USDJPY ≤ 158 @2027-01-20</code>）。'
        '到期由系统按市场序列自动结算——不经人手、不看新闻——命中与否和 Brier 分公开可查。</p>'
        + life_svg,
        '<p class="mh-jsum">已结算 <b>%s</b> 条 · 命中 <b>%s</b>'
        % (st.get("resolved", 0), st.get("hits", 0)),
    ]
    if st.get("hit_rate") is not None:
        parts.append('（%s%%）' % ("%g" % st["hit_rate"]))
    if st.get("mean_brier") is not None:
        parts.append(' · 平均 Brier <b>%.3f</b>' % st["mean_brier"])
    parts.append(' · 在役 <b>%s</b> 条</p>' % st.get("open", 0))
    try:
        vd = macro_journal.verdict(entries, latest)
    except Exception as exc:  # noqa: BLE001
        log.debug("render.mj_verdict_failed", error=str(exc)[:120])
        vd = {}
    try:
        pol = macro_journal.polarity_issues(entries)
    except Exception as exc:  # noqa: BLE001
        log.debug("render.mj_polarity_failed", error=str(exc)[:120])
        pol = []
    if pol:
        parts.append('<p class="mh-jwarn">结算命题方向与判断文字相反，会反向计分：%s</p>'
                     % html.escape("；".join(pol)))
    if vd.get("all_satisfied") and vd.get("total", 0) >= 2:
        parts.append('<p class="mh-jwarn">注意：在役 %d 条结算命题在当前读数下已全部成立——'
                     '本期判断卡押的是「现状延续」，对新增信息的贡献有限。'
                     '按规则，下一期至少一条应押「变化」。</p>' % vd["total"])
    elif vd.get("monotone") and vd.get("total", 0) >= 2:
        parts.append('<p class="mh-jwarn">注意：在役 %d 条判断的比较方向全部相同（%s），'
                     '缺少对冲判断。</p>' % (vd["total"], html.escape(vd["dirs"][0])))
    parts.append(
        '<div class="macro-table-wrap"><table class="mh-jou"><thead><tr>'
        '<th scope="col">期次 · 编号</th><th scope="col">判断</th><th scope="col">概率</th>'
        '<th scope="col">结算命题</th><th scope="col">到期</th><th scope="col">当前</th>'
        '<th scope="col">结果</th></tr></thead><tbody>%s</tbody></table></div>'
        '<p class="note">结算口径：取到期日当天或之前最近一条观测（最多回看 7 天）与阈值比较；'
        '区间命题看是否落在区间内。没有可用观测记「无法结算」，不猜、不补值。'
        'Brier 越低越好（0.25 ≈ 抛硬币）。</p></section>'
        % "".join(rows))
    return "".join(parts)


_BOLD_LINE_RE = re.compile(r"(?m)^(\*\*[^*\n]{2,40}\*\*)[ \t]*\n(?=[^\s|#>])")


def _space_after_headline(md_text):
    """在「加粗短标题」后补一个空行。

    md2html 把连续两行非空文本并成 <ul class="items"><li>…，于是本期论点的
    短标题与展开段会被渲染成两个项目符号。补空行后标题是独立 <p><strong>。</p>
    """
    return _BOLD_LINE_RE.sub(lambda m: m.group(1) + "\n\n", md_text or "")


def _macro_weekly_panel():
    """Render latest weekly report excerpt, archive index and dated static report pages."""
    source_dir = os.path.join(pkg().OUT, "macro-weekly")
    try:
        files = [os.path.join(source_dir, name) for name in os.listdir(source_dir)
                 if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.md", name)]
    except OSError:
        files = []
    files.sort(reverse=True)
    archive_rows = []
    latest_raw = ""
    latest_path = None
    for path in files:
        day = os.path.basename(path)[:-3]
        try:
            with open(path, encoding="utf-8") as f:
                raw = f.read()
        except OSError:
            continue
        if latest_path is None:
            latest_raw = raw
            latest_path = path
        report_html = md2html(_normalize_scope(_space_after_headline(raw)))
        report_path = "/macro-weekly/%s.html" % day
        report_body = ('<p class="note"><a href="%s">返回宏观研究</a> · '
                       '<a href="%s">报告归档</a></p>%s'
                       % (href("/macro.html"), href("/macro-weekly/index.html"), report_html))
        write("macro-weekly/%s.html" % day,
              page("10+3宏观研究周报", "周报 · %s" % day, report_body,
                   "macro", big=False, urlpath=report_path))
        archive_rows.append('<li><a href="%s">%s</a></li>' % (href(report_path), html.escape(day)))

    archive_body = ('<p class="lede">覆盖 10+3 的 13 个成员（东盟十国加中国、日本、韩国），并单列中国香港经济体的监测数据。按周归档的 10+3宏观研究周报，每期均含证据编号、'
                    '传导机制、风险情景与下周监测清单；自动化研究材料不代表 AMRO 官方观点。</p>'
                    '<ul class="plain-list">%s</ul>' % ("".join(archive_rows) or "<li>暂无周报。</li>"))
    write("macro-weekly/index.html",
          page("10+3宏观研究周报 · 归档", "周报 · 报告索引", archive_body,
               "macro", big=False, urlpath="/macro-weekly/index.html"))
    if not latest_raw:
        return ('<p class="note">周报尚未生成。云端周度任务启用后，报告将在此更新；'
                '归档入口：<a href="%s">周报列表</a>。</p>' % href("/macro-weekly/index.html"))

    # 研究台读两节：核心判断（结论）+ 传导机制（链条），全文进单期页面。
    # 事实段不摘——它与「年度指标」表是同一批数据，避免读两遍。
    #
    # 2026-12-19：摘录从「整段 markdown 直出」改成结构化——核心判断做成
    # 带「事实/推断」徽标的卡片；传导机制拆成 冲击 → 变量 → 影响 → 可观察后果
    # 四段链。原文不动（全文页照旧），只是不再把四段长句堆成一段。
    latest_day = os.path.basename(latest_path)[:-3]
    blocks = re.split(r"(?m)^## ", latest_raw)
    head = blocks[0] if blocks else ""
    thesis_blk = judge_blk = chain_blk = scenario_blk = ""
    for blk in blocks[1:]:
        title = blk.splitlines()[0].strip() if blk.splitlines() else ""
        if title.startswith("本期论点"):
            thesis_blk = blk
        elif title.startswith("本周核心判断"):
            judge_blk = blk
        elif title.startswith("传导机制与宏观含义"):
            chain_blk = blk
        elif title.startswith("风险情景与证伪条件"):
            scenario_blk = blk

    links = ('<p class="macro-report-links">'
             '<a href="%s">阅读 %s 全文（含风险情景与证据索引）→</a>'
             '<a href="%s">全部报告</a></p>'
             % (href("/macro-weekly/%s.html" % latest_day), html.escape(latest_day),
                href("/macro-weekly/index.html")))

    thesis_txt, score_html = _thesis_parts(thesis_blk)
    judgments = [_judge_parts(it) for it in _md_list_items(judge_blk)]
    judgments = [j for j in judgments if j]
    chains = [c for c in (_split_chain(it) for it in _md_list_items(chain_blk)) if c]
    scen_html = _scenario_table(scenario_blk)

    if not judgments or not chains:
        # 解析不出来就退回旧渲染，页面不至于空白
        excerpt = head + "".join("## " + b for b in (judge_blk, chain_blk) if b)
        report_html = md2html(_normalize_scope(_space_after_headline(excerpt or latest_raw)))
        return '<div class="macro-report-brief">%s</div>%s' % (report_html, links)

    mrange = re.search(r"监测区间[：:]\s*([^·\n]+)", head)
    range_text = mrange.group(1).strip() if mrange else latest_day
    range_text = range_text.replace(" 至 ", " → ")

    judge_html = "".join(
        '<li>%s</li>' % "".join(
            '<span class="mh-b%s">%s</span><p>%s</p>'
            % (" mh-infer" if lab == "推断" else "", html.escape(lab) if lab else "·",
               _cite_html(txt))
            for lab, txt in parts)
        for parts in judgments)
    chain_html = "".join(
        '<div class="mh-chain"><div class="mh-chain-grid">%s</div>%s</div>'
        % ("".join('<div class="mh-step"><span class="mh-k">%s</span>'
                   '<span class="mh-v">%s</span></div>' % (html.escape(k), _cite_html(v))
                   for k, v in steps),
           ('<p class="mh-chain-note">%s</p>' % _cite_html(tail)) if tail else "")
        for steps, tail in chains)

    if thesis_txt or score_html:
        hero = (
            '<section class="mh-hero">'
            '<div class="mh-hero-top"><h2>本期论点</h2>'
            '<span class="mh-range">%s</span></div>'
            '%s%s</section>'
            % (html.escape(range_text),
               ('<p class="mh-thesis-line">%s</p>' % _cite_html(thesis_txt)) if thesis_txt else "",
               score_html))
        body_mid = ('<h2>本周核心判断</h2><ol class="mh-judge">%s</ol>' % judge_html)
    else:
        hero = (
            '<section class="mh-hero">'
            '<div class="mh-hero-top"><h2>本周核心判断</h2>'
            '<span class="mh-range">%s</span></div>'
            '<ol class="mh-judge">%s</ol></section>'
            % (html.escape(range_text), judge_html))
        body_mid = ""
    tail = ('<h2>风险情景与证伪条件</h2>%s' % scen_html) if scen_html else ""
    return (hero + links + body_mid
            + '<h2>传导机制与宏观含义</h2>'
            + '<div class="mh-chains">%s</div>' % chain_html + tail)


def _evidence_rows(rows, tr, limit=10):
    """支撑情报：标题（中文）+ 来源 + 日期 + 中文摘要；英文摘要不显示，保持页面语言一致。"""
    out = []
    for it in (rows or [])[:limit]:
        title = it.get("title") or ""
        shown = tr.get(title) or title
        hover = (' title="%s"' % html.escape(title)) if shown != title else ""
        summary = re.sub(r"\s+", " ", (it.get("summary") or "")).strip()
        letters = [c for c in summary if c.isalpha()]
        if letters and sum(1 for c in letters if "\u4e00" <= c <= "\u9fff") / len(letters) < 0.5:
            summary = ""  # 英文摘要不进中文页面，标题已有译文
        summary = summary[:120] + ("…" if len(summary) > 120 else "")
        out.append(
            '<li><div class="when">%s</div><div><p class="what"><a href="%s"%s>%s</a></p>'
            '%s<p class="note">%s</p></div></li>'
            % (html.escape((it.get("published") or "")[:10] or "—"),
               html.escape(it.get("link") or "#"), hover, html.escape(shown),
               ('<p class="ev-sum">%s</p>' % html.escape(summary)) if summary else "",
               html.escape(_source_name(it.get("source")))))
    return "".join(out) or '<li>暂无材料。</li>'


def _amro_lede_block():
    """首屏定调：一句话论点 + 三个关键数字。取代原来的导语段落。"""
    rows = _macro_weekly_rows()
    if not rows:
        return ""
    latest = rows[0]
    thesis = latest.get("thesis") or ""
    tiles = []
    for label, value, sub in latest.get("kpis") or []:
        tiles.append('<div class="am-kpi"><b>%s</b><span>%s</span><small>%s</small></div>'
                     % (_e(value), _e(label), _e(sub)))
    return (
        '<section class="am-lede">'
        '<p class="am-kicker">10+3 区域宏观研究 · %s</p>'
        '<h2 class="am-thesis">%s</h2>'
        '<p class="am-deck">%s</p>'
        '<div class="am-kpis">%s</div>'
        '<p class="am-meta">%s · <a href="%s">本期周报全文</a> · '
        '<a href="%s">季度深度研究</a></p>'
        '</section>'
        % (_e(latest.get("label") or ""), _e(thesis),
           _e(latest.get("deck") or ""), "".join(tiles),
           _e(latest.get("range") or ""),
           href("/macro-weekly/%s.html" % latest.get("day")),
           href("/quarterly/%s.html" % (latest.get("qday") or "")) if latest.get("qday")
           else href("/macro.html#quarterly")))


def _macro_weekly_rows():
    """读最新周报，抽出论点、区间、三个关键数（供首屏与图表）。"""
    d = os.path.join(pkg().OUT, "macro-weekly")
    try:
        names = [n for n in os.listdir(d) if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.md", n)]
    except OSError as exc:
        log.debug("render.weekly_dir_missing", error=str(exc)[:120])
        return []
    names.sort(reverse=True)
    out = []
    qfiles = _quarterly_files()
    for name in names[:1]:
        day = name[:-3]
        try:
            with open(os.path.join(d, name), encoding="utf-8") as f:
                raw = f.read()
        except OSError as exc:
            log.warn("render.weekly_unreadable", day=day, error=str(exc)[:160])
            continue
        blocks = re.split(r"(?m)^## ", raw)
        thesis, thesis_deck, rng, kpis = "", "", "", []
        for b in blocks[1:]:
            t0 = b.splitlines()[0].strip() if b.splitlines() else ""
            if t0.startswith("本期论点"):
                body = [ln.strip() for ln in b.splitlines()[1:] if ln.strip()
                        and not ln.strip().startswith("|")]
                # 首屏是 34px 的大标题，[M9][M11][E9] 这种编号在里面很碍眼；
                # 编号在正文与证据索引里保留，标题只留判断本身。
                joined = re.sub(r"\s*\[[EDM]\d+\]", "", " ".join(body)).strip()
                # 短标题（加粗单行）+ 一句展开：2026-12-22 起周报首行写 **短标题**
                mh = re.match(r"^\*\*(.+?)\*\*\s*(.*)$", " ".join(body), re.S)
                if mh:
                    headline = re.sub(r"\s*\[[EDM]\d+\]", "", mh.group(1)).strip("。 ")[:28]
                    deck = re.sub(r"\s*\[[EDM]\d+\]", "", mh.group(2)).strip()[:180]
                else:
                    # 老报告没有加粗标题：按标点拆第一分句当标题（不硬切字符，
                    # 硬切会把「金融条件被动收紧」切成「被 / 动收紧」）
                    headline, deck = joined, ""
                    for sep in ("；", ";", "，", ","):
                        parts = re.split(sep, joined, maxsplit=1)
                        if len(parts) == 2 and 4 <= len(parts[0]) <= 30:
                            headline, deck = parts[0].strip("，。 "), parts[1].strip()
                            break
                    else:
                        headline, deck = joined[:28], joined[28:]
                thesis = headline
                thesis_deck = deck
        m = re.search(r"监测区间[：:]\s*([^·\n]+)", raw)
        if m:
            rng = m.group(1).strip().replace(" 至 ", " → ")
        # 三个关键数：取记分卡的概率分布 + 在役条数 + 市场最大变动
        try:
            import macro_journal
            ent = macro_journal.load_journal()
            mine = [e for e in ent if e.get("report") == day]
            if mine:
                probs = [float(e["prob"]) for e in mine if isinstance(e.get("prob"), (int, float))]
                if probs:
                    kpis.append(("本期判断", "%d 条" % len(mine),
                                 "概率 %g–%g%%" % (min(probs), max(probs))))
        except Exception as exc:  # noqa: BLE001
            log.debug("render.weekly_kpi_journal_failed", error=str(exc)[:120])
        try:
            import macro_market
            mk = macro_market.build_market_evidence()
            chg = [(r.get("label") or "", r.get("chg_1w") or "") for r in mk
                   if r.get("chg_1w")]
            if chg:
                kpis.append(("市场", "%d 条序列" % len(mk), "含利率/汇率/风险/商品"))
        except Exception as exc:  # noqa: BLE001
            log.debug("render.weekly_kpi_market_failed", error=str(exc)[:120])
        if qfiles:
            kpis.append(("季度研究", _quarter_label(qfiles[0][0]), "季度 · 逐经济体"))
        out.append({"day": day, "label": day,
                    "thesis": thesis, "deck": thesis_deck, "range": rng, "kpis": kpis,
                    "qday": qfiles[0][0] if qfiles else ""})
    return out


def _e(v):
    return html.escape(str(v if v is not None else ""))


def _figure_library():
    """图表库：key → SVG figure HTML。宏观页与季报的 [[FIG:key]] 共用同一份数据与文案。

    返回 {} 表示没有数据（调用方不渲染图）。
    """
    try:
        import charts
    except Exception as exc:  # noqa: BLE001
        log.warn("render.charts_unavailable", error=str(exc)[:160])
        return {}
    snap = {}
    try:
        with open(os.path.join(pkg().OUT, "macro", "indicators.json"), encoding="utf-8") as f:
            snap = json.load(f)
    except (OSError, ValueError) as exc:
        log.warn("render.macro_snapshot_unreadable", error=str(exc)[:160])
    countries = (snap or {}).get("countries") or {}
    if not countries:
        return {}

    def obs(code, key):
        row = ((countries.get(code) or {}).get("indicators") or {}).get(key) or {}
        vals = [o for o in (row.get("observations") or [])
                if o.get("value") is not None and o.get("year")]
        if not vals:
            return None, None
        vals.sort(key=lambda o: int(o["year"]))
        return vals[-1]["value"], int(vals[-1]["year"])

    names = {"BN": "文莱", "KH": "柬埔寨", "ID": "印尼", "LA": "老挝", "MY": "马来西亚",
             "MM": "缅甸", "PH": "菲律宾", "SG": "新加坡", "TH": "泰国", "VN": "越南",
             "CN": "中国内地", "HK": "中国香港", "JP": "日本", "KR": "韩国"}
    lib = {}
    ecol = charts.colors_by_label(names)  # 经济体 → 颜色（跨图一致，定义在所有分支之外）

    # growth：增长分化
    rows, years = [], set()
    for code, label in names.items():
        v, y = obs(code, "gdp_growth")
        if v is None:
            continue
        rows.append((label, float(v), str(y)))
        years.add(y)
    if len(rows) >= 5:
        rows.sort(key=lambda r: r[1], reverse=True)
        yr = ("%d" % max(years)) if len(years) == 1 else "各年不同"
        lib["growth"] = charts.figure(
            "1", "10+3 区域实际 GDP 增速：分层而非同步",
            "（百分比，%s 年观测）" % yr,
            charts.hbar(rows, unit="%", highlight="越南", colors=ecol),
            "World Bank 年度指标",
            "按增速降序排列。各经济体观测年见行末标注；缅甸为唯一负增长。"
            "中国香港为单列经济体（非 10+3 成员），仅作分项，不计入成员合计。",
            legend_items=charts.economy_legend(names))

    # inflation：通胀双峰
    inf = []
    for code, label in names.items():
        v, _y = obs(code, "inflation")
        if v is not None:
            inf.append((label, float(v)))
    if len(inf) >= 5:
        inf.sort(key=lambda r: r[1], reverse=True)
        hi_v = round(inf[0][1], 1)
        lo_v = round(inf[-1][1], 1)
        lib["inflation"] = charts.figure(
            "2", "通胀已分裂为双峰：一端 %s%%，一端 %s%%" % (hi_v, lo_v),
            "（CPI 同比，百分比，最新观测年）",
            charts.lollipop(inf, unit="%", colors=ecol),
            "World Bank 年度指标",
            "零轴以左为通缩区间。两端差距超过 8 个百分点，"
            "意味着区域不存在统一的货币政策立场。中国香港为单列经济体，非 10+3 成员。",
            legend_items=charts.economy_legend(names))

    # buffer：外部缓冲散点
    pts = []
    for code, label in names.items():
        rv, _ = obs(code, "reserves_months")
        cv, _ = obs(code, "current_account")
        if rv is None or cv is None:
            continue
        pts.append((label, float(rv), float(cv), ""))
    if len(pts) >= 5:
        lib["buffer"] = charts.figure(
            "3", "外部缓冲：储备薄且经常账户为负的经济体集中在左下",
            "（横轴：外汇储备覆盖进口月数；纵轴：经常账户余额 % GDP）",
            charts.scatter(pts, "储备覆盖进口", "经常账户余额", x_unit="月", y_unit="% GDP",
                           colors=ecol),
            "World Bank 年度指标",
            "左下象限（淡色底）为双弱：储备低于中位数且经常账户逆差。"
            "颜色＝经济体（跨图一致）；左下象限（淡色底）为双弱：储备低于中位数且逆差。"
            "中国香港为单列经济体，非 10+3 成员。",
            legend_items=charts.economy_legend(names))

    # judgment：判断生命线（取第一条有当前读数的在役判断）
    try:
        import macro_journal
        import store
        ent = macro_journal.load_journal()
        latest = store.latest_market()
        for e in sorted(ent, key=lambda x: (x.get("report") or "", x.get("id") or "")):
            if e.get("status") != "open" or not e.get("series"):
                continue
            lv = (latest or {}).get(e.get("series") or "")
            if not lv or not isinstance(lv.get("value"), (int, float)):
                continue
            lib["judgment"] = charts.figure(
                "4", "一条判断的完整生命：给定概率、当前读数与证伪阈值",
                "（%s · %s）" % (e.get("series"), _mj_cond_text(e)),
                charts.judgment_life({
                    "claim": e.get("claim") or "", "prob": e.get("prob") or 0,
                    "series": e.get("series"), "op": e.get("op"),
                    "lo": e.get("lo"), "hi": e.get("hi"),
                    "cur": lv.get("value"), "due": e.get("due") or "",
                    "thr_text": _mj_fmt(e.get("series"), e.get("lo")),
                    "cur_text": _mj_fmt(e.get("series"), lv.get("value")),
                }),
                "行情接口 · 判断台账",
                "虚线为证伪阈值；实心点为当前读数；底部横条为给定概率。"
                "到期按行情自动结算并计 Brier。")
            break
    except Exception as exc:  # noqa: BLE001
        log.warn("render.figure_judgment_failed", error=str(exc)[:160])
    return lib


# 只吃行内空白，不吃换行：\s* 会把标记前后的空行一起删掉，占位符于是与相邻段落
# 合并，被 md2html 的「连续多行 → <ul class="items">」规则吞成 <li>，
# 渲染出来就是一个带列表符号的图（实测 Figure 3 前多了一个「–」）。
FIG_MARK_RE = re.compile(r"(?m)^[ \t]*\[\[FIG:([a-z_]+)\]+\][ \t]*$")


def _expand_figures(md_text, lib=None, keep=None):
    """把正文里的 [[FIG:key]] 标记换成图表占位符。

    为什么用占位符而不是直接插 SVG：md2html 会 html.escape 整段文本（这是它的安全
    设计），直接插进去的 <svg> 会被转义成文本。所以先换成 ``\x01FIG0\x01`` 这类
    占位符，等 md2html 跑完再还原成真正的 HTML。
    传入 keep 列表时把 HTML 追加进去；不传则就地还原返回完整字符串。
    """
    lib = _figure_library() if lib is None else lib
    if not lib:
        return FIG_MARK_RE.sub("", md_text or "")
    blocks = keep if keep is not None else []  # 必须就地写入，副本传不回去

    def rep(m):
        html_svg = lib.get(m.group(1), "")
        if not html_svg:
            return ""
        blocks.append(html_svg)
        return "\x01FIG%d\x01" % (len(blocks) - 1)

    out = FIG_MARK_RE.sub(rep, md_text or "")
    if keep is not None:
        return out
    for i, block in enumerate(blocks):
        out = out.replace("\x01FIG%d\x01" % i, block)
    return out


def _md_with_figures(md_text):
    """先展开图占位符 → md2html → 还原成真图。季报正文走这条路径。"""
    blocks = []
    staged = _expand_figures(md_text, keep=blocks)
    html_out = md2html(_normalize_scope(staged))
    for i, block in enumerate(blocks):
        # 独占一行的占位符会被 md2html 包进 <p>：连 <p> 一起去掉，直接出 <figure>
        html_out = html_out.replace("<p>\x01FIG%d\x01</p>" % i, block)
        html_out = html_out.replace("\x01FIG%d\x01" % i, block)
    return html_out


def _amro_figures():
    """宏观页图证：增长 / 通胀 / 外部缓冲三张。"""
    lib = _figure_library()
    return "".join(lib.get(k, "") for k in ("growth", "inflation", "buffer"))


def _amro_read_block():
    """深读入口：长文不铺在本页，给摘要卡与链接。"""
    cards = []
    rows = _macro_weekly_rows()
    if rows:
        latest = rows[0]
        cards.append(
            '<a class="am-card" href="%s">'
            '<span class="am-card-k">周报 · %s</span>'
            '<span class="am-card-t">10+3宏观研究周报</span>'
            '<span class="am-card-d">本期论点、事实与推断、传导机制、风险情景、'
            '下周监测清单与证据索引。</span>'
            '<span class="am-card-go">阅读全文 →</span></a>'
            % (href("/macro-weekly/%s.html" % latest.get("day")),
               _e(latest.get("range") or latest.get("day"))))
    qfiles = _quarterly_files()
    if qfiles:
        qday = qfiles[0][0]
        # 深读卡片标题用报告名（与周报卡片「10+3宏观研究周报」一致）；观点式标题只在季报封面
        cards.append(
            '<a class="am-card" href="%s">'
            '<span class="am-card-k">季报 · %s</span>'
            '<span class="am-card-t">10+3 区域宏观研究季报</span>'
            '<span class="am-card-d">周期定位、逐经济体分化、专题分析、'
            '季度判断与政策建议，附指标附录。</span>'
            '<span class="am-card-go">阅读全文 →</span></a>'
            % (href("/quarterly/%s.html" % qday), _e(_quarter_label(qday))))
    if not cards:
        return ""
    return ('<section class="am-read"><div class="am-sec-h"><span>深读</span>'
            '<span class="am-sec-r">全文与证据索引</span></div>'
            '<div class="am-cards">%s</div></section>' % "".join(cards))


def build_amro(decision_entries):
    """10+3 区域宏观研究页。

    2026-12-19 信息架构（去重重构）：
      首页 = 每日简报（今日要点 / 区域动态 / …）+ 核心利率/汇率；
      本页 = 本周核心判断 → 关键读数 → 传导机制 → 区域汇率与风险信号 → 年度指标 → 口径。
    区域汇率只在本页出现一次；核心利率/汇率只在简报出现（本页只给链接）。
    """
    mat = amro_material(_load_items(), decision_entries)
    n_src = _source_count()
    fx_panel = _macro_fx_panel()
    # 2026-12-22 信息架构重排：长文移出本页，只留「定调 → 判断 → 图证 → 深读」。
    # 原来周报全文 + 季报全文铺在同一页，18 个二级标题、12 万字符，读者找不到要点。
    # 周报 / 季报的详情页、归档页由这两个面板写盘。它们的返回 HTML 不再内嵌本页
    # （2026-12-22 重排后正文移出），但**必须调用**——否则 render 不再重写这两套页面，
    # 详情页永远停在旧版本（实测改名后周报页还是旧名字）。
    _macro_weekly_panel()
    _quarterly_panel()
    figures = _amro_figures()
    body = (
        _amro_lede_block()
        + _macro_journal_panel()
        + (('<section class="am-figs"><div class="am-sec-h">'
            '<span>图证</span><span class="am-sec-r">数据支撑本期判断</span></div>'
            + figures + '</section>') if figures else '')
        + _amro_read_block()
        + (('<section class="am-fx"><div class="am-sec-h"><span>区域汇率与风险信号</span>'
            '<span class="am-sec-r">6 个货币 · 1周 / 1月 / 3月变动</span></div>'
            + fx_panel + '</section>') if fx_panel else '')
        + '<section class="am-notes"><div class="am-sec-h"><span>口径</span></div>'
        + '<ul class="caliber">'
        + '<li><b>证据</b>报告逐段标注编号（E# 情报 / D# 年度面板 / M# 市场定价）；'
          '无出处不写数，材料不足写「材料不足」，引用校验不通过则拒绝发布。</li>'
        + '<li><b>数据</b>年度指标来自 World Bank，标注观测年份，各经济体最新年份不同、'
          '不可当同年横截面；市场数据来自公开行情接口，过期标注日期。</li>'
        + '<li><b>考核</b>每期周报的 J 编号判断都带概率与可机读的结算命题，'
          '到期由系统按行情自动结算并计 Brier；判断可验证、可复盘。</li>'
        + '<li><b>范围</b>10+3 指东盟十国加中国、日本、韩国，共十三个成员；'
          '本期证据包取自这些经济体的官方源、AMRO、东盟秘书处等 %d 个公开信源。</li>'
          '<li><b>为什么单列中国香港</b>中国香港不是 10+3 的成员——它是中国的一个特别行政区，'
          '不占成员名额。但港元实行联系汇率制度、拥有独立的货币与统计体系，且是区域金融中心，'
          '把这些数据并入中国内地会混淆两种不同的货币制度安排。所以本报告把中国香港'
          '<b>单独列示</b>：它出现在分项与图表的最后一行并标「单列」，'
          '不进入成员合计，其数据不与内地互相替代。</li>'
          % n_src
        + '</ul></section>'
    )
    write("macro.html", page("10+3 宏观研究", "研究报告 · 判断 · 数据 · 情报", body, "macro",
                             urlpath="/macro.html"))
    stale = os.path.join(pkg().SITE, "amro.html")
    if os.path.exists(stale):
        os.remove(stale)
    return mat
