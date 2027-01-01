#!/usr/bin/env python3
"""digest.py — 每日简报。

流程：取过去 N 小时条目 → 去重 → 按权重/时效排序并保证分类覆盖 →
把材料交给 magpie（group/daily，LongCat 首选）→ 生成中文简报 → 写盘 → 重建站点。

用法：
  digest.py [--hours 24] [--max-items 70] [--out-dir out/digest]
"""
import argparse
import json
import jsonio
import os
import re
import sys
from datetime import datetime, timezone

import llm
import log
import market_collect
import render
import signals
import store
import taxonomy
import urlnorm

HERE = os.path.dirname(os.path.abspath(__file__))

SYSTEM = (
    "你是一名严谨的情报分析师。你只根据给定材料写作，绝不补充材料之外的事实。"
    "如果材料不足以支撑某个判断，就明确写「材料不足」。不写套话，不写空泛的趋势判断。"
)

TEMPLATE = """下面是过去 {hours} 小时抓取到的 {n} 条材料（编号、来源、时间、标题、摘要、链接）。
请用中文写一份每日简报，严格按以下结构：

## 今日要点
5 条，每条一句话，句末用（来源）标注。

## 区域动态
按 亚太 / 欧洲 / 中东 / 非洲 / 美洲 分组，有材料的组写 2–4 条；没有材料的组写「材料不足」。

## 技术与产业
3–6 条，聚焦半导体、AI、能源、供应链等有实际进展的事件。

## 金融与政策
3–6 条，聚焦央行、监管、贸易政策、资本流动。

## 值得跟踪的信号
3 条。每条写：现象 → 为什么值得跟踪 → 下一步看什么可观测指标（具体到能查的数据或事件）。

硬规则：
- 只使用材料里出现的事实、数字、机构名；不要推断材料没有的因果。
- 每条句末标注（来源，日期）：两者都从对应材料行里照抄，材料行
  已含来源、抓取窗口内的时间与原文链接；不确定就写「据报道」。
- 不要输出材料编号列表，不要复述任务要求。

材料：
{material}

正文写完后，另起一个 json 代码块（```json 围栏）输出结构化信号，不要写进正文里：
```json
{{"signals":[{{"action":"new|continue|close","ledger_id":"…","title":"…","pillar":"…","phenomenon":"…","why":"…","watch":"…","evidence":[1,7],"watch_rule":{{"series":"DGS10","op":">=","value":5.0,"date":"YYYY-MM-DD"}}}}]}}
```
- 与「值得跟踪的信号」3 条一一对应：现象写进 phenomenon，为什么值得跟踪写进 why，下一步看什么可观测指标写进 watch。
- 写「值得跟踪的信号」前先看下方「近 14 天台账信号」段（格式：ledger_id | title | watch）：
  - 台账里已有的主题写 action=continue，ledger_id 填对应 id，title/pillar 沿用台账，phenomenon/why/watch/evidence 用今天的材料更新；
  - 认为该信号已结束或不再成立的写 action=close，ledger_id 填对应 id，why 写关闭理由；
  - 新出现的主题写 action=new，ledger_id 写 null，title/pillar 照常由你定。
- close / continue 只能引用台账里的 id；close 必须给出关闭理由；不要为同一条信号同时输出 continue 和 close。台账段为空时全部用 action=new。
- title 用一句话概括这条信号；pillar 只能取：{pillars}。
- evidence 是材料编号数组（至少 1 个），只放真正支撑这条信号的材料。
- watch_rule 选填：只有能对应到下列日频行情序列之一才填，否则省略或写 null；series 只能取：{forecastable}；op 只能取 >= 或 <=；date 为 YYYY-MM-DD。
"""


_TRACKING_PARAMS = urlnorm.TRACKING  # 兼容旧引用；判定逻辑在 urlnorm 里
_WORD_RE = re.compile(r"[a-z0-9]+")
_FENCE_RE = re.compile(r"```([a-zA-Z]*)\s*(.*?)```", re.S)


def _json_spans(text):
    """列出所有顶层括号平衡的 {...}/[...] 区间 [start, end)。

    与 llm._scan_json 同款深度扫描（跳过字符串内的括号），但不在第一个可解析
    的区间停下——裸 JSON 兜底时要逐个尝试，才能越过正文里无关的 JSON 片段。
    """
    spans, n, i = [], len(text), 0
    while i < n:
        if text[i] not in "{[":
            i += 1
            continue
        start, depth, in_str, esc, j = i, 0, False, False, i
        end = None
        while j < n:
            ch = text[j]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            elif ch == '"':
                in_str = True
            elif ch in "{[":
                depth += 1
            elif ch in "}]":
                depth -= 1
                if depth == 0:
                    end = j + 1
                    break
                if depth < 0:
                    break
            j += 1
        if end is None:
            i = start + 1
        else:
            spans.append((start, end))
            i = end
    return spans


