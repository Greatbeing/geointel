#!/usr/bin/env python3
"""macro_journal.py — 周度判断记分卡的可结算台账（evaluated research）。

周报「本期论点」里有一张判断记分卡：每条 J 编号 = 一句话判断 + 置信度（概率）+
期限 + 证伪阈值 + 结算命题（如 `USDJPY <= 158 @2027-03-20`）。
本模块把这些行从报告 Markdown 里解析出来，按结算命题用 market_series 自动结算，
算命中率与 Brier —— 周报的判断从此可打分、可复盘，而不是说完就散。

用法：
  python3 macro_journal.py --sync      # 解析全部周报记分卡入账 + 结算到期条目
  python3 macro_journal.py --summary   # 只读摘要
  python3 macro_journal.py --feedback  # 校准反馈文本（供周报 prompt 用）
"""
import argparse
import glob
import json
import os
import re
import sys
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
WEEKLY_DIR = os.path.join(HERE, "out", "macro-weekly")
JOURNAL_PATH = os.path.join(HERE, "out", "macro", "journal.json")
STALE_DAYS = 7
# 月频/周频序列的观测间隔与发布滞后：回看窗口按 freq 放宽，否则到期必判 unresolvable
STALE_DAYS_BY_FREQ = {"M": 62, "W": 21}
CONF_MAP = {"高": 75.0, "中": 55.0, "低": 35.0}

sys.path.insert(0, HERE)
import forecast as _forecast  # noqa: E402
import log  # noqa: E402


# ---------------------------------------------------------------- 解析
def _known_series():
    try:
        import market_collect
        return set(market_collect.SERIES) | set(market_collect.REGIONAL_FX)
    except Exception as exc:  # noqa: BLE001
        log.warn("macro_journal.known_series_failed", error=str(exc))
        return set()


def parse_prob(raw):
    """置信度列 → 0–100 的概率。支持 `70%` / `70` / 高·中·低。"""
    s = (raw or "").strip().strip("`").replace("％", "%")
    if not s:
        return None
    if s in CONF_MAP:
        return CONF_MAP[s]
    m = re.match(r"^([0-9]+(?:\.[0-9]+)?)\s*%?$", s)
    if m:
        v = float(m.group(1))
        if 0 <= v <= 100:
            return v
    return None


_OP_RE = re.compile(r"^([A-Z][A-Z0-9]{1,11})\s*(>=|<=|>|<|≥|≤)\s*(-?\d+(?:\.\d+)?)\s*@?\s*(\d{4}-\d{2}-\d{2})\s*$")
_RANGE_RE = re.compile(
    r"^([A-Z][A-Z0-9]{1,11})\s+(-?\d+(?:\.\d+)?)\s*(?:–|—|-|~|～|至|\.\.)\s*(-?\d+(?:\.\d+)?)\s*@?\s*(\d{4}-\d{2}-\d{2})\s*$")
_OP_NORM = {">=": ">=", "<=": "<=", ">": ">", "<": "<", "≥": ">=", "≤": "<="}


def parse_settle(spec):
    """结算命题 → {series, op, lo, hi, due}；不合格返回 None。

    支持两种写法：
      `USDJPY <= 158 @2027-03-20`     比较式
      `USDCNY 6.60–6.80 @2027-03-20`  区间式
    """
    s = (spec or "").strip().strip("`").strip()
    if not s or s in ("—", "-", "–"):
        return None
    if s.startswith("event:"):
        try:
            import macro_events
            ev = macro_events.parse_event_spec(s)
        except Exception as exc:  # noqa: BLE001
            log.warn("macro_journal.event_parse_failed", error=str(exc))
            return None
        if not ev:
            return None
        return {"series": "", "op": "event", "lo": ev["threshold"], "hi": None,
                "due": ev["due"], "event": ev["key"]}
    known = _known_series()
    m = _OP_RE.match(s)
    if m:
        series, op, val, due = m.group(1), _OP_NORM[m.group(2)], float(m.group(3)), m.group(4)
        if known and series not in known:
            return None
        return {"series": series, "op": op, "lo": val, "hi": None, "due": due}
    m = _RANGE_RE.match(s)
    if m:
        series, lo, hi, due = m.group(1), float(m.group(2)), float(m.group(3)), m.group(4)
        if known and series not in known:
            return None
        if lo > hi:
            lo, hi = hi, lo
        return {"series": series, "op": "range", "lo": lo, "hi": hi, "due": due}
    return None


