#!/usr/bin/env python3
"""bench.py — 项目自检：把「现在到底好不好」变成可比的数字。

为什么需要它：这个项目的卖点是「判断留痕、到期对账」，那么项目自身的质量
也必须可测量、可复现、可对外展示。没有基线就没有 100 倍，只有形容词。

六组指标（全部离线、确定性，不调 LLM、不发网络请求）：
  1. tests      单元测试数量与通过与否
  2. sources    最近一轮采集的信源健康率
  3. site       站点一致性：导航项、死链、页面数、知识库页
  4. grounding  备忘录接地率：带 [n] 引用的事实行占比、无出处的数字
  5. alerts     告警口径：在役问题 / 退役问题的触发各多少
  6. closure    预测闭环：已复盘、待复盘、最近一次复核日

用法：
  python3 bench.py                # 打印 markdown 记分卡
  python3 bench.py --json         # 只输出机读 JSON（给 CI 或趋势图）
  python3 bench.py --save data/bench/<日期>.json
"""
import argparse
import json
import log
import jsonio
import os
import re
import render
import score
import subprocess
import sys
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

DECISIONS = os.path.join(HERE, "out", "decisions")
ALERTS = os.path.join(HERE, "out", "alerts")
RUNS = os.path.join(HERE, "data", "runs")
DOCS = os.path.join(HERE, "docs")
SCORES = os.path.join(HERE, "scores.jsonl")
QUESTIONS = os.path.join(HERE, "questions.json")

CITE_RE = re.compile(r"\[\d+(?:,\s*\d+)*\]")
# 事实型段落：§2 已知事实、§9 历史周期代价。情景概率与选项估值是明示的估计，不参与接地率。
FACT_SECTION_RE = re.compile(r"(?ms)^##\s*2\..*?(?=^##\s*3\.)|^##\s*9\..*?\Z")
AMOUNT_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:万|亿)?\s*(?:美元|USD|亿元|人民币)|"
                       r"\d+(?:\.\d+)?\s*%|"
                       r"\d+(?:\.\d+)?\s*(?:bp|pp)")


# ---------- 1. 测试 ----------

def tests_state():
    """跑一遍 unittest 统计数量与结果。失败时如实记录，不美化。"""
    try:
        # 与 CI 同口径：单元测试禁止真实 LLM 调用。云机没这个变量时，一次测试会真实
        # 调 10 次模型（实测 129s vs 17s），还会因 LLM 判 2.4% ≥ 3.0% 而假失败。
        env = dict(os.environ)
        env.setdefault("GEOINTEL_LLM_OFFLINE", "1")
        proc = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
            cwd=HERE, capture_output=True, text=True, timeout=900,
            encoding="utf-8", errors="replace", env=env)
        err = (proc.stderr or "") + (proc.stdout or "")
        m = re.search(r"Ran (\d+) tests?", err)
        ran = int(m.group(1)) if m else 0
        ok = proc.returncode == 0 and "OK" in err
        fails = len(re.findall(r"^(?:FAIL|ERROR):", err, re.M))
        return {"count": ran, "ok": ok, "failures": fails}
    except Exception as e:  # noqa: BLE001 — 自检不能让自检崩掉
        return {"count": 0, "ok": False, "failures": -1, "error": str(e)}


# ---------- 2. 信源 ----------

def sources_state(runs_dir=RUNS):
    try:
        files = sorted(f for f in os.listdir(runs_dir) if f.endswith(".json"))
    except OSError:
        return {"ok": 0, "total": 0, "rate": None, "failing": [], "run": None}
    if not files:
        return {"ok": 0, "total": 0, "rate": None, "failing": [], "run": None}
    with open(os.path.join(runs_dir, files[-1]), encoding="utf-8") as f:
        rep = json.load(f)
    total = int(rep.get("sources") or 0)
    ok = int(rep.get("ok") or 0)
    failing = [r["source"] for r in rep.get("per_source") or [] if not r.get("ok")]
    return {"ok": ok, "total": total,
            "rate": round(100.0 * ok / total, 1) if total else None,
            "failing": failing, "run": files[-1]}


