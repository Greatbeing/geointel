#!/usr/bin/env python3
"""watch.py — 触发条件监控与实时告警。

读取 out/decisions/*.json 里的 triggers：
- `type=count`（默认）：关键词命中条数达到 threshold → 写告警。
  旧 `keywords` 保持“任一词命中”的兼容语义；Week 5 的
  `keyword_groups` 为“组内任一、组间全部”，`exclude_keywords` 任一命中即排除。
- `type=value` + `series`（Week 2）：按 market_series 的数值判定，
  最近 window 条观测全部满足 op 与 threshold 的关系 → 写告警；
  无 series 字段或数据缺失/过期时，只输出「需人工读数」提示。

触发器可带的可选字段：
  series: market_series 里的序列名，如 "DFF" / "USDCNY"
  op: ">="（默认）/ ">" / "<=" / "<" / "=="
  window: 最近几条观测都要满足（默认 1，如“连续两月”可填 2）
  keyword_groups: [["盟友", "ally"], ["export control", "export restriction"]]
  exclude_keywords: ["education", "exam"]

用法：
  watch.py [--hours 24] [--out-dir out/alerts] [--llm-verify]
  watch.py [--questions questions.json] [--no-active-filter]
  GEOINTEL_ALERT_WEBHOOK=https://... watch.py --send

站点报告保留当前所有活跃告警；--send 只通知“上次未活跃、这次活跃”的
触发器，成功后才写状态，避免每 2 小时重复推送，网络失败也不会丢通知。

LLM 语义复核（--llm-verify 或环境变量 GEOINTEL_WATCH_LLM_VERIFY=1）：
关键词粗筛命中后，逐条把材料交给 LLM 判断「是否真支持该触发条件」，
返回 yes/no + 理由 + 引用的原文片段。LLM 不可用（网关挂了、超时、
返回不合规格）一律降级回规则口径：保留粗筛结果并在告警里注明
「未复核」。复核后的告警带理由与原文链接。
"""
import argparse
import glob
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

import llm
import render
import store
import weekly_summary

HERE = os.path.dirname(os.path.abspath(__file__))
# 数值触发用的市场数据超过这么多天没更新，就判为过期，不拿旧数判定
# 美元广义指数（DTWEXBGS）按周发布且滞后约 9 天，按工作日算单独放宽
VALUE_STALE_DAYS = 7
VALUE_STALE_OVERRIDE = {"DTWEXBGS": 15}
ALERT_WEBHOOK_ENV = "GEOINTEL_ALERT_WEBHOOK"
# LLM 复核总开关（1/true/yes 都算开）；--llm-verify 优先于它
LLM_VERIFY_ENV = "GEOINTEL_WATCH_LLM_VERIFY"
# 单轮复核上限：条数（控制 LLM 成本）与总时限（控制 watch 任务时长）
LLM_VERIFY_MAX_ENV = "GEOINTEL_WATCH_LLM_VERIFY_MAX"
LLM_VERIFY_TIMEOUT_ENV = "GEOINTEL_WATCH_LLM_VERIFY_TIMEOUT"
DEFAULT_VERIFY_MAX = 20
DEFAULT_VERIFY_TIMEOUT = 180
# 只有平铺 keywords 的 count 触发器：词数少于这个值就太宽——单个 "China"
# 会命中所有新闻，一个词就能凑出几十条无关告警，默认直接丢弃。
LEGACY_FLAT_KEYWORD_MIN = 2


def _terms(value):
    """只接受字符串数组；坏数据降级为空，不让一个触发器拖垮整轮。"""
    if not isinstance(value, (list, tuple)):
        return []
    return [k.strip().lower() for k in value if isinstance(k, str) and k.strip()]


def _groups(value):
    if not isinstance(value, (list, tuple)):
        return []
    return [g for g in (_terms(group) for group in value) if g]


