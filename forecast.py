#!/usr/bin/env python3
"""forecast.py — 可自动结算的子预测（P1：缩短反馈闭环）。

情景名是自然语言，到期只能靠人判；子预测是二元命题，绑定市场序列，
到期由系统按 market_series 自动结算，不需要人读新闻。

子预测格式（备忘录 JSON 的 "forecasts" 字段）：
  {"id": "f1", "question": "2027-01-15 前后 10 年美债收益率 ≥ 4.5%",
   "prob": 35,
   "resolution": {"series": "DGS10", "op": ">=", "value": 4.5,
                  "date": "2027-01-15"}}

结算口径：取 resolution.date 当天或之前最近一条观测（最多回看 STALE_DAYS 天），
与阈值比较；没有可用观测 → 记为「无法结算」，不猜、不补值。

用法：
  python3 forecast.py --settle            # 结算所有到期子预测，写 forecasts.jsonl
  python3 forecast.py --summary           # 打印校准摘要（供 decide 注入 prompt）
"""
import argparse
import contextlib
import fcntl
import glob
import json
import os
import sys
import tempfile
from datetime import date, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
DECISIONS_DIR = os.path.join(HERE, "out", "decisions")
LEDGER_PATH = os.path.join(HERE, "forecasts.jsonl")
STALE_DAYS = 7
OPS = {
    ">=": lambda a, b: a >= b, ">": lambda a, b: a > b,
    "<=": lambda a, b: a <= b, "<": lambda a, b: a < b,
}
HORIZONS = (7, 30, 90)
BUCKETS = (0, 20, 40, 60, 80, 101)


def _date(v):
    try:
        return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None


def normalize(f, known_series=None):
    """校验并规范化一条子预测；不合格返回 None（坏数据不拖垮整轮）。"""
    if not isinstance(f, dict):
        return None
    res = f.get("resolution")
    if not isinstance(res, dict):
        return None
    try:
        prob = float(f.get("prob"))
        value = float(res.get("value"))
    except (TypeError, ValueError):
        return None
    if not 0 <= prob <= 100:
        return None
    series = str(res.get("series") or "").strip().upper()
    op = str(res.get("op") or ">=").strip()
    when = _date(res.get("date"))
    if not series or op not in OPS or when is None:
        return None
    if known_series is not None and series not in known_series:
        return None
    return {"id": str(f.get("id") or "?"),
            "question": str(f.get("question") or "").strip(),
            "prob": prob,
            "resolution": {"series": series, "op": op, "value": value,
                           "date": when.isoformat()}}


def observation(history, when, stale_days=STALE_DAYS):
    """history: [(date_str, value)] 任意顺序。取 when 当天或之前最近一条，
    超过 stale_days 天视为没有可用观测。"""
    best = None
    for d, v in history:
        dd = _date(d)
        if dd is None or v is None or dd > when:
            continue
        if best is None or dd > best[0]:
            best = (dd, float(v))
    if best is None or (when - best[0]).days > stale_days:
        return None
    return best


def resolve(f, history, today):
    """返回 None（未到期）或 dict(status, occurred, observed, observed_date, brier)。"""
    res = f["resolution"]
    when = _date(res["date"])
    if today < when:
        return None
    obs = observation(history, when)
    if obs is None:
        # 到期但数据还没发布：给发布滞后留 STALE_DAYS 天余地，之后才判无法结算
        if (today - when).days <= STALE_DAYS:
            return None
        return {"status": "unresolvable", "occurred": None, "observed": None,
                "observed_date": None, "brier": None}
    occurred = OPS[res["op"]](obs[1], res["value"])
    p = f["prob"] / 100.0
    return {"status": "resolved", "occurred": occurred, "observed": obs[1],
            "observed_date": obs[0].isoformat(),
            "brier": round((p - (1.0 if occurred else 0.0)) ** 2, 4)}


def read_ledger(path=LEDGER_PATH):
    rows = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        rows.append(json.loads(line))
                    except ValueError:
                        continue
    return rows


@contextlib.contextmanager
def _ledger_lock(path):
    """forecasts.jsonl 的跨进程写锁：decide / publish / review 可能并发结算。"""
    lock_path = path + ".lock"
    directory = os.path.dirname(os.path.abspath(lock_path))
    os.makedirs(directory, exist_ok=True)
    fh = open(lock_path, "a", encoding="utf-8")
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        finally:
            fh.close()


def _write_ledger(rows, path):
    """临时文件 + os.replace 原子替换；失败时不留半本台账。"""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".forecasts-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def iter_forecasts(decisions_dir=DECISIONS_DIR):
    for path in sorted(glob.glob(os.path.join(decisions_dir, "*.json"))):
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        memo = os.path.basename(path)[:-5]
        for raw in data.get("forecasts") or []:
            f = normalize(raw)
            if f:
                yield memo, data.get("generated_at"), f