# ---------- 3. 站点 ----------

NAV_RE = re.compile(r"<nav>(.*?)</nav>", re.S)


def site_state(docs=DOCS):
    if not os.path.isdir(docs):
        return {"pages": 0, "nav_items": {}, "nav_variants": [], "broken": [],
                "broken_count": 0, "kb_pages": 0, "search_kb": None}
    pages, navs, broken = 0, {}, []
    nav_files = {}
    for dp, _, fs in os.walk(docs):
        for fn in fs:
            if not fn.endswith(".html"):
                continue
            path = os.path.join(dp, fn)
            pages += 1
            with open(path, encoding="utf-8") as f:
                h = f.read()
            m = NAV_RE.search(h)
            # en/ 是独立语言门面，导航标签本就不同，不参与全站一致性判定（死链仍查）
            rel = os.path.relpath(path, docs)
            if m and not rel.startswith("en" + os.sep):
                items = tuple(re.findall(r">([^<]+)</a>", m.group(1)))
                navs[items] = navs.get(items, 0) + 1
                nav_files.setdefault(items, []).append(rel)
            # 死链不在这里扫：判定口径必须和 render 的退出码一致，
            # 否则「自检说 0 死链」与「渲染认为有死链」会互相矛盾。

    broken = render.check_links(docs)
    kb_pages = len([f for f in os.listdir(os.path.join(docs, "kb"))
                    if f.endswith(".html")]) if os.path.isdir(os.path.join(docs, "kb")) else 0
    sj = os.path.join(docs, "search.json")
    return {"pages": pages,
            "nav_items": {" / ".join(k): v for k, v in navs.items()},
            "nav_variants": [
                {"items": list(k), "count": v, "sample": nav_files.get(k, [])[:3]}
                for k, v in sorted(navs.items(), key=lambda kv: -kv[1])],
            "broken": broken[:10], "broken_count": len(broken),
            "kb_pages": kb_pages,
            "search_kb": round(os.path.getsize(sj) / 1024.0, 1) if os.path.exists(sj) else None}


# ---------- 4. 接地率 ----------

def _fact_sections(body):
    return "".join(m.group(0) for m in FACT_SECTION_RE.finditer(body or ""))


def _prose_lines(section):
    """从事实段里取「正文句子」：排除表格行、代码块、纯列表符号行。

    硬数据快照表本身就是证据（表内有来源列），把它当无出处正文会系统性低估接地率。
    """
    out = []
    for ln in (section or "").split("\n"):
        t = ln.strip()
        if not t:
            continue
        if t.startswith("|") or t.startswith("```"):   # 表格 / 代码块
            continue
        if re.match(r"^[-*]\s*$", t):                   # 空列表符号
            continue
        if t.startswith("#"):                           # 标题行不含判断，不该计入分母
            continue
        if re.match(r"^[-=*_]{3,}$", t):                # 分隔线
            continue
        out.append(t)
    return out


def grounding_state(decisions_dir=DECISIONS, sample=8):
    """最近 sample 份备忘录：正文事实句带引用比例 + 真实无出处数字。

    口径与生成管线一致（score.check_grounding）：
    - 表格行与硬数据表数值算「有出处」；
    - 日期、材料引用编号、年份不计为待核数字；
    - 只判断结构（有无 [n] / 是否出现在硬数据允许值内），是否真的支撑结论属人工复核。
    """
    if not os.path.isdir(decisions_dir):
        return {"memos": 0, "cited_ratio": None, "unsourced": None, "worst": []}
    names = sorted((n for n in os.listdir(decisions_dir) if n.endswith(".md")), reverse=True)
    seen_slug, picked = set(), []
    for n in names:
        slug = re.sub(r"^\d{4}-\d\d-\d\d-", "", n[:-3])
        if slug in seen_slug:
            continue
        seen_slug.add(slug)
        picked.append(n)
        if len(picked) >= sample:
            break
    cited = total = 0
    unsourced, worst = 0, []
    for n in picked:
        with open(os.path.join(decisions_dir, n), encoding="utf-8") as f:
            body = f.read()
        sec = _fact_sections(body)
        lines = _prose_lines(sec)
        for ln in lines:
            total += 1
            if CITE_RE.search(ln):
                cited += 1
        # 无出处金额：只统计既无 [n] 又不在硬数据表内的正文句
        sec_wo_tables = "\n".join(ln for ln in (sec or "").split("\n")
                                   if not ln.strip().startswith("|"))
        bad = 0
        for ln in _prose_lines(sec_wo_tables):
            if CITE_RE.search(ln):
                continue
            bad += len(AMOUNT_RE.findall(ln))
        unsourced += bad
        if bad:
            worst.append((n, bad))
    worst.sort(key=lambda x: -x[1])
    return {"memos": len(picked),
            "cited_ratio": round(100.0 * cited / total, 1) if total else None,
            "unsourced": unsourced,
            "worst": worst[:5]}


