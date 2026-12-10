#!/usr/bin/env python3
"""digest.py — 每日简报。

流程：取过去 N 小时条目 → 去重 → 按权重/时效排序并保证分类覆盖 →
把材料交给 magpie（group/daily，LongCat 首选）→ 生成中文简报 → 写盘 → 重建站点。

用法：
  digest.py [--hours 24] [--max-items 70] [--out-dir out/digest]
"""
import argparse
import json
import os
import re
import sys
import urllib.parse
from datetime import datetime, timezone

import llm
import market_collect
import render
import store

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
"""


_TRACKING_PARAMS = ("utm_", "fbclid", "gclid", "ref=", "cmpid", "ocid")
_WORD_RE = re.compile(r"[a-z0-9]+")


def _canon_url(url):
    """规范化 URL 用于判重：去跟踪参数、去尾斜杠、小写域名。解析失败返回原串小写。"""
    if not url:
        return ""
    try:
        parts = urllib.parse.urlsplit(url.strip())
    except Exception:  # noqa: BLE001
        return url.strip().lower()
    query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query)
             if not any(k.lower().startswith(t) or k.lower() == t for t in _TRACKING_PARAMS)]
    return urllib.parse.urlunsplit((parts.scheme.lower(), parts.netloc.lower(),
                                     parts.path.rstrip("/") or "/",
                                     urllib.parse.urlencode(query), ""))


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

    raw = store.recent(hours=args.hours, limit=600)
    if not raw:
        print("no items in window; run collect first", file=sys.stderr)
        return 2
    items = pick(dedupe(raw), args.max_items)

    stats = store.stats()
    print(f"digest: {len(raw)} raw -> {len(items)} selected "
          f"(db total {stats['total']}, last24h {stats['last_24h']})", flush=True)

    prompt = TEMPLATE.format(hours=args.hours, n=len(items), material=material(items))
    body = llm.chat(prompt, system=SYSTEM, timeout=420, max_tokens=16000)

    # Week 2：简报顶部贴核心利率/汇率仪表条。数据超过 3 天没更新就先补抓一轮
    # （best-effort，抓不到也不阻断简报；仪表条按自己的 3 天窗口决定显示或写“暂无更新”）。
    market_collect.ensure_fresh(max_age_days=3)
    strip = market_collect.dashboard_strip()

    now = datetime.now(timezone.utc)
    day = now.strftime("%Y-%m-%d")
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
    body_text = body.strip()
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
    }
    with open(os.path.join(args.out_dir, f"{day}.json"), "w", encoding="utf-8") as _f:
        json.dump(meta, _f,
                  ensure_ascii=False, indent=1)
    print(f"written: {path}", flush=True)
    render.build()
    return 0


if __name__ == "__main__":
    sys.exit(main())