def _cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _col_map(header):
    """按表头关键字定位列下标（兼容旧 6 列 / 新 7 列 / 英文周报表头）。"""
    idx = {}
    for i, name in enumerate(header):
        n = str(name or "").strip().lower()
        if "编号" in name or n in ("id", "#"):
            idx.setdefault("id", i)
        elif "判断" in name or n.startswith("judgement") or n.startswith("judgment"):
            idx.setdefault("claim", i)
        elif "置信" in name or "概率" in name or "probability" in n or n in ("prob", "prob."):
            idx.setdefault("conf", i)
        elif "期限" in name or "horizon" in n:
            idx.setdefault("horizon", i)
        elif "证伪" in name or "falsifier" in n:
            idx.setdefault("falsify", i)
        elif "结算" in name or "settlement" in n:
            idx.setdefault("spec", i)
        elif "证据" in name or n == "evidence":
            idx.setdefault("evidence", i)
    return idx


# 记分卡可能出现在这些标题下：周报用「本期论点」，季报用「季度判断」。
SCORECARD_TITLES = ("本期论点", "季度判断", "判断记分卡", "This week's thesis",
                     "Judgement scorecard", "Quarterly judgements", "Quarterly judgments")


def parse_scorecard(md, titles=SCORECARD_TITLES):
    """从报告 md 的记分卡块（周报「本期论点」/ 季报「季度判断」）解析 J/Q 行。

    找不到返回 []。
    """
    out = []
    for block in re.split(r"(?m)^## ", md or ""):
        if not block.startswith(tuple(titles)):
            continue
        table = [ln.strip() for ln in block.splitlines() if ln.strip().startswith("|")]
        if len(table) < 2:
            continue
        header = _cells(table[0])
        cols = _col_map(header)
        if "id" not in cols:
            continue
        for line in table[1:]:
            if re.match(r"^[\s|:\-–—]+$", line):
                continue
            cells = _cells(line)
            if not cells or not re.match(r"^[JQ]\d+$", cells[cols["id"]]):
                continue
            def get(name):
                i = cols.get(name)
                return cells[i] if i is not None and i < len(cells) else ""
            out.append({
                "id": cells[cols["id"]],
                "claim": get("claim"),
                "conf_raw": get("conf"),
                "prob": parse_prob(get("conf")),
                "horizon": get("horizon"),
                "falsify": get("falsify"),
                "spec": get("spec"),
                "evidence": get("evidence"),
            })
        break
    return out


def _report_md_files(weekly_dir=WEEKLY_DIR):
    return sorted(glob.glob(os.path.join(weekly_dir, "*.md")))


def build_entries(weekly_dir=WEEKLY_DIR):
    """扫描全部周报 md → 记分卡条目（未结算）。"""
    entries = []
    for path in _report_md_files(weekly_dir):
        report = os.path.basename(path)[:-3]
        try:
            with open(path, encoding="utf-8") as f:
                md = f.read()
        except OSError as exc:
            log.warn("macro_journal.report_unreadable", path=path, error=str(exc))
            continue
        try:
            report_date = date.fromisoformat(report)
        except ValueError:
            log.debug("macro_journal.bad_report_date", report=report)
            continue
        for row in parse_scorecard(md):
            settle = parse_settle(row.get("spec"))
            if settle is not None:
                try:
                    due = date.fromisoformat(settle["due"])
                except ValueError:
                    log.debug("macro_journal.bad_due", due=settle.get("due"))
                    settle = None
                else:
                    if due <= report_date:
                        settle = None
            e = {"report": report, "id": row["id"], "claim": row["claim"],
                 "conf_raw": row["conf_raw"], "prob": row["prob"],
                 "horizon": row["horizon"], "falsify": row["falsify"],
                 "spec": row["spec"], "evidence": row["evidence"],
                 "series": settle["series"] if settle else "",
                 "op": settle["op"] if settle else "", "lo": settle["lo"] if settle else None,
                 "hi": settle["hi"] if settle else None, "due": settle["due"] if settle else "",
                 "event": (settle or {}).get("event") or "",
                 "status": "open" if settle else "unspecified"}
            entries.append(e)
    return entries