def _has_signals(parsed):
    return isinstance(parsed, dict) and "signals" in parsed


def split_signals(body):
    """从模型回复里拆出 signals JSON 块，返回 (去掉 JSON 块后的正文, 解析结果或 None)。

    解析用 llm.extract_json_block；含 "signals" 键的 JSON 块（优先围栏块，
    兜底裸 JSON）从正文里抠掉，md 只留人话；```json 围栏即使解析失败或没有
    闭合也不留在正文里，此时解析结果返回 None，由调用方降级。
    """
    text = body or ""
    data, kept, pos = None, [], 0
    for m in _FENCE_RE.finditer(text):
        parsed = llm.extract_json_block(m.group(2))
        has_signals = _has_signals(parsed)
        if not (has_signals or m.group(1).lower() == "json"):
            continue
        kept.append(text[pos:m.start()])
        pos = m.end()
        if has_signals and data is None:
            data = parsed
    text = "".join(kept) + text[pos:]
    # 未闭合围栏（闭合围栏已在上面的循环里处理完）：剩下的 ``` 只有奇数个时
    # 最后一个才是未闭合的开头。json 围栏或内容能解析成 signals 时从围栏起到
    # 结尾整段抠掉；非 json 的未闭合普通围栏保留。
    fences = list(re.finditer(r"```", text))
    if len(fences) % 2 == 1:
        start = fences[-1].start()
        tail = text[start:]
        m = re.match(r"```([a-zA-Z]*)[ \t]*\r?\n?(.*)\Z", tail, re.S)
        lang = m.group(1).lower() if m else ""
        content = m.group(2) if m else tail[3:]
        parsed = llm.extract_json_block(content)
        if _has_signals(parsed) or lang == "json":
            if _has_signals(parsed) and data is None:
                data = parsed
            text = text[:start]
    # 裸 JSON 兜底：逐个顶层括号区间尝试，抠掉所有含 "signals" 键的对象（首个
    # 作为解析结果），避免正文里先出现别的 JSON 片段时把 signals 垃圾留在 md。
    drop = []
    for start, end in _json_spans(text):
        parsed = llm.extract_json_block(text[start:end])
        if _has_signals(parsed):
            drop.append((start, end))
            if data is None:
                data = parsed
    if drop:
        parts, pos = [], 0
        for start, end in drop:
            parts.append(text[pos:start])
            pos = end
        parts.append(text[pos:])
        text = "".join(parts)
    return text.strip(), data


def _canon_url(url):
    """URL 规范化（实现见 urlnorm.canonical，digest 侧用更激进的参数）。

    与 collect 侧的差异只有一处（刻意的）：这里把空 path 补成 `/`，
    因为 digest 只做单轮内判重；而 collect 那侧要保证条目 id 逐字节稳定。
    """
    return urlnorm.canonical(url, root_path=True)


def _title_key(title):
    return re.sub(r"[^a-z0-9]+", "", (title or "").lower())[:70]


def _title_words(title):
    return {w for w in _WORD_RE.findall((title or "").lower()) if len(w) >= 2}


def dedupe(items):
    """去重：精确标题、规范化 URL、近似标题（Jaccard >= 0.82）三层判重。

    保留输入顺序、首条胜出。近似判重只对词数 >= 4 的标题启用，且只与已保留
    条目逐条比对（条目数至多几百条，双重循环足够便宜）；分词与归一化在进循环
    前预计算，避免内层反复编译正则。
    """
    seen_titles, seen_urls, out = set(), set(), []
    kept_words = []  # 与 out 一一对应的词集（长度 < 4 时为 None，表示不参与近似判重）
    for it in items:
        tkey = _title_key(it.get("title"))
        if tkey and tkey in seen_titles:
            continue
        curl = _canon_url(it.get("link"))
        if curl and curl in seen_urls:
            continue
        words = _title_words(it.get("title"))
        dup = False
        if len(words) >= 4:
            for kw in kept_words:
                if kw is None:
                    continue
                inter = len(words & kw)
                if inter and inter / (len(words) + len(kw) - inter) >= 0.82:
                    dup = True
                    break
        if dup:
            continue
        if tkey:
            seen_titles.add(tkey)
        if curl:
            seen_urls.add(curl)
        kept_words.append(words if len(words) >= 4 else None)
        out.append(it)
    return out


