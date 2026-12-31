#!/usr/bin/env python3
"""ledger_view.py — 判断账本的页面层（Pages 重构 R1/R2）。

把三样东西变成读者一眼能用的东西：
  thesis_html   备忘录顶部的推导卡：状态 → 定价 → 判断 → 分歧 → 传导链 → 驱动变量
  forecast_table 子预测台账：命题 · 概率 · 当前读数 · 距阈值 · 结算日 · 结果
  home_strip    首页简报之上的窄条：本周结算、离阈值最近的读数、已结算战绩
纯函数 + 只读磁盘；任何输入缺失都降级为「暂无」，不阻断建站。
"""
import glob
import html
import json
import log
import os
from datetime import date

try:
    import score as _score
except Exception as _exc:  # noqa: BLE001 — score 不可用时校准表退回旧口径
    log.debug("ledger_view.score_unavailable", error=str(_exc)[:120])
    _score = None  # type: ignore[assignment]

HERE = os.path.dirname(os.path.abspath(__file__))
DECISIONS = os.path.join(HERE, "out", "decisions")
LEDGER = os.path.join(HERE, "forecasts.jsonl")
OPS_TXT = {">=": "≥", ">": ">", "<=": "≤", "<": "<"}


def _e(s):
    return html.escape(str(s if s is not None else ""))


def _d(v):
    try:
        return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None


def _fmt(series, v):
    try:
        import market_collect
        return market_collect.SERIES[series]["fmt"].format(v)
    except Exception:  # noqa: BLE001
        return "%g" % v if isinstance(v, (int, float)) else "—"


def _label(series):
    try:
        import market_collect
        return market_collect.SERIES[series]["label"]
    except Exception:  # noqa: BLE001
        return series


def latest_market():
    try:
        import store
        return store.latest_market()
    except Exception:  # noqa: BLE001
        return {}


def read_ledger(path=LEDGER):
    out = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                    out[(r["memo"], r["id"])] = r
                except (ValueError, KeyError, TypeError):
                    continue
    except OSError as exc:
        log.debug("ledger.ledger_unreadable", error=str(exc))
    return out


def open_forecasts(decisions_dir=DECISIONS):
    """所有备忘录里的子预测（每题全部版本都保留：每条都要对账）。"""
    rows = []
    for path in sorted(glob.glob(os.path.join(decisions_dir, "*.json"))):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        memo = os.path.basename(path)[:-5]
        for fc in data.get("forecasts") or []:
            if isinstance(fc, dict) and isinstance(fc.get("resolution"), dict):
                rows.append(dict(fc, memo=memo, memo_question=data.get("question") or memo))
    return rows


def enrich(fcs, latest, settled, today):
    """给每条子预测补上当前读数、是否当前已满足、距阈值、剩余天数、结算结果。"""
    out = []
    for f in fcs:
        res = f["resolution"]
        s, op = res.get("series"), res.get("op", ">=")
        try:
            thr = float(res.get("value"))
        except (TypeError, ValueError):
            continue
        row = dict(f, series=s, op=op, thr=thr, due=_d(res.get("date")))
        cur = (latest or {}).get(s)
        if cur and isinstance(cur.get("value"), (int, float)):
            v = cur["value"]
            row["cur"], row["cur_date"] = v, cur.get("date")
            row["gap"] = v - thr
            row["now_true"] = {">=": v >= thr, ">": v > thr, "<=": v <= thr, "<": v < thr}.get(op)
        row["days_left"] = (row["due"] - today).days if row["due"] else None
        row["settled"] = (settled or {}).get((f["memo"], f.get("id")))
        out.append(row)
    return out


def _bar(p):
    try:
        w = max(0, min(100, float(p)))
    except (TypeError, ValueError):
        w = 0
    return ('<span class="lv-prob"><b>%g%%</b><i><u style="width:%g%%"></u></i></span>' % (w, w))