def settle(today=None, decisions_dir=DECISIONS_DIR, ledger_path=LEDGER_PATH,
           history_fn=None):
    """结算所有到期子预测；已结算的不重算。返回本轮新结算条数。

    decisions 目录缺失或没有可读备忘录时直接返回 0，绝不清空台账：
    台账丢失是不可逆的，宁可少结算一轮也不能把历史记录误当孤儿删掉。
    """
    today = today or date.today()
    if history_fn is None:
        import store
        history_fn = lambda s: store.market_history(s, limit=400)  # noqa: E731
    if not glob.glob(os.path.join(decisions_dir, "*.json")):
        return 0
    with _ledger_lock(ledger_path):
        live = {memo for memo, _g, _f in iter_forecasts(decisions_dir)}
        if not live:
            return 0
        rows = read_ledger(ledger_path)
        # 备忘录被删除或重新生成后，文件名对应的旧结算记录不再有效：作废，避免同一命题
        # 在台账里出现两条（一条旧的已结算、一条新备忘录的永远不会被结算）。
        orphan = [r for r in rows if r.get("memo") not in live]
        if orphan:
            rows = [r for r in rows if r.get("memo") in live]
            _write_ledger(rows, ledger_path)
        done = {(r["memo"], r["id"]) for r in rows}
        cache, new = {}, 0
        for memo, generated_at, f in iter_forecasts(decisions_dir):
            if (memo, f["id"]) in done:
                continue
            s = f["resolution"]["series"]
            if s not in cache:
                try:
                    cache[s] = history_fn(s)
                except Exception:  # noqa: BLE001 — 数据源坏了下轮再试
                    cache[s] = None
            if cache[s] is None:
                continue
            out = resolve(f, cache[s], today)
            if out is None:
                continue
            gen = _date(generated_at)
            horizon = (_date(f["resolution"]["date"]) - gen).days if gen else None
            rows.append(dict(f, memo=memo, horizon_days=horizon,
                             settled_at=datetime.now().isoformat(timespec="seconds"),
                             **out))
            new += 1
        if new:
            _write_ledger(rows, ledger_path)
    return new


def summary(rows=None, ledger_path=LEDGER_PATH):
    rows = read_ledger(ledger_path) if rows is None else rows
    ok = [r for r in rows if r.get("status") == "resolved"]
    out = {"n": len(ok), "unresolvable": len(rows) - len(ok),
           "mean_brier": round(sum(r["brier"] for r in ok) / len(ok), 4) if ok else None,
           "buckets": []}
    for lo, hi in zip(BUCKETS, BUCKETS[1:]):
        b = [r for r in ok if lo <= r["prob"] < hi]
        if b:
            out["buckets"].append({
                "lo": lo, "hi": min(hi, 100), "n": len(b),
                "mean_p": round(sum(r["prob"] for r in b) / len(b), 1),
                "hit_rate": round(100.0 * sum(1 for r in b if r["occurred"]) / len(b), 1)})
    return out


def prompt_feedback(rows=None, ledger_path=LEDGER_PATH, min_n=5):
    """P2：把历史校准偏差写成一段话，注入下一份备忘录的 prompt。
    样本不足 min_n 条时返回空串，不拿噪声误导模型。"""
    s = summary(rows, ledger_path)
    if s["n"] < min_n:
        return ""
    lines = [f"你过去已自动结算 {s['n']} 条子预测，平均 Brier {s['mean_brier']}（越低越好）。分档表现："]
    for b in s["buckets"]:
        gap = b["hit_rate"] - b["mean_p"]
        tag = "偏保守" if gap > 10 else "偏乐观" if gap < -10 else "基本校准"
        lines.append(f"- 说 {b['lo']}–{b['hi']}% 的 {b['n']} 条，平均给 {b['mean_p']}%，"
                     f"实际发生 {b['hit_rate']}%（{tag}）")
    lines.append("据此调整本次概率：偏乐观的档位下调，偏保守的档位上调。")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="子预测自动结算与校准")
    ap.add_argument("--settle", action="store_true")
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--date", help="按指定日期结算（YYYY-MM-DD）")
    a = ap.parse_args(argv)
    if a.settle:
        n = settle(_date(a.date) if a.date else None)
        print(f"settled {n} forecasts -> {LEDGER_PATH}")
    if a.summary or not a.settle:
        print(json.dumps(summary(), ensure_ascii=False, indent=1))
        fb = prompt_feedback()
        print(fb or "（样本不足，暂不回流）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