def pick(items, max_items):
    """按 权重 × 时效 排序，同时保证每个分类至少若干条。"""
    now = datetime.now(timezone.utc)

    def score(it):
        try:
            age_h = (now - datetime.strptime(it["published"], "%Y-%m-%dT%H:%M:%SZ")
                     .replace(tzinfo=timezone.utc)).total_seconds() / 3600
        except Exception:
            age_h = 24
        return float(it.get("weight") or 1.0) * (1.0 + max(0.0, 24 - age_h) / 24)

    ranked = sorted(items, key=score, reverse=True)
    chosen, per_cat = [], {}
    for it in ranked:
        cat = it.get("category") or "other"
        if len(chosen) < max_items and per_cat.get(cat, 0) < 14:
            chosen.append(it)
            per_cat[cat] = per_cat.get(cat, 0) + 1
    for it in ranked:
        if len(chosen) >= max_items:
            break
        if it not in chosen:
            chosen.append(it)
    return chosen[:max_items]


_SRC_NAMES = None


def _source_display(sid):
    """信源 id -> 展示名（读 sources.json）。简报里不该出现 gn-fx-rates 这类内部标识。"""
    global _SRC_NAMES
    if _SRC_NAMES is None:
        try:
            with open(os.path.join(HERE, "sources.json"), encoding="utf-8") as f:
                _SRC_NAMES = {s["id"]: s.get("name") or s["id"]
                              for s in json.load(f)["sources"]}
        except Exception:  # noqa: BLE001
            _SRC_NAMES = {}
    return _SRC_NAMES.get(sid or "", sid or "")




_SRC_ZH = None


def source_display_zh(sid):
    """同 _source_display，但优先中文名（name_zh）——页面引用层用。"""
    global _SRC_ZH
    if _SRC_ZH is None:
        try:
            with open(os.path.join(HERE, "sources.json"), encoding="utf-8") as f:
                _SRC_ZH = {s["id"]: s.get("name_zh") or s.get("name") or s["id"]
                           for s in json.load(f)["sources"]}
        except Exception:  # noqa: BLE001
            _SRC_ZH = {}
    return _SRC_ZH.get(sid or "", sid or "")

def material(items):
    lines = []
    for i, it in enumerate(items, 1):
        summary = (it.get("summary") or "")[:220].replace("\n", " ")
        lines.append(f"[{i}] ({_source_display(it['source'])} · {it['published'][:16].replace('T', ' ')}Z) "
                     f"{it['title']} — {summary} | {it['link']}")
    return "\n".join(lines)


def ledger_section(rows):
    """注入 prompt 的「近 14 天台账信号」段：每条只给 id + title + watch。"""
    if not rows:
        return "近 14 天台账信号（status=open）：无。本次所有信号都写 action=new。"
    lines = ["近 14 天台账信号（status=open；格式：ledger_id | title | watch）："]
    for row in rows:
        lines.append(f"- {row.get('id') or ''} | {row.get('title') or ''} | "
                     f"{row.get('watch') or ''}")
    return "\n".join(lines)


def build_prompt(hours, items, ledger_rows=None):
    """TEMPLATE 正文（5 节结构不动）+ 末尾追加台账段；不增加 LLM 调用次数。"""
    prompt = TEMPLATE.format(
        hours=hours, n=len(items), material=material(items),
        pillars="、".join(k for k in taxonomy.PILLARS if k != "offtopic"),
        forecastable="、".join(market_collect.FORECASTABLE))
    return prompt + "\n" + ledger_section(ledger_rows or [])