def _row(r):
    st = r.get("settled")
    prop = "%s %s %s" % (_label(r["series"]), OPS_TXT.get(r["op"], r["op"]), _fmt(r["series"], r["thr"]))
    if st and st.get("status") == "resolved":
        res = '<span class="lv-tag %s">%s</span> <small>Brier %.3f</small>' % (
            "hit" if st.get("occurred") else "miss", "成真" if st.get("occurred") else "未成真",
            st.get("brier") or 0)
    elif st:
        res = '<span class="lv-tag">无法结算</span>'
    elif r.get("days_left") is not None:
        res = '<span class="lv-tag wait">%s</span>' % (
            "今日到期" if r["days_left"] <= 0 else "%d 天后" % r["days_left"])
    else:
        res = "—"
    if "cur" in r:
        lean = "lean-yes" if r.get("now_true") else "lean-no"
        cur = '<span class="%s">%s</span><small>%s</small>' % (
            lean, _e(_fmt(r["series"], r["cur"])), _e(str(r.get("cur_date") or "")[5:]))
        gap = '%+.2f' % r["gap"]
    else:
        cur, gap = "—", "—"
    return ('<tr><td class="lv-q">%s<small><a href="{memo_href}%s.html">%s</a></small></td>'
            '<td>%s</td><td class="num">%s</td><td class="num">%s</td>'
            '<td class="num">%s</td><td>%s</td></tr>'
            % (_e(prop), _e(r["memo"]), _e(r["memo"][:10]), _bar(r.get("prob")), cur, gap,
               _e(r["due"].isoformat() if r["due"] else "—"), res))


def forecast_table(rows, memo_href, empty="暂无子预测。"):
    if not rows:
        return '<p class="note lv-empty">%s</p>' % _e(empty)
    rows = sorted(rows, key=lambda r: (bool(r.get("settled")), r["due"] or date.max))
    body = "".join(_row(r) for r in rows).replace("{memo_href}", memo_href)
    return ('<div class="lv-wrap"><table class="lv-table"><thead><tr><th>命题</th><th>概率</th>'
            '<th class="num">当前</th><th class="num">距阈值</th><th class="num">结算日</th>'
            '<th>状态</th></tr></thead><tbody>%s</tbody></table></div>'
            '<p class="note lv-legend">当前读数绿色表示「若今天结算即成真」，灰色表示不成真；'
            '结算取结算日当天或之前最近一条观测，由系统自动完成，不经人手。</p>' % body)


def summary(rows):
    done = [r["settled"] for r in rows if r.get("settled") and r["settled"].get("status") == "resolved"]
    n = len(done)
    brier = sum(x.get("brier") or 0 for x in done) / n if n else None
    week = [r for r in rows if not r.get("settled") and r.get("days_left") is not None
            and 0 <= r["days_left"] <= 7]
    return {"open": sum(1 for r in rows if not r.get("settled")), "settled": n,
            "brier": brier, "week": week}


def calibration_table(rows):
    done = [r for r in rows if r.get("settled") and r["settled"].get("status") == "resolved"]
    n_done = len(done)
    if n_done < 5:
        return ('<p class="note lv-empty">已结算 %d 条，满 5 条后显示分档校准：'
                '说 70%% 的事，是否七成成真。</p>' % n_done)
    out = []
    for lo, hi in ((0, 20), (20, 40), (40, 60), (60, 80), (80, 101)):
        b = [r for r in done if lo <= float(r.get("prob") or 0) < hi]
        if not b:
            continue
        n_b = len(b)
        mp = sum(float(r["prob"]) for r in b) / n_b
        n_hit = sum(1 for r in b if r["settled"].get("occurred"))
        hr = 100.0 * n_hit / n_b
        # P4：Wilson 置信区间（子预测以二元成真/未成真计）
        ci_txt = ""
        if _score is not None:
            ci = _score.wilson_interval(n_hit, n_b)
            if ci is not None:
                lo_ci, hi_ci = ci
                ci_txt = (' <small class="ci">95%% CI [%.0f–%.0f%%]</small>'
                          % (lo_ci * 100, hi_ci * 100))
        out.append('<tr><td>%d–%d%%</td><td class="num">%d</td><td>%s</td>'
                   '<td>%s%s</td></tr>'
                   % (lo, min(hi, 100), n_b, _bar(round(mp, 1)),
                      _bar(round(hr, 1)), ci_txt))
    # P4：样本不足警告（n_done < MIN_CALIBRATION_SAMPLE）
    verdict_note = ""
    if _score is not None:
        v = _score.calibration_verdict(n_done)
        if v:
            verdict_note = ('<p class="note" style="color:var(--warn,#b05d00);font-size:12px">'
                            '⚠ %s</p>' % html.escape(v))
    table = ('<div class="lv-wrap"><table class="lv-table"><thead>'
             '<tr><th>概率档</th><th class="num">条数</th>'
             '<th>平均给出</th><th>实际成真</th></tr></thead>'
             '<tbody>%s</tbody></table>%s</div>' % ("".join(out), verdict_note))
    return table