# value 型触发器没写 series 时，按描述推断绑定（只在唯一匹配、方向明确时才绑）
SERIES_HINTS = [
    ("DGS10", ("10 年期美债", "10年期美债", "10 年美债", "10年美债", "10-year", "10y")),
    ("DGS2", ("2 年期美债", "2年期美债", "2-year")),
    ("DFF", ("联邦基金利率", "fed funds")),
    ("USDCNY", ("美元/人民币", "美元兑人民币", "usdcny", "usd/cny")),
    ("USDJPY", ("美元/日元", "美元兑日元", "usdjpy", "usd/jpy")),
    ("EURUSD", ("欧元/美元", "eurusd", "eur/usd")),
    ("DTWEXBGS", ("美元广义指数", "美元指数")),
    ("PCEPILFE", ("核心 pce", "core pce", "pce 物价", "pce通胀")),
    ("CPILFESL", ("核心 cpi", "core cpi", "cpi 同比", "cpi同比")),
]
# 月度指数：触发器阈值是同比增速（%），不是指数水平
SERIES_HINTS_MONTHLY = {"PCEPILFE": True, "CPILFESL": True}
UP_WORDS = ("站上", "突破", "超过", "升至", "上调至", "高于", ">=", "≥")
DOWN_WORDS = ("跌破", "低于", "降至", "<=", "≤")


# 触发器/备忘录里常见的别名 -> 内部序列名（如 DXY -> DTWEXBGS）
SERIES_ALIASES = {"DXY": "DTWEXBGS", "US10Y": "DGS10", "US2Y": "DGS2", "FED_FUNDS": "DFF"}


def apply_series_alias(trig):
    """把触发器里的序列别名换成内部序列名（DXY -> DTWEXBGS 等）。"""
    if isinstance(trig.get("series"), str):
        trig["series"] = SERIES_ALIASES.get(trig["series"].strip().upper(), trig["series"])
    return trig


def monthly_yoy(series, lookback=13):
    """月度指数的同比增速（%）：最新值 / 12 个月前的值 - 1。数据不足返回 None。"""
    try:
        hist = store.market_history(series, limit=lookback)
    except Exception:
        return None
    if len(hist) < 2:
        return None
    # store.market_history 返回 (date, value) 元组，按日期从新到旧。
    # 找“正好早 12 个月”的那一行，而不是最旧的一行：多抓几个月也不影响。
    new_d, new_v = hist[0]
    try:
        ty, tm = int(new_d[:4]), int(new_d[5:7])
    except (TypeError, ValueError, IndexError):
        return None
    want = ty * 12 + tm - 12  # 12 个月前的 (年,月) 序号
    best = None
    for d, v in hist[1:]:
        try:
            key = int(d[:4]) * 12 + int(d[5:7])
        except (TypeError, ValueError, IndexError):
            continue
        # 正好 12 个月前最好；该月没发布（FRED 留空）时退到最近的更早月份
        if key == want and v:
            return round((new_v / v - 1) * 100, 2)
        if key < want and v and (best is None or key > best[0]):
            best = (key, v)
    if best:
        return round((new_v / best[1] - 1) * 100, 2)
    return None