# ---------------------------------------------------------------- 台账 IO
def load_journal(path=JOURNAL_PATH):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except OSError as exc:
        log.debug("macro_journal.journal_unreadable", path=path, error=str(exc))
        return []
    except ValueError as exc:
        log.warn("macro_journal.journal_corrupt", error=str(exc))
        return []


def save_journal(entries, path=JOURNAL_PATH):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# ---------------------------------------------------------------- 结算
def _cmp(op, value, lo, hi):
    if op == "range":
        return lo <= value <= hi
    return {">=": value >= lo, "<=": value <= lo,
            ">": value > lo, "<": value < lo}.get(op, False)


def _stale_days(series):
    """按序列频率取回看窗口；日频/未知序列用默认 STALE_DAYS。"""
    try:
        import market_collect
        freq = (market_collect.SERIES.get(series) or {}).get("freq")
    except Exception:  # noqa: BLE001 — 行情元数据缺失不影响结算
        freq = None
    return STALE_DAYS_BY_FREQ.get(freq, STALE_DAYS)


def _settle_one(e, hist, today):
    """到期就结算；返回更新 dict 或 None（未到期）。"""
    try:
        due = date.fromisoformat(e["due"])
        p = float(e["prob"]) / 100.0
    except (TypeError, ValueError, KeyError) as exc:
        log.debug("macro_journal.bad_entry", error=str(exc))
        return None
    if today < due:
        return None
    if e.get("op") == "event":
        try:
            import macro_events
            spec = e.get("spec") or ("event:%s@%s" % (e.get("event"), e["due"]))
            res = macro_events.resolve(spec, hist or [], today=today)
        except Exception as exc:  # noqa: BLE001
            log.warn("macro_journal.event_settle_failed", error=str(exc))
            return None
        if res is None:
            return None
        occurred = res.get("occurred")
        return dict(e, status=res["status"], occurred=occurred,
                    observed=None, observed_date=None,
                    brier=(round((p - (1.0 if occurred else 0.0)) ** 2, 4)
                           if occurred is not None else None),
                    evidence=res.get("evidence"), reason=res.get("reason"),
                    settled_at=date.today().isoformat())
    stale_days = _stale_days(e.get("series") or "")
    obs = _forecast.observation(hist, due, stale_days=stale_days)
    if obs is None:
        if (today - due).days <= stale_days:
            return None
        return dict(e, status="unresolvable", occurred=None, observed=None,
                    observed_date=None, brier=None,
                    settled_at=date.today().isoformat())
    occurred = _cmp(e["op"], obs[1], e.get("lo"), e.get("hi"))
    return dict(e, status="resolved", occurred=bool(occurred), observed=obs[1],
                observed_date=obs[0].isoformat(),
                brier=round((p - (1.0 if occurred else 0.0)) ** 2, 4),
                settled_at=date.today().isoformat())