def home_strip(rows, track_href):
    s = summary(rows)
    near = [r for r in rows if not r.get("settled") and "gap" in r and r["thr"]]
    near.sort(key=lambda r: abs(r["gap"] / r["thr"]))
    cells = []
    cells.append('<div><span class="k">本周结算</span><span class="v">%d</span>'
                 '<span class="s">条子预测 7 天内到期</span></div>' % len(s["week"]))
    if near:
        r = near[0]
        cells.append('<div><span class="k">离阈值最近</span><span class="v">%s</span>'
                     '<span class="s">%s，阈值 %s %s</span></div>'
                     % (_e(_fmt(r["series"], r["cur"])), _e(_label(r["series"])),
                        _e(OPS_TXT.get(r["op"], r["op"])), _e(_fmt(r["series"], r["thr"]))))
    else:
        cells.append('<div><span class="k">离阈值最近</span><span class="v">—</span>'
                     '<span class="s">首批子预测生成后显示</span></div>')
    cells.append('<div><span class="k">已自动结算</span><span class="v">%d</span>'
                 '<span class="s">%s</span></div>'
                 % (s["settled"], "平均 Brier %.3f" % s["brier"] if s["brier"] is not None
                    else "在役 %d 条待结算" % s["open"]))
    return ('<a class="lv-strip" href="%s"><span class="lv-strip-h">判断账本</span>%s</a>'
            % (_e(track_href), "".join(cells)))


def thesis_html(t):
    if not isinstance(t, dict) or not t:
        return ""
    parts = ['<section class="lv-thesis"><p class="lv-th-h">推导</p><dl>']
    for k, lab in (("state", "框架诊断"), ("priced", "市场已定价"), ("view", "我们的判断"),
                   ("edge", "与市场的分歧")):
        if t.get(k):
            parts.append('<div class="%s"><dt>%s</dt><dd>%s</dd></div>'
                         % ("edge" if k == "edge" else "", lab, _e(t[k])))
    parts.append("</dl>")
    if t.get("chain"):
        parts.append('<ol class="lv-chain">%s</ol>' % "".join(
            "<li>%s</li>" % _e(c) for c in t["chain"]))
    if t.get("drivers"):
        parts.append('<table class="lv-table lv-drivers"><thead><tr><th>驱动变量</th><th>取值区间</th>'
                     '<th>对应情景</th></tr></thead><tbody>%s</tbody></table>' % "".join(
                         "<tr><td>%s<small>%s</small></td><td>%s</td><td>%s</td></tr>"
                         % (_e(d.get("variable")), _e(d.get("series")), _e(d.get("range")),
                            _e(d.get("scenario"))) for d in t["drivers"]))
    parts.append("</section>")
    return "".join(parts)


def load_all(today=None, decisions_dir=DECISIONS, ledger_path=LEDGER, latest=None):
    today = today or date.today()
    return enrich(open_forecasts(decisions_dir),
                  latest if latest is not None else latest_market(),
                  read_ledger(ledger_path), today)