def infer_series(trig):
    if trig.get("kind") != "value" or trig.get("series"):
        return trig
    desc = (trig.get("description") or "").lower()
    # 按描述里出现的位置排序：多个序列同时出现时取最先提到的那个
    # （“核心 PCE … （或 CPI …）” 以 PCE 为准）
    hits = []
    for s, hints in SERIES_HINTS:
        pos = min((desc.find(h.lower()) for h in hints if h.lower() in desc), default=-1)
        if pos >= 0:
            hits.append((pos, s))
    hits.sort()
    found = [s for _pos, s in hits[:1]]
    # 该序列在描述里“附近”的口径词：环比/年化 ≠ 同比，不能拿同比去比环比阈值
    near = desc[max(0, hits[0][0] - 12): hits[0][0] + 40] if hits else ""
    is_yoy = "同比" in near and not any(w in near for w in ("环比", "年化"))
    try:
        float(trig.get("threshold"))
    except (TypeError, ValueError):
        return trig
    if not found:
        return trig
    up = any(w in desc for w in UP_WORDS)
    down = any(w in desc for w in DOWN_WORDS)
    if up == down:
        return trig
    name = SERIES_ALIASES.get(found[0], found[0])
    if SERIES_HINTS_MONTHLY.get(name):
        # 只有描述明确说“同比”才自动判定：环比/年化是另一种口径，
        # 用同比去比环比阈值会把 3% 和 0.35% 混为一谈
        if not is_yoy:
            return trig
        trig["series"] = name
        trig["measure"] = "yoy"
    else:
        trig["series"] = name
    trig["op"] = trig.get("op") or (">=" if up else "<=")
    trig["series_inferred"] = True
    return trig


def active_slugs(questions_path):
    """读取 questions.json，返回活跃 slug 集合；文件缺失/读不出返回 None。

    None 表示「没有可用的活跃清单」，调用方退回旧行为（不按 slug 过滤）：
    不能因为一份坏文件让所有告警静默消失。
    """
    try:
        with open(questions_path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, TypeError):
        return None
    questions = data.get("questions") if isinstance(data, dict) else None
    if not isinstance(questions, list):
        return None
    slugs = set()
    for q in questions:
        if not isinstance(q, dict):
            continue
        slug = q.get("slug")
        if isinstance(slug, str) and slug.strip():
            slugs.add(slug.strip())
    return slugs


def _latest_decisions(decisions_dir):
    """按 slug 取最新一份备忘录：{slug: (day, name, path)}。"""
    latest = {}
    for path in glob.glob(os.path.join(decisions_dir, "*.json")):
        name = os.path.basename(path)[:-5]
        m = re.match(r"^(\d{4}-\d\d-\d\d)-(.+)$", name)
        day, slug = (m.group(1), m.group(2)) if m else ("", name)
        prev = latest.get(slug)
        if prev is None or day >= prev[0]:
            latest[slug] = (day, name, path)
    return latest


def _decision_slug(name):
    """从备忘录文件名（2026-11-23-chips）里取出 slug（chips）。"""
    m = re.match(r"^\d{4}-\d\d-\d\d-(.+)$", name)
    return m.group(1) if m else name


def _filter_active(latest, questions_path):
    """返回 (活跃 slug 集合或 None, 被跳过的 slug 列表)。

    questions_path 为空/读不出 -> (None, [])，即不过滤（旧行为）。
    清单非空但和 decisions 目录一个 slug 都对不上时也退回不过滤：这种
    情况多半是目录配错（例如测试用临时目录），静默丢掉全部触发器会让
    监控无声停摆，比多扫几个旧 slug 更危险。
    """
    active = active_slugs(questions_path) if questions_path else None
    if active is None:
        return None, []
    if active and not (set(latest) & active):
        return None, []
    return active, sorted(set(latest) - active)