def sync(weekly_dir=WEEKLY_DIR, journal_path=JOURNAL_PATH, today=None, history_fn=None):
    """入账新周报记分卡 + 结算到期条目。返回 dict(added, settled, total)。"""
    today = today or date.today()
    if history_fn is None:
        import store
        history_fn = lambda s: store.market_history(s, limit=400)  # noqa: E731
    old = {(e.get("report"), e.get("id")): e for e in load_journal(journal_path)}
    entries = build_entries(weekly_dir)
    merged, added, settled = [], 0, 0
    cache = {}
    news_cache = {}
    for e in entries:
        prev = old.get((e["report"], e["id"]))
        if prev and prev.get("spec") == e.get("spec") and prev.get("status") in (
                "resolved", "unresolvable"):
            e.update({k: prev.get(k) for k in ("status", "occurred", "observed",
                                                 "observed_date", "brier", "settled_at",
                                                 "evidence", "reason")})
        elif prev is None:
            added += 1
        if e["status"] == "open" and e.get("op") == "event":
            key = (e.get("event"), e.get("report"), e.get("due"))
            if key not in news_cache:
                try:
                    import macro_events
                    import store
                    news_cache[key] = macro_events.window_items(
                        store, e["due"], not_before=e.get("report"))
                except Exception as exc:  # noqa: BLE001 — 新闻源坏了，下轮再试
                    log.warn("macro_journal.event_window_failed", event=e.get("event"),
                             error=str(exc))
                    news_cache[key] = None
            items = news_cache[key]
            if items is not None:
                out = _settle_one(e, items, today)
                if out is not None:
                    e = out
                    if e["status"] == "resolved":
                        settled += 1
            merged.append(e)
            continue
        if e["status"] == "open" and e.get("series"):
            s = e["series"]
            if s not in cache:
                try:
                    cache[s] = history_fn(s)
                except Exception as exc:  # noqa: BLE001 — 行情源坏了，下轮再试
                    log.warn("macro_journal.history_failed", series=s, error=str(exc))
                    cache[s] = None
            hist = cache[s]
            if hist is not None:
                out = _settle_one(e, hist, today)
                if out is not None:
                    e = out
                    if e["status"] == "resolved":
                        settled += 1
        merged.append(e)
    save_journal(merged, journal_path)
    return {"added": added, "settled": settled, "total": len(merged)}


def already_true(entries, latest):
    """当前读数是否已让结算命题成立 → [(id, bool|None)]。None = 无读数或未绑定。"""
    out = []
    for e in entries or []:
        if not e.get("series") or e.get("status") != "open":
            continue
        lv = (latest or {}).get(e["series"])
        v = lv.get("value") if isinstance(lv, dict) else None
        if not isinstance(v, (int, float)):
            out.append((e.get("id"), None))
            continue
        out.append((e.get("id"), bool(_cmp(e.get("op"), v, e.get("lo"), e.get("hi")))))
    return out


def verdict(entries, latest):
    """判断卡的「信息量」体检：已成立条数 / 方向分布。

    - satisfied == total 且 total ≥ 2：全部押「现状持续」，几乎不含新信息；
    - dirs 只有一种比较方向：没有对冲判断，卡片的可证伪性偏弱。
    """
    res = already_true(entries, latest)
    known = [x for x in res if x[1] is not None]
    dirs = {e.get("op") for e in (entries or [])
            if e.get("status") == "open" and e.get("op")}
    return {"total": len(known),
            "satisfied": sum(1 for _i, v in known if v),
            "dirs": sorted(d for d in dirs if d),
            "all_satisfied": bool(known) and all(v for _i, v in known),
            "monotone": len(dirs) == 1}


_NEG_RE = re.compile(r"(?:不|未|没有|不会|难以|无)(?:再)?(?:降息|加息|降准|上调|下调|发生|出现|落地|推出|通过|加息|降息)")
_POS_EVENT_RE = re.compile(r"^(?:BOJ_HIKE|BOJ_HOLD|FED_CUT|FED_HIKE|PBOC_CUT|ECB_CUT|"
                           r"US_CPI_CORE_ABOVE|CN_GDP_BELOW|US_TARIFF_CN|TW_STRAIT_TENSION)$")


def polarity_issues(entries):
    """判断文字与结算命题的方向是否一致 → [说明]。

    实测踩到：判断写「美联储一个季度内不降息」，结算命题却写成 `event:FED_CUT`。
    命题成立（真的降息了）时，判断反而被证伪——Brier 会**反向计分**，
    这是比没有结算更糟的错：它给出的是一个系统性地错的战绩。
    """
    out = []
    for e in entries or []:
        if e.get("op") != "event":
            continue
        claim = e.get("claim") or ""
        ev = (e.get("event") or "").upper()
        if not _POS_EVENT_RE.match(ev):
            continue
        if _NEG_RE.search(claim):
            out.append("%s：判断写「%s」（否定式），结算命题却是肯定式的 `event:%s`，"
                       "方向相反会反向计分" % (e.get("id"), claim[:36], ev))
    return out