def latest_run_health():
    """读最近一次 collect 运行报告，返回 (ok, total, failed_list)；无报告返回 None。"""
    runs = os.path.join(HERE, "data", "runs")
    try:
        files = sorted(f for f in os.listdir(runs) if f.endswith(".json"))
    except OSError:
        return None
    if not files:
        return None
    try:
        with open(os.path.join(runs, files[-1]), encoding="utf-8") as f:
            rep = json.load(f)
        return rep.get("ok"), rep.get("sources"), rep.get("failed") or []
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=24)
    ap.add_argument("--max-items", type=int, default=70)
    ap.add_argument("--out-dir", default=os.path.join(HERE, "out", "digest"))
    args = ap.parse_args()

    # limit=None：要整个窗口的候选（pick 会再选 70 条，prompt 大小不变）。
    # 之前 limit=600 按时间倒序截断，实测只盖 15.5h / 漏 349 条。
    raw = store.recent(hours=args.hours, limit=None)
    if not raw:
        print("no items in window; run collect first", file=sys.stderr)
        return 2
    items = pick(dedupe(raw), args.max_items)
    # L3 证据层：把窗口内条目的数字断言抽成 claims（一次提炼，多处复用）。
    # 失败不影响 digest。
    try:
        import claims as _claims
        _n, _ = _claims.extract_items(raw)
        print(f"claims: +{_n}", flush=True)
    except Exception as _exc:  # noqa: BLE001 — 证据层失败不能阻断简报
        log.warn("digest.claims_failed", error=str(_exc)[:160])

    stats = store.stats()
    print(f"digest: {len(raw)} raw -> {len(items)} selected "
          f"(db total {stats['total']}, last24h {stats['last_24h']})", flush=True)

    now = datetime.now(timezone.utc)
    day = now.strftime("%Y-%m-%d")
    ledger_path = os.path.join(os.path.dirname(os.path.abspath(args.out_dir)),
                               "signals", "ledger.json")
    # 跨期信号台账：读不到当空账；注入 prompt 的近 14 天 open 信号（≤12 条）。
    try:
        ledger = signals.load_ledger(ledger_path)
        ledger_rows = signals.recent_open(ledger, day)
    except Exception as _exc:  # noqa: BLE001 — 台账读取失败不能阻断简报
        log.warn("digest.signals_ledger_load_failed", error=str(_exc)[:160])
        ledger, ledger_rows = {"signals": []}, []
    prompt = build_prompt(args.hours, items, ledger_rows)
    body = llm.chat(prompt, system=SYSTEM, timeout=420, max_tokens=16000)

    # 结构化 signals（同一次 LLM 调用里追加的 json 块）。解析/校验失败只降级为
    # signals=[] 并留 warn，md 照常落盘——信号层失败不能阻断简报。
    body_md, raw_signals = split_signals(body)
    sig_list = []
    if raw_signals is None:
        log.warn("digest.signals_missing")
    else:
        try:
            sig_list = signals.normalize_signals(raw_signals, items, ledger=ledger)
        except Exception as _exc:  # noqa: BLE001 — 信号层失败不能阻断简报
            log.warn("digest.signals_failed", error=str(_exc)[:160])
            sig_list = []

    # Week 2：简报顶部贴核心利率/汇率仪表条。数据超过 3 天没更新就先补抓一轮
    # （best-effort，抓不到也不阻断简报；仪表条按自己的 3 天窗口决定显示或写“暂无更新”）。
    market_collect.ensure_fresh(max_age_days=3)
    strip = market_collect.dashboard_strip()

    os.makedirs(args.out_dir, exist_ok=True)
    path = os.path.join(args.out_dir, f"{day}.md")
    health = latest_run_health()
    header = (
        "---\n"
        f"date: {day}\n"
        f"generated_at: {now.strftime('%Y-%m-%dT%H:%M:%SZ')}\n"
        f"items_selected: {len(items)}\n"
        f"items_in_window: {len(raw)}\n"
        f"db_total: {stats['total']}\n"
    )
    if health:
        ok, total, failed = health
        header += f"sources_ok: {ok}/{total}\n"
        if failed:
            header += f"sources_failed: {', '.join(failed)}\n"
    header += "---\n\n"
    body_text = body_md
    if health:
        ok, total, failed = health
        line = f"\n\n---\n源状态：{ok}/{total} 正常"
        if failed:
            line += f"，失败：{', '.join(failed)}"
        body_text += line
    with open(path, "w", encoding="utf-8") as _f:
        _f.write(header + strip + "\n" + body_text + "\n")

    meta = {
        "date": day,
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "items": [{"title": it["title"], "source": it["source"], "link": it["link"],
                   "published": it["published"], "category": it.get("category")}
                  for it in items],
        "signals": sig_list,
    }
    jsonio.dump_json(os.path.join(args.out_dir, f"{day}.json"), meta, indent=1)
    # 跨期信号台账：out/signals/ledger.json（与 out/digest 同级）。
    try:
        ledger = signals.merge_day(ledger, day, sig_list)
        signals.save_ledger(ledger_path, ledger)
    except Exception as _exc:  # noqa: BLE001 — 台账失败不能阻断简报
        log.warn("digest.signals_ledger_failed", error=str(_exc)[:160])
    print(f"written: {path}", flush=True)
    render.build()
    return 0


if __name__ == "__main__":
    sys.exit(main())