def load_triggers(decisions_dir, questions_path=None, require_groups=True):
    """读取备忘录里的 triggers；同一 slug 只取最新一份。

    questions_path 可读时只加载活跃 slug 的触发器。require_groups 为 True
    时，只有平铺 keywords 且词数少于 LEGACY_FLAT_KEYWORD_MIN 的 count
    触发器会被丢弃（单词 OR 太宽，如 "China" 会命中所有新闻）；带
    keyword_groups 的触发器不受影响。value 型绑定 market_series，
    不因关键词为空被丢弃。输出按 (decision, id) 排序，保证告警页稳定。
    """
    latest = _latest_decisions(decisions_dir)
    active, _skipped = _filter_active(latest, questions_path)

    out = []
    for slug in sorted(latest):
        _day, name, path = latest[slug]
        if active is not None and slug not in active:
            continue
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        for t in data.get("triggers") or []:
            if not isinstance(t, dict):
                continue
            kws = _terms(t.get("keywords"))
            groups = _groups(t.get("keyword_groups"))
            trig = {
                "decision": name,
                "question": data.get("question", ""),
                "id": t.get("id", "?"),
                "description": t.get("description", ""),
                "action": t.get("action", ""),
                "threshold": t.get("threshold"),
                "kind": (t.get("type") or "count").lower(),
                "keywords": kws,
                "keyword_groups": groups,
                "exclude_keywords": _terms(t.get("exclude_keywords")),
            }
            # value 型才用的数值判定字段（没有也不报错，走人工读数）
            for extra in ("series", "op", "window", "measure"):
                if t.get(extra) is not None:
                    trig[extra] = t.get(extra)
            infer_series(trig)
            apply_series_alias(trig)
            if trig["kind"] == "value":
                # 没有 series 也必须进入人工读数清单，不能静默丢弃。
                out.append(trig)
                continue
            if not (kws or groups):
                # 空关键词的 count 触发器没有可判定的条件（旧行为）。
                continue
            if require_groups and not groups and len(kws) < LEGACY_FLAT_KEYWORD_MIN:
                # 只有平铺 keywords 且词太少：OR 语义过宽，直接丢弃。
                continue
            out.append(trig)
    out.sort(key=lambda t: (t["decision"], str(t.get("id", "?"))))
    return out


def hit(hay, kw):
    """ASCII 关键词要求词边界，否则 'BIS' 会命中 'Guinea-Bissau'、
    'core' 会命中 'CoreWeave'；中日韩关键词没有词边界概念，用子串匹配。
    ASCII 词尾允许可选复数 s（export control → export controls），不放大写。"""
    if all(ord(c) < 128 for c in kw):
        tail = r"s?" if not kw.endswith("s") else ""
        return re.search(r"(?<![a-z0-9])" + re.escape(kw) + tail + r"(?![a-z0-9])",
                         hay) is not None
    return kw in hay


def count_match(t, hay):
    """一条材料是否满足 count 触发器。

    新 schema 的组间 AND 是“同一篇材料内”约束，不是把不同文章的关键词
    拼起来；这样才不会由一篇日本社会新闻加一篇出口管制新闻凑出误报。
    """
    if any(hit(hay, k) for k in t.get("exclude_keywords") or []):
        return False
    groups = t.get("keyword_groups") or []
    if groups:
        return all(any(hit(hay, k) for k in group) for group in groups)
    return any(hit(hay, k) for k in t.get("keywords") or [])


def count_hits(t, items):
    hits = []
    for it in items:
        hay = ((it.get("title") or "") + " " + (it.get("summary") or "")).lower()
        if count_match(t, hay):
            hits.append(it)
    return hits


# ---- LLM 语义复核（paid-ready 第 1 步：告警可信度）----

VERIFY_SYSTEM = (
    "你是一个严谨的事实核查员。你只根据给出的新闻材料判断它是否支持指定的触发条件，"
    "绝不使用材料之外的知识，不猜测。答案必须是纯 JSON。"
)

def _verify_prompt(t, it):
    return (
        "触发条件：{desc}\n"
        "关联问题：{q}\n\n"
        "新闻材料：\n标题：{title}\n摘要：{summary}\n\n"
        "判断这份材料是否真的支持上述触发条件（即：材料报告的事实就是该条件描述的事件本身，"
        "而不是碰巧含相关词的其他新闻）。只输出一个 JSON 对象，格式：\n"
        '{{"verdict": "yes" 或 "no", "reason": "一句话理由", "quote": "材料原文里支撑判断的片段（不超过 120 字，没有就写空串）"}}'
    ).format(desc=(t.get("description") or t.get("id") or "").strip(),
             q=(t.get("question") or "").strip(),
             title=(it.get("title") or "").strip(),
             summary=(it.get("summary") or "").strip())