# ---------------------------------------------------------------- 摘要
def summary(entries=None, path=JOURNAL_PATH):
    entries = load_journal(path) if entries is None else entries
    ok = [e for e in entries if e.get("status") == "resolved"]
    n = len(ok)
    hits = sum(1 for e in ok if e.get("occurred"))
    return {
        "total": len(entries), "resolved": n, "hits": hits,
        "open": sum(1 for e in entries if e.get("status") == "open"),
        "unspecified": sum(1 for e in entries if e.get("status") == "unspecified"),
        "hit_rate": round(100.0 * hits / n, 1) if n else None,
        "mean_brier": round(sum(e["brier"] for e in ok) / n, 4) if n else None,
        "skill_vs_coin": round(1.0 - (sum(e["brier"] for e in ok) / n) / 0.25, 3) if n else None,
    }


def card_feedback(entries=None, latest=None):
    """本期判断卡的信息量提示（供下一期 prompt）：全部押现状 / 方向单一都要提醒。"""
    entries = load_journal() if entries is None else entries
    if not entries:
        return ""
    if latest is None:
        try:
            import store
            latest = store.latest_market()
        except Exception as exc:  # noqa: BLE001
            log.warn("macro_journal.latest_failed", error=str(exc))
            latest = {}
    v = verdict(entries, latest)
    if not v["total"]:
        return ""
    lines = []
    if v["all_satisfied"] and v["total"] >= 2:
        lines.append("【上一期判断卡的体检】%d 条结算命题在当前读数下**全部已经成立**——"
                     "等于只押「现状延续」，几乎不含新信息。" % v["total"])
    if v["monotone"] and v["total"] >= 2:
        lines.append("上一期 %d 条判断的比较方向全是 `%s`，没有对冲。"
                     % (v["total"], v["dirs"][0]))
    if not lines:
        return ""
    lines.append("本期请至少有一条判断押「变化」而不是「延续」（阈值设在当前读数之外，"
                 "并说明在什么情况下会成立），并让比较方向不要全部相同——"
                 "判断卡的价值来自可被证伪的分歧，不是复述现状。")
    return "\n".join(lines)


def prompt_feedback(entries=None, min_n=3):
    """把已结算的校准偏差写成一段提示，供下一期周报 prompt 用。样本不足返回 ""。"""
    s = summary(entries)
    if s["resolved"] < min_n:
        return ""
    lines = ["【你过去判断的校准记录】已自动结算 %d 条 J 判断，命中 %d 条（%.0f%%），平均 Brier %.3f（0.25 相当于抛硬币）。"
             % (s["resolved"], s["hits"], s["hit_rate"] or 0, s["mean_brier"] or 0)]
    ok = [e for e in (load_journal() if entries is None else entries)
          if e.get("status") == "resolved"]
    for lo, hi, tag in ((70, 101, "≥70%"), (50, 70, "50–70%"), (0, 50, "<50%")):
        b = [e for e in ok if lo <= float(e.get("prob") or 0) < hi]
        if b:
            hr = 100.0 * sum(1 for e in b if e.get("occurred")) / len(b)
            mp = sum(float(e["prob"]) for e in b) / len(b)
            lines.append("- 给 %s 的 %d 条，平均给 %.0f%%，实际命中 %.0f%%" % (tag, len(b), mp, hr))
    lines.append("据此调整本期置信度：实际命中的低于所给概率就下调，反之维持或上调。")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="周度判断记分卡台账：解析 / 结算 / 摘要")
    ap.add_argument("--sync", action="store_true")
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--feedback", action="store_true")
    a = ap.parse_args(argv)
    if a.sync:
        r = sync()
        print("journal: added %(added)d, settled %(settled)d, total %(total)d" % r)
    if a.summary or not a.sync:
        print(json.dumps(summary(), ensure_ascii=False, indent=1))
    if a.feedback:
        print(prompt_feedback() or "（样本不足）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