CSS = """
/* ==== 判断账本层（ledger_view） ==== */
.lv-strip{display:grid;grid-template-columns:auto repeat(3,minmax(0,1fr));gap:0;align-items:stretch;
 margin:30px 0 8px;border-top:1.5px solid var(--ink);border-bottom:1px solid var(--rule-2);
 text-decoration:none!important;color:var(--ink)!important}
.lv-strip>div{padding:14px 18px;border-left:1px solid var(--rule);display:flex;flex-direction:column;gap:2px}
.lv-strip-h{writing-mode:vertical-rl;font-family:var(--mono);font-size:10.5px;letter-spacing:.3em;
 color:var(--accent);padding:14px 10px 14px 0}
.lv-strip .k{font-family:var(--mono);font-size:10.5px;letter-spacing:.2em;color:var(--ink-3)}
.lv-strip .v{font-family:var(--serif);font-size:28px;line-height:1.2;font-variant-numeric:tabular-nums}
.lv-strip .s{font-size:12.5px;color:var(--ink-3);line-height:1.5}
.lv-strip:hover .v{color:var(--accent)}
.lv-wrap{overflow-x:auto;margin:14px 0}
.body table.lv-table{margin:0;font-size:13.5px}
.lv-table td{vertical-align:middle}
.lv-table th.num,.lv-table td.num{text-align:right;font-family:var(--mono);font-size:13px;white-space:nowrap}
.lv-table td small{display:block;font-size:11px;color:var(--ink-3);font-family:var(--mono)}
.lv-q{font-family:var(--serif);font-size:15px}
.lv-prob{display:inline-flex;align-items:center;gap:8px;font-family:var(--mono);font-size:12.5px}
.lv-prob b{font-weight:400;min-width:3.2em;text-align:right}
.lv-prob i{display:inline-block;width:72px;height:3px;background:var(--rule)}
.lv-prob u{display:block;height:100%;background:var(--accent);text-decoration:none}
.lean-yes{color:#2f6b3a}.lean-no{color:var(--ink-3)}
@media (prefers-color-scheme: dark){.lean-yes{color:#7fbf8a}}
.lv-tag{display:inline-block;font-family:var(--mono);font-size:11px;letter-spacing:.08em;
 padding:1px 8px;border:1px solid var(--rule-2);color:var(--ink-2)}
.lv-tag.hit{border-color:#2f6b3a;color:#2f6b3a}.lv-tag.miss{border-color:var(--accent);color:var(--accent)}
.lv-tag.wait{border-style:dashed}
.lv-legend,.lv-empty{font-size:12.5px!important;color:var(--ink-3)!important;text-indent:0!important}
.lv-thesis{margin:6px 0 40px;padding:22px 24px;background:var(--paper-2);border-left:3px solid var(--accent)}
.lv-th-h{font-family:var(--mono);font-size:10.5px;letter-spacing:.3em;color:var(--accent);margin:0 0 10px!important;text-indent:0!important}
.lv-thesis dl{margin:0;display:grid;grid-template-columns:7.5em minmax(0,1fr);gap:10px 18px}
.lv-thesis dl>div{display:contents}
.lv-thesis dt{font-size:12.5px;color:var(--ink-3);padding-top:3px}
.lv-thesis dd{margin:0;font-family:var(--serif);font-size:16px;line-height:1.7}
.lv-thesis .edge dd{color:var(--accent);font-weight:600}
.body ol.lv-chain{display:flex;flex-wrap:wrap;gap:6px 0;margin:18px 0 6px;padding:0}
.body ol.lv-chain>li{padding:6px 14px 6px 0;border:0;font-size:13.5px;line-height:1.5}
.body ol.lv-chain>li::before{position:static;margin-right:6px}
.body ol.lv-chain>li+li{padding-left:18px;background:linear-gradient(var(--rule-2),var(--rule-2)) left center/12px 1px no-repeat}
.lv-drivers{margin-top:14px!important}
.foot-links a{color:var(--ink-3);border-bottom:0}
@media (max-width:700px){.lv-strip{grid-template-columns:1fr}.lv-strip-h{writing-mode:horizontal-tb;padding:10px 0 0}
 .lv-strip>div{border-left:0;border-top:1px solid var(--rule);padding:12px 0}
 .lv-thesis dl{grid-template-columns:1fr}.lv-thesis{padding:18px}}
@media print{.lv-strip{display:none}.lv-thesis{background:none}}
"""