def parse_verdict(text):
    """把 LLM 的回复解析成 (verdict, reason, quote)。

    宽容解析：先剥 ```json 围栏，再找第一段 {…}；失败返回 None（调用方
    按未复核处理，绝不让一次坏输出把流水线弄崩）。yes/no 只认这两个词，
    其他（含“可能是”）一律视为未定 → 降级规则口径。
    """
    if not text:
        return None
    s = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", s, re.S)
    if m:
        s = m.group(1).strip()
    m = re.search(r"\{.*\}", s, re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except ValueError:
        return None
    if not isinstance(obj, dict):
        return None
    verdict = str(obj.get("verdict", "")).strip().lower()
    if verdict not in ("yes", "no"):
        return None
    reason = str(obj.get("reason", "")).strip()[:200]
    quote = str(obj.get("quote", "")).strip()[:160]
    return verdict, reason, quote


def verify_hit(t, it, timeout=90):
    """对一条粗筛命中做 LLM 语义复核。

    返回 dict：{verdict, reason, quote, ok}。ok=False 表示 LLM 不可用
    或输出不合规格，调用方降级为规则口径（按命中处理，标未复核）。
    任何异常都在这里吃掉——watch 是生产流水线，复核失败不能崩。
    """
    fallback = {"verdict": None, "reason": "", "quote": "", "ok": False}
    try:
        text = llm.chat(_verify_prompt(t, it), system=VERIFY_SYSTEM,
                        timeout=timeout, max_tokens=2000)
    except Exception as e:  # noqa: BLE001 — 网关挂了/超时：降级，不崩
        fallback["reason"] = f"LLM 复核不可用（{type(e).__name__}）"
        return fallback
    parsed = parse_verdict(text)
    if parsed is None:
        fallback["reason"] = "LLM 复核输出不合规格"
        return fallback
    verdict, reason, quote = parsed
    return {"verdict": verdict, "reason": reason, "quote": quote, "ok": True}


def verify_hits(t, hits, timeout=90, max_items=None, total_timeout=None):
    """逐条复核粗筛命中；返回 (保留的 hits, 逐条元数据)。

    元数据 dict 以 item id 为键：{verdict, reason, quote}。
    - verdict == "no"：材料不支持触发条件 → 从告警里剔除。
    - verdict == "yes"：保留，附理由与原文引用。
    - 复核失败（LLM 不可用/超时/输出坏）：该条按规则口径保留，页面上
      标「未复核」——单次网络抖动不能静默吞掉一条真告警。
    - 超过 max_items 条或 total_timeout 秒：剩余条目不再送 LLM，按规则
      口径保留并标「未复核」，避免一次 watch 被 LLM 拖成长任务。
    """
    meta = {}
    kept = []
    deadline = time.monotonic() + total_timeout if total_timeout else None
    reviewed = 0
    for it in hits:
        skip = None
        if max_items is not None and reviewed >= max_items:
            skip = f"超出单轮复核上限 {max_items} 条"
        elif deadline is not None and time.monotonic() >= deadline:
            skip = "超出本轮复核总时限"
        if skip:
            meta[it["id"]] = {"verdict": None, "reason": skip + "，未复核",
                              "quote": "", "ok": False, "skipped": True}
            kept.append(it)
            continue
        call_timeout = timeout
        if deadline is not None:
            call_timeout = max(1, min(timeout, int(deadline - time.monotonic())))
        v = verify_hit(t, it, timeout=call_timeout)
        reviewed += 1
        meta[it["id"]] = v
        if v["ok"] and v["verdict"] == "no":
            continue
        kept.append(it)
    return kept, meta


OPS = {
    ">=": lambda v, t: v >= t,
    ">": lambda v, t: v > t,
    "<=": lambda v, t: v <= t,
    "<": lambda v, t: v < t,
    "==": lambda v, t: v == t,
}


def eval_value_trigger(t):
    """按 market_series 判定一个 value 型触发器。
    返回 (status, detail)：status 为 "fired" / "not-fired" / "no-data" / "stale" / "manual"。"""
    series = t.get("series")
    if not series:
        return "manual", "未绑定 market_series，需人工读数"
    if t.get("measure") == "yoy":
        # 月度物价指数：按同比增速判定（阈值单位是 %）
        try:
            yoy = monthly_yoy(series)
        except Exception as e:  # noqa: BLE001
            return "manual", f"同比增速算不出来：{e}"
        if yoy is None:
            return "no-data", f"{series} 不足 13 个月，算不出同比"
        op, thr = t.get("op", ">="), float(t.get("threshold"))
        try:
            ok = {">=": yoy >= thr, "<=": yoy <= thr, ">": yoy > thr, "<": yoy < thr}[op]
        except KeyError:
            return "manual", f"未知比较符 {op!r}，需人工读数"
        return (("fired" if ok else "not-fired"),
                f"同比 {yoy:.2f}%（{series} {op} {thr:g}%）")
    try:
        threshold = float(t.get("threshold"))
    except (TypeError, ValueError):
        return "manual", "阈值不是数值，需人工读数"
    op = (t.get("op") or ">=").strip()
    if op not in OPS:
        return "manual", f"未知比较符 {op!r}，需人工读数"
    try:
        window = int(t.get("window") or 1)
    except (TypeError, ValueError):
        window = 1
    if window < 1:
        window = 1
    hist = store.market_history(series, limit=window)
    if not hist:
        return "no-data", f"market_series 里没有 {series} 的数据"
    if len(hist) < window:
        return "no-data", f"{series} 只有 {len(hist)} 条观测，需要 {window} 条"
    newest = hist[0][0]
    try:
        age = (datetime.now(timezone.utc).date()
               - datetime.strptime(newest, "%Y-%m-%d").date()).days
    except ValueError:
        return "no-data", f"{series} 最新日期 {newest} 不是合法日期"
    if age > VALUE_STALE_OVERRIDE.get(series, VALUE_STALE_DAYS):
        return "stale", f"{series} 最新数据是 {newest}（{age} 天前），已过期"
    check = OPS[op]
    vals = "、".join(f"{d} {v:g}" for d, v in hist)
    if all(check(v, threshold) for _d, v in hist):
        return ("fired", f"观测值：{vals}（{series} {op} {threshold:g}，连续 {window} 条满足）")
    return "not-fired", f"观测值：{vals}（未满足 {series} {op} {threshold:g}）"


def _event(t, text):
    return {"key": f"{t['decision']}#{t['id']}", "text": text.strip()}


def load_notification_state(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        active = data.get("active")
        if not isinstance(active, list):
            raise ValueError("active is not a list")
        return {"active": [str(k) for k in active]}
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return {"active": []}


def save_notification_state(path, active):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    tmp = path + ".tmp"
    data = {
        "active": sorted(set(active)),
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def send_new_alerts(events, state_path, webhook):
    """只推送新进入活跃状态的告警；发送成功后才推进状态。

    活跃告警从当前轮消失后，状态也随之清除；以后再次触发可以重新通知。
    返回本次实际推送包含的新告警数。
    """
    previous = set(load_notification_state(state_path)["active"])
    current = {e["key"] for e in events}
    fresh = [e for e in events if e["key"] not in previous]
    if fresh:
        text = "geointel 新触发告警\n\n" + "\n\n".join(e["text"] for e in fresh)
        weekly_summary.send_webhook(webhook, text)
    save_notification_state(state_path, current)
    return len(fresh)


def _env_flag(name):
    v = os.environ.get(name, "").strip().lower()
    return v in ("1", "true", "yes", "on")


def _env_number(name, default, cast=int):
    try:
        return cast(os.environ.get(name, "").strip())
    except (TypeError, ValueError):
        return default


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=24)
    ap.add_argument("--decisions-dir", default=os.path.join(HERE, "out", "decisions"))
    ap.add_argument("--questions", default=os.path.join(HERE, "questions.json"),
                    help="问题清单；只加载清单里的活跃 slug（默认 questions.json）")
    ap.add_argument("--no-active-filter", action="store_true",
                    help="不按 questions.json 的活跃 slug 过滤触发器（保留旧行为）")
    ap.add_argument("--out-dir", default=os.path.join(HERE, "out", "alerts"))
    ap.add_argument("--send", action="store_true", help="把新触发的告警推送到飞书")
    ap.add_argument("--webhook", default="", help=f"飞书 Webhook；也可用 {ALERT_WEBHOOK_ENV}")
    ap.add_argument("--state", default=os.path.join(HERE, "data", "alert-state.json"),
                    help="实时通知去重状态（默认在 gitignore 的 data/ 下）")
    ap.add_argument("--llm-verify", action="store_true", default=None,
                    help="关键词粗筛后用 LLM 语义复核（判断材料是否真支持触发条件）；"
                         f"也可用 {LLM_VERIFY_ENV}=1")
    ap.add_argument("--llm-verify-max", type=int, default=None,
                    help=f"单轮 LLM 复核条数上限（默认 {DEFAULT_VERIFY_MAX}）；"
                         f"也可用 {LLM_VERIFY_MAX_ENV}")
    ap.add_argument("--llm-verify-timeout", type=float, default=None,
                    help=f"单轮 LLM 复核总时限秒数（默认 {DEFAULT_VERIFY_TIMEOUT}）；"
                         f"也可用 {LLM_VERIFY_TIMEOUT_ENV}")
    args = ap.parse_args(argv)

    llm_verify = args.llm_verify if args.llm_verify is not None else _env_flag(LLM_VERIFY_ENV)
    verify_max = (args.llm_verify_max if args.llm_verify_max is not None
                  else _env_number(LLM_VERIFY_MAX_ENV, DEFAULT_VERIFY_MAX))
    verify_timeout = (args.llm_verify_timeout if args.llm_verify_timeout is not None
                      else _env_number(LLM_VERIFY_TIMEOUT_ENV, DEFAULT_VERIFY_TIMEOUT, float))
    verify_max = max(0, int(verify_max))
    verify_timeout = max(0.0, float(verify_timeout))

    questions_path = None if args.no_active_filter else args.questions
    active, skipped = _filter_active(_latest_decisions(args.decisions_dir), questions_path)
    if skipped:
        print("skipped inactive slugs: " + ", ".join(skipped))
    triggers = load_triggers(args.decisions_dir, questions_path=questions_path)
    loaded_slugs = {_decision_slug(t["decision"]) for t in triggers}
    scope = "active slugs" if active is not None else "slugs (no active filter)"
    print(f"loaded {len(triggers)} triggers from {len(loaded_slugs)} {scope}")
    if not triggers:
        print("no triggers defined")
        return 0

    items = store.recent(hours=args.hours, limit=800)
    lines = [f"统计窗口：过去 {args.hours} 小时，{len(items)} 条材料。", ""]
    notes = []  # 未触发 / 数据不足的 value 触发器：只打日志，不进告警文件
    fired = manual = 0
    fired_events = []
    # 单轮复核预算对整次 watch 生效（跨触发器共享），避免多个触发器叠加放大成本
    verify_deadline = time.monotonic() + verify_timeout
    verify_left = verify_max
    for t in triggers:
        if t["kind"] == "value":
            status, detail = eval_value_trigger(t)
            if status == "fired":
                fired += 1
                start = len(lines)
                lines.append(f"## [{t['id']}] {t['description']}")
                lines.append(f"- 关联决策：{t['question']}（{t['decision']}）")
                lines.append(f"- {detail}")
                if t["action"]:
                    lines.append(f"- 触发后动作：{t['action']}")
                lines.append("")
                fired_events.append(_event(t, "\n".join(lines[start:])))
            elif status == "manual":
                manual += 1
                lines.append(f"## [{t['id']}] {t['description']}（需人工读数）")
                lines.append(f"- 关联决策：{t['question']}（{t['decision']}）")
                lines.append(f"- 阈值：{t['threshold']}；{detail}")
                if t["action"]:
                    lines.append(f"- 触发后动作：{t['action']}")
                lines.append("")
            else:
                notes.append(f"value [{t['id']}] {status}：{detail}")
            continue

        hits = count_hits(t, items)
        vmeta = {}
        if llm_verify and hits:
            try:
                hits, vmeta = verify_hits(
                    t, hits, max_items=verify_left,
                    total_timeout=max(0.0, verify_deadline - time.monotonic()))
                verify_left -= sum(1 for v in vmeta.values() if not v.get("skipped"))
            except Exception as e:  # noqa: BLE001 — 双保险：复核内部异常也不能崩
                print(f"  LLM 复核异常（降级规则口径）：{e}", file=sys.stderr)
        try:
            need = float(t["threshold"])
        except (TypeError, ValueError):
            need = 1
        if need <= 0:
            need = 1
        if len(hits) >= need:
            fired += 1
            start = len(lines)
            lines.append(f"## [{t['id']}] {t['description']}")
            lines.append(f"- 关联决策：{t['question']}（{t['decision']}）")
            verified_n = sum(1 for it in hits if (vmeta.get(it["id"]) or {}).get("ok"))
            verify_note = f"，LLM 复核确认 {verified_n} 条" if vmeta else ""
            lines.append(f"- 命中 {len(hits)} 条（阈值 {need:g}{verify_note}）")
            if t["action"]:
                lines.append(f"- 触发后动作：{t['action']}")
            for it in hits[:5]:
                link = it.get("link") or ""
                lines.append(f"  - {it['published'][:10]} {it['title']}（{it['source']}）{link}")
                v = vmeta.get(it["id"]) or {}
                if v.get("ok") and (v.get("reason") or v.get("quote")):
                    if v.get("reason"):
                        lines.append(f"    - 复核：{v['reason']}")
                    if v.get("quote"):
                        lines.append(f"    - 原文：{v['quote']}")
                elif vmeta:
                    reason = v.get("reason") or "LLM 不可用，按规则口径保留"
                    lines.append(f"    - 复核：未复核（{reason}）")
            lines.append("")
            fired_events.append(_event(t, "\n".join(lines[start:])))

    wrote = bool(fired or manual)
    path = None
    if wrote:
        os.makedirs(args.out_dir, exist_ok=True)
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        path = os.path.join(args.out_dir, day + ".md")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        print(f"fired {fired}/{len(triggers)} (+{manual} manual-reading) -> {path}")
    else:
        print(f"{len(triggers)} triggers, none fired")
    for n in notes:
        print(f"  {n}")

    rc = 0
    if args.send:
        webhook = args.webhook or os.environ.get(ALERT_WEBHOOK_ENV)
        if not webhook and fired_events:
            print(f"未配置实时告警渠道：请用 --webhook 或设置 {ALERT_WEBHOOK_ENV}。", file=sys.stderr)
            rc = 2
        elif webhook:
            try:
                fresh = send_new_alerts(fired_events, args.state, webhook)
                print(f"实时通知：{fresh} 条新告警，{len(fired_events) - fresh} 条持续告警已去重")
            except Exception as e:  # noqa: BLE001 — 状态未推进，下轮会重试
                print(f"实时通知失败：{e}", file=sys.stderr)
                rc = 1
    if wrote:
        render.build()
    return rc


if __name__ == "__main__":
    sys.exit(main())