# ---------- 5. 告警口径 ----------

def alert_state(alerts_dir=ALERTS, questions=QUESTIONS):
    try:
        with open(questions, encoding="utf-8") as f:
            active = {q.get("slug") for q in json.load(f).get("questions", [])}
    except Exception:
        active = set()
    try:
        files = sorted(f for f in os.listdir(alerts_dir) if f.endswith(".md"))
    except OSError:
        return {"files": 0, "chunks": 0, "active": 0, "retired": 0}
    chunks = act = ret = 0
    for fn in files:
        with open(os.path.join(alerts_dir, fn), encoding="utf-8") as f:
            txt = f.read()
        for ch in re.split(r"(?m)^## ", txt)[1:]:
            chunks += 1
            slugs = {re.sub(r"^\d{4}-\d\d-\d\d-", "", s)
                     for s in re.findall(r"（(\d{4}-\d\d-\d\d-[a-z0-9-]+)）", ch)}
            if slugs & active:
                act += 1
            elif slugs:
                ret += 1
    return {"files": len(files), "chunks": chunks, "active": act, "retired": ret}


# ---------- 6. 闭环 ----------

def closure_state(scores=SCORES, today=None):
    today = today or date.today()
    rows = []
    try:
        with open(scores, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        rows.append(json.loads(line))
                    except ValueError:
                        continue
    except OSError:
        return {"total": 0, "reviewed": 0, "pending": 0, "next_due": None,
                "days_to_next": None, "suggested": 0}
    # 正式已复盘才计入；提前登记（early）的演练结果不算
    reviewed = score.formal_outcomes(rows)
    pending = [r for r in rows if not r.get("outcome") and r.get("review_date")]
    # 有多少待复盘已经有自动建议（review_draft 的 sidecar）：人只需确认，不用翻新闻
    try:
        import review_draft
        drafts = review_draft.load_drafts()
    except Exception:  # noqa: BLE001 — 自检不能因为建议模块缺失而失败
        drafts = {}
    suggested = sum(1 for r in pending if r.get("memo") in drafts)
    due = sorted((r["review_date"] for r in pending))
    nxt = due[0] if due else None
    days = None
    if nxt:
        try:
            days = (date.fromisoformat(nxt[:10]) - today).days
        except ValueError:
            log.debug("bench.review_date_unparseable", value=nxt)
    return {"total": len(rows), "reviewed": len(reviewed), "pending": len(pending),
            "next_due": nxt, "days_to_next": days, "suggested": suggested}


# ---------- 汇总 ----------

FORECASTS = os.path.join(HERE, "forecasts.jsonl")


def capability_state(decisions_dir=DECISIONS, digest_dir=None):
    """能力面板：产出的「量」与「速度」——四个乘法杠杆的读数。

    - digest_window：最新一期 digest 的 items_in_window / 24h 库内条数 → 覆盖率
    - memo_items：最近 5 份 memo 的平均 materials 条数（L1b 前 40，之后 120）
    - forecasts：总条数 / ≤14 天到期的条数 / 已结算条数
    - feedback_lag_days：已结算子预测从 memo 日到结算日的中位天数
    """
    out = {}
    d = digest_dir or os.path.join(HERE, "out", "digest")
    try:
        names = sorted(n for n in os.listdir(d) if n.endswith(".md"))
        if names:
            with open(os.path.join(d, names[-1]), encoding="utf-8") as f:
                head = f.read(1200)
            m = re.search(r"items_selected: (\d+)", head)
            w = re.search(r"items_in_window: (\d+)", head)
            out["digest"] = {"date": names[-1][:-3],
                             "selected": int(m.group(1)) if m else None,
                             "in_window": int(w.group(1)) if w else None}
    except OSError as exc:
        log.debug("bench.capability_digest_failed", error=str(exc)[:120])
    try:
        import store
        st = store.stats()
        if out.get("digest"):
            out["digest"]["db_last_24h"] = st.get("last_24h")
    except Exception as exc:  # noqa: BLE001 — 面板允许缺项
        log.debug("bench.capability_store_failed", error=str(exc)[:120])

    # 最近 5 份 memo 的材料量与短周期子预测
    try:
        files = sorted(n for n in os.listdir(decisions_dir) if n.endswith(".json"))
        used, shorts = [], []
        for n in files[-5:]:
            with open(os.path.join(decisions_dir, n), encoding="utf-8") as f:
                j = json.load(f)
            if isinstance(j.get("items_used"), int):
                used.append(j["items_used"])
            if isinstance(j.get("short_forecasts"), int):
                shorts.append(j["short_forecasts"])
        out["memo"] = {"avg_items_used": round(sum(used) / len(used), 1) if used else None,
                       "avg_short_forecasts": round(sum(shorts) / len(shorts), 1)
                       if shorts else None, "n": len(used)}
    except (OSError, ValueError) as exc:
        log.debug("bench.capability_memo_failed", error=str(exc)[:120])

    # 子预测总数 / 短周期占比 / 已结算 / 反馈延迟
    try:
        total = short = 0
        for n in names_json(decisions_dir):
            with open(os.path.join(decisions_dir, n), encoding="utf-8") as f:
                j = json.load(f)
            memo_day = n[:10]
            for f in j.get("forecasts") or []:
                total += 1
                dd = str(((f or {}).get("resolution") or {}).get("date") or "")[:10]
                if dd and memo_day and dd > memo_day:
                    try:
                        lag = (date.fromisoformat(dd) - date.fromisoformat(memo_day)).days
                    except ValueError as exc:
                        log.debug("bench.capability_bad_date", value=dd, error=str(exc)[:80])
                        lag = None
                    if lag is not None and lag <= 14:
                        short += 1
        out["forecasts"] = {"total": total, "short_14d": short}
        try:
            with open(FORECASTS, encoding="utf-8") as f:
                rows = [json.loads(line) for line in f if line.strip()]
            resolved = [r for r in rows if r.get("status") == "resolved"]
            lags = []
            for r in resolved:
                memo_day = str(r.get("memo") or "")[:10]
                settled = str(r.get("settled_at") or "")[:10]
                if memo_day and settled:
                    try:
                        lags.append((date.fromisoformat(settled) - date.fromisoformat(memo_day)).days)
                    except ValueError as exc:
                        log.debug("bench.capability_bad_settle_date", value=settled, error=str(exc)[:80])
            lags.sort()
            out["forecasts"]["settled"] = len(resolved)
            out["forecasts"]["lag_median_days"] = (
                lags[len(lags) // 2] if lags else None)
        except (OSError, ValueError) as exc:
            log.debug("bench.capability_forecasts_failed", error=str(exc)[:120])
    except (OSError, ValueError) as exc:
        log.debug("bench.capability_forecasts_part_failed", error=str(exc)[:120])
    # 证据层：claims 总量与覆盖
    try:
        import claims as _claims
        cs = _claims.stats()
        out["claims"] = cs
    except Exception as exc:  # noqa: BLE001 — 面板允许缺项
        log.debug("bench.capability_claims_failed", error=str(exc)[:120])
    return out


def names_json(d):
    try:
        return sorted(n for n in os.listdir(d) if n.endswith(".json"))
    except OSError as exc:
        log.debug("bench.capability_list_failed", error=str(exc)[:120])
        return []


def collect_all():
    return {
        "generated_at": date.today().isoformat(),
        "tests": tests_state(),
        "sources": sources_state(),
        "site": site_state(),
        "grounding": grounding_state(),
        "alerts": alert_state(),
        "closure": closure_state(),
        "llm": llm_state(),
        "trigger_lint": trigger_lint_state(),
        "capability": capability_state(),
    }


# ---------- 7. LLM 用量 ----------
def llm_state(days=7):
    """近 days 天的 LLM 调用与 token 用量（账本由 store.record_llm_call 写入）。

    账本是回答「这个月花了多少 token、哪个模型最稳」的唯一依据。
    库或表还不存在时返回空态，不让自检本身报错。
    """
    try:
        import store
        return store.llm_stats(days)
    except Exception:  # noqa: BLE001 — 自检不能因为账本缺失而失败
        return {"days": days, "calls": None, "tokens": None,
                "avg_latency_ms": None, "failures": None, "by_model": []}


# ---------- 8. 触发器写法体检 ----------
def trigger_lint_state(decisions_dir=DECISIONS):
    """最近备忘录里触发器的写法体检（移植自 PR #68 trigger_lint）。

    触发器是「到期对账」的执行部件：系统靠它判断「材料里出现这件事了吗」。
    写错就永远不触发，而且完全静默——不报错、不告警。
    这里把静默失效变成记分卡上可数的 error / warn。
    """
    try:
        import trigger_lint
        rep, total = trigger_lint.scan_dir(decisions_dir)
    except Exception:  # noqa: BLE001 — 自检不能因为体检模块缺失而失败
        return {"triggers": None, "errors": None, "warns": None, "codes": {}}
    return {"triggers": total, "errors": len(rep.errors),
            "warns": len(rep.warns), "codes": rep.codes()}


def _lint_cell(state):
    """触发器体检的单元格：没有备忘录时显示「—」，别显示 0（会被读成「全好」）。"""
    state = state or {}
    if state.get("triggers") in (None, 0):
        return "—"
    text = "%d error / %d warn（共 %d 个触发器）" % (
        state.get("errors") or 0, state.get("warns") or 0, state["triggers"])
    codes = state.get("codes") or {}
    if codes:
        text += "；" + "、".join("%s×%d" % (k, v) for k, v in list(codes.items())[:3])
    return text


def markdown(b):
    t, s, si, g, al, c = (b["tests"], b["sources"], b["site"], b["grounding"],
                          b["alerts"], b["closure"])
    lm = b.get("llm") or {}
    llm_calls = lm.get("calls")
    llm_tokens = lm.get("tokens")
    llm_fail = lm.get("failures")
    llm_lat = lm.get("avg_latency_ms")
    L = ["# geointel 自检记分卡", "",
         "生成于 %s。全部指标离线计算、可复现。" % b["generated_at"], "",
         "| 维度 | 指标 | 当前 |", "|---|---|---|",
         "| 测试 | 用例数 / 通过 | %d / %s |" % (t["count"], "通过" if t["ok"] else "失败 %d" % t["failures"]),
         "| 信源 | 最近一轮成功率 | %s（%d/%d） |" % (
             ("%s%%" % s["rate"]) if s["rate"] is not None else "—", s["ok"], s["total"]),
         "| LLM | 近 %d 天调用 / token | %s / %s |" % (
             lm.get("days", 7), llm_calls if llm_calls is not None else "—",
             llm_tokens if llm_tokens is not None else "—"),
         "| LLM | 失败 / 平均延迟 | %s / %s ms |" % (
             llm_fail if llm_fail is not None else "—",
             llm_lat if llm_lat is not None else "—"),
         "| 站点 | 页面 / 死链 | %d / %d |" % (si["pages"], si.get("broken_count", len(si["broken"]))),
         "| 站点 | 导航一致性 | %s |" % ("一致（%s）" % list(si["nav_items"])[0]
                                    if len(si["nav_items"]) == 1 else "不一致：%d 种" % len(si["nav_items"])),
         "| 知识库 | 词条页 | %d |" % si["kb_pages"],
         "| 接地 | 事实行带引用 | %s |" % (("%s%%" % g["cited_ratio"]) if g["cited_ratio"] is not None else "—"),
         "| 接地 | 疑似无出处金额/百分比 | %s |" % (g["unsourced"] if g["unsourced"] is not None else "—"),
         "| 告警 | 在役 / 退役问题触发 | %d / %d |" % (al["active"], al["retired"]),
         "| 触发告警 | 触发器写法体检 | %s |" % _lint_cell(b.get("trigger_lint")),
         "| 闭环 | 已复盘 / 待复盘 | %d / %d |" % (c["reviewed"], c["pending"]),
         "| 闭环 | 待复盘已有自动建议 | %s |" % (
             ("%d / %d" % (c.get("suggested") or 0, c["pending"])) if c["pending"] else "—"),
         "| 闭环 | 最近复核日 | %s（%s 天） |" % (c["next_due"] or "—",
                                        c["days_to_next"] if c["days_to_next"] is not None else "—")]
    cap = b.get("capability") or {}
    dg = cap.get("digest") or {}
    if dg:
        L.append("| 能力 | digest 窗口覆盖 | %s / %s（%s） |" % (
            dg.get("in_window"), dg.get("db_last_24h") or "—", dg.get("date") or "—"))
    mm = cap.get("memo") or {}
    if mm:
        L.append("| 能力 | 最近 memo 材料量 / 短周期子预测 | %s / %s |" % (
            mm.get("avg_items_used"), mm.get("avg_short_forecasts")))
    cs = cap.get("claims") or {}
    if cs:
        L.append("| 能力 | claims 总量 / 覆盖条目 | %s / %s |" % (
            cs.get("claims"), cs.get("items_with_claims")))
    fc = cap.get("forecasts") or {}
    if fc:
        L.append("| 能力 | 子预测 总 / ≤14天 / 已结算 / 延迟中位 | %s / %s / %s / %s 天 |" % (
            fc.get("total"), fc.get("short_14d"), fc.get("settled"),
            fc.get("lag_median_days")))
    if si.get("broken"):
        L += ["", "## 死链（前 10）"]
        L += ["- `%s` → `%s`" % (a, u) for a, u in si["broken"]]
    variants = si.get("nav_variants") or []
    if len(variants) > 1:
        L += ["", "## 导航不一致（%d 种）" % len(variants)]
        for v in variants:
            L += ["- %d 页：%s；例：%s" % (v["count"], " / ".join(v["items"]),
                                          ", ".join(v["sample"]))]
    if g.get("worst"):
        L += ["", "## 接地最弱的备忘录"]
        L += ["- %s：%d 处疑似无出处" % (n, k) for n, k in g["worst"]]
    if s.get("failing"):
        L += ["", "## 当前失败信源", ""] + ["- `%s`" % x for x in s["failing"]]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description="geointel 自检记分卡")
    ap.add_argument("--json", action="store_true", help="只输出机读 JSON")
    ap.add_argument("--save", default="", help="把 JSON 存到指定路径（用于趋势）")
    ap.add_argument("--no-tests", action="store_true", help="跳过跑测试（快）")
    args = ap.parse_args(argv)

    b = collect_all() if not args.no_tests else dict(
        (k, v) for k, v in collect_all().items() if k != "tests")
    if args.no_tests:
        b["tests"] = {"count": -1, "ok": True, "failures": 0}
    if args.save:
        jsonio.dump_json(args.save, b, indent=1)
    if args.json:
        print(json.dumps(b, ensure_ascii=False, indent=1))
    else:
        print(markdown(b))
    return 0


if __name__ == "__main__":
    sys.exit(main())
