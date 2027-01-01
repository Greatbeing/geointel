#!/usr/bin/env python3
"""score.py — 给 geointel 决策 memo 打分（确定性检查，不调 LLM）。

两层，标准见 docs/scoring-rubric.md：
  (a) 结构分（出 memo 当天就能评，满分 100）
  (b) 结果分（复核日期到了才评）——Brier 校准分 + 最高概率情景是否命中

用法：
  python3 score.py <memo.md>                                  # 结构分，并记入 scores.jsonl
  python3 score.py --all                                      # 给 out/decisions 下所有 memo 评结构分
  python3 score.py --outcome <memo.md> --occurred "加速收紧"   # 复核日：登记实际发生的情景
  python3 score.py --outcome <memo.md> --occurred none        # 实际走向不在列出的情景里
"""
import argparse
import json
import os
import re
import sys
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import memo as memo_mod  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
DECISIONS_DIR = os.path.join(ROOT, "out", "decisions")
SCORES_PATH = os.path.join(ROOT, "scores.jsonl")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
# “最晚决策点”在 memo 里还有日 / 期限 / 时点等写法，统一用一个正则匹配
DEADLINE_RE = re.compile(r"最晚决策(?:点|日|期限|时点)")


def _is_number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _as_number(x):
    """数值或数值字符串 -> 数字；否则 None（front-matter 的值是字符串）。"""
    if _is_number(x):
        return x
    try:
        return int(str(x).strip())
    except (TypeError, ValueError):
        try:
            return float(str(x).strip())
        except (TypeError, ValueError):
            return None


def _parse_date(s):
    try:
        return date.fromisoformat(str(s)[:10])
    except (ValueError, TypeError):
        return None


def _normalize_scenarios(scenarios):
    """把 memo 的情景规范成 [{"name": str, "prob": 数字}]。

    跳过不是 dict、名字不是非空字符串、概率无法转成数字的条目；
    概率写成数字字符串（如 "45"）时转成数字。
    """
    out = []
    for sc in scenarios or []:
        if not isinstance(sc, dict):
            continue
        name = sc.get("name")
        prob = _as_number(sc.get("prob"))
        if not isinstance(name, str) or not name.strip() or not _is_number(prob):
            continue
        out.append({"name": name, "prob": prob})
    return out


def structural_score(m):
    """结构分 0-100。返回 (总分, 扣分原因列表 [(扣分, 原因)])。"""
    d = m["data"]
    fm = m["frontmatter"]
    body = m["body"]
    deductions = []
    total = 0

    # 1. 概率完整性（20 分）
    scenarios = d.get("scenarios") or []
    s1 = 20
    if len(scenarios) < 2:
        deductions.append((10, f"情景只有 {len(scenarios)} 个，少于 2 个"))
        s1 -= 10
    prob_sum = 0
    bad = 0
    for sc in scenarios:
        if not sc.get("name") or not _is_number(sc.get("prob")):
            bad += 1
        else:
            prob_sum += sc["prob"]
    if bad:
        pts = min(10, 5 * bad)
        deductions.append((pts, f"{bad} 个情景缺名字或概率"))
        s1 -= pts
    if scenarios and abs(prob_sum - 100) > 1:
        deductions.append((10, f"情景概率和为 {prob_sum}，不是 100"))
        s1 -= 10
    total += max(0, s1)

    # 2. 触发条件可证伪（40 分，每条触发器满分 10 分）
    triggers = d.get("triggers") or []
    if not triggers:
        deductions.append((40, "没有触发条件"))
    else:
        t_sum = 0
        for t in triggers:
            tid = (t.get("id") or "?").upper()
            pts = 0
            desc = (t.get("description") or "").strip()
            if len(desc) >= 10:
                pts += 3
            else:
                deductions.append((3, f"{tid} 触发条件描述太短（<10 字）或缺失"))
            if _is_number(t.get("threshold")):
                pts += 3
            else:
                deductions.append((3, f"{tid} 触发条件没有数值阈值"))
            if (t.get("action") or "").strip():
                pts += 2
            else:
                deductions.append((2, f"{tid} 触发条件没有对应动作"))
            ttype = (t.get("type") or "").lower()
            kws = t.get("keywords") or []
            groups = t.get("keyword_groups") or []
            if ttype == "count":
                if kws or groups:
                    pts += 2
                else:
                    deductions.append((2, f"{tid} 为 count 型但没有关键词"))
            elif ttype == "value":
                if re.search(r"\d|%", desc):
                    pts += 2
                else:
                    deductions.append((2, f"{tid} 为 value 型但描述里没有数字或百分号（数值口径不明）"))
            else:
                if kws:
                    pts += 2
                else:
                    deductions.append((2, f"{tid} 类型不明且没有关键词"))
            t_sum += pts
        if len(triggers) < 4:
            # 触发器越少上限越低：这部分失分要记下来，不能静默丢分
            deductions.append(
                (40 - 10 * len(triggers), f"触发器只有 {len(triggers)} 条，少于 4 条（每少一条上限少 10 分）")
            )
        total += min(40, t_sum)

    # 3. 置信度（10 分）
    if str(d.get("confidence", "")).lower() in ("low", "medium", "high"):
        total += 10
    else:
        deductions.append((10, f"置信度缺失或不在 low/medium/high 内：{d.get('confidence')}"))

    # 4. 复核日期（15 分）
    review = _parse_date(d.get("review_date"))
    gen = _parse_date(d.get("generated_at") or fm.get("generated_at"))
    horizon = _as_number(d.get("horizon_days") if d.get("horizon_days") is not None else fm.get("horizon_days"))
    if review is None:
        deductions.append((15, "复核日期缺失或不是合法日期"))
    else:
        total += 5
        if gen is not None and review > gen:
            total += 5
        else:
            deductions.append((5, "复核日期不晚于生成日期"))
        if gen is not None and _is_number(horizon):
            delta = (review - gen).days
            if abs(delta - horizon) <= 3:
                total += 5
            else:
                deductions.append((5, f"复核日期与生成日期相差 {delta} 天，与期限 {horizon} 天不一致"))
        else:
            deductions.append((5, "无法核对复核日期与期限是否一致（缺生成日期或期限）"))

    # 5. 最晚决策点（10 分）
    # “最晚决策点 / 最晚决策日 / 最晚决策期限 / 最晚决策时点”都是合法写法
    deadline = DEADLINE_RE.search(body)
    if deadline:
        if DATE_RE.search(body[deadline.end():deadline.end() + 80]):
            total += 10
        else:
            total += 5
            deductions.append((5, "写了最晚决策点但没给日期"))
    else:
        deductions.append((10, "正文没有最晚决策点"))

    # 6. 证据基础（5 分）
    items = _as_number(d.get("items_used") if d.get("items_used") is not None else fm.get("items_used"))
    if _is_number(items) and items >= 10:
        total += 5
    elif _is_number(items) and items >= 1:
        total += 2
        deductions.append((3, f"依据情报只有 {items} 条，少于 10 条"))
    else:
        deductions.append((5, "没有记录依据情报条数（items_used）"))

    return min(100, total), deductions


# ---------- 接地校验（确定性，不调 LLM） ----------

_NUM_RE = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
_FACT_HEADING_RE = re.compile(r"(?m)^##\s*([29])\.")
_ANY_HEADING_RE = re.compile(r"(?m)^##\s*\d+\.")


def _fact_sections(body):
    """只取 §2 已知事实与 §9 历史对照两节——其余节里的数字是情景概率/选项估值，
    模板已要求标注「估计」，不在接地校验范围内。"""
    if not isinstance(body, str):
        return ""
    starts = [m for m in _FACT_HEADING_RE.finditer(body)]
    if not starts:
        return ""
    out = []
    for m in starts:
        nxt = _ANY_HEADING_RE.search(body, m.end())
        out.append(body[m.end():(nxt.start() if nxt else len(body))])
    return "\n".join(out)


def _numbers_in(text):
    vals = []
    for tok in _NUM_RE.findall(text or ""):
        try:
            vals.append(float(tok.replace(",", "")))
        except ValueError:
            continue
    return vals


def check_grounding(data, body, materials_text="", market_values=None):
    """查 §2/§9 里没有出处支撑的数字。

    允许集 = 材料文本里出现的数字 + 触发器阈值 + 硬数据表数值 + 本份备忘录的情景概率。
    日期、[n] 引用编号、个位数、年份一律跳过。永不抛异常；结果只是提示，不改结构分。
    """
    empty = {"unsupported_numbers": [], "checked": 0}
    try:
        data = data if isinstance(data, dict) else {}
        allowed = set()
        allowed.update(_numbers_in(materials_text if isinstance(materials_text, str) else ""))
        for t in data.get("triggers") or []:
            if isinstance(t, dict) and _is_number(t.get("threshold")):
                allowed.add(float(t["threshold"]))
        for s in data.get("scenarios") or []:
            p = _as_number(s.get("prob")) if isinstance(s, dict) else None
            if p is not None:
                allowed.add(float(p))
        if isinstance(market_values, dict):
            for v in market_values.values():
                n = _as_number(v)
                if n is not None:
                    allowed.add(float(n))
        sec = _fact_sections(body if isinstance(body, str) else "")
        sec = DATE_RE.sub(" ", sec)                                   # 日期不是论据数字
        sec = re.sub(r"\[\d+(?:\s*,\s*\d+)*\]", " ", sec)             # 材料引用编号
        flagged, checked = [], 0
        for m in _NUM_RE.finditer(sec):
            try:
                v = float(m.group(0).replace(",", ""))
            except ValueError:
                continue
            tail = sec[m.end():m.end() + 8]
            if 1900 <= v <= 2099 and float(v).is_integer():
                continue  # 年份是日期的一部分
            if v < 10 and not re.match(r"\s*(%|bp|pp|万|亿)", tail):
                continue  # 小整数多半是计数；但 3.5% 这种量级必须查
            # 带量词的计数不是论据数字（「加息 1.2 次」「维持 2–3 个月」），不要求材料出处
            if re.match(r"\s*(次|个|条|倍|项|家|轮)", tail):
                continue
            # 区间左端点（4.75-5.00%）：只查右端点
            if re.match(r"\s*(%|bp|pp)?\s*[-–~至到]\s*\d", tail):
                continue
            # 模板要求无出处的数字标「（估计）」：标在前或在后（同一分句内）都算已声明
            head = sec[max(0, m.start() - 6):m.start()]
            after = re.split(r"[，,；;。\n]", sec[m.end():m.end() + 30])[0]
            if "估计" in head or "估计" in after:
                continue
            checked += 1
            if not any(abs(v - a) <= 0.051 for a in allowed):
                flagged.append(v)
        flagged = sorted(set(flagged))[:20]
        return {"unsupported_numbers": flagged, "checked": checked,
                "allowed_count": len(allowed)}
    except Exception:  # noqa: BLE001 — 接地校验只是提示，绝不能拖垮生成管线
        return empty


def calibration_from_brier(brier):
    """把 Brier 换成 0-100 的校准度：100 * (1 - brier)。

    为什么不是 100*(1-brier/2)：那个式子的 2 来自**二分类**的上界，
    而这里 brier 已经除以情景数 n，量程是 [0, 1]（n≥2 时最坏 2/n）。
    套上 /2 之后下限卡在 50 —— 二分类完全押错也显示 50 分，
    5 个情景全错显示 92 分，分数失去解释力。实测见 tests/test_brier_range.py。
    """
    if brier is None:
        return None
    return max(0.0, 100.0 * (1.0 - brier))


def uniform_brier(n):
    """无信息基准：n 个情景等概率时的期望 Brier = (1 - 1/n) / n。

    原始 Brier 随情景数变化（3 情景最坏 2/3，5 情景最坏 0.4），
    跨备忘比较需要这个基准来归一。
    """
    if not isinstance(n, int) or n < 2:
        return None
    return (1.0 - 1.0 / n) / n


def brier_skill_score(brier, n):
    """Brier Skill Score：1 - Brier / 均匀基准。>0 好于无信息，0 相同，<0 更差。"""
    base = uniform_brier(n)
    if brier is None or base is None:
        return None
    return 1.0 - float(brier) / base


def wilson_interval(successes, total, z=1.96):
    """Wilson score 置信区间（比例用）。

    相比 Wald 区间，Wilson 在小样本（n<20）和极端比例（0 或 1）附近仍然
    收敛合理，不会出现 [−5%, 105%] 这种越界区间。

    参数 successes/total 可以是 int 或 float（后者适合把概率平均值
    当作期望成功数来算「平均命中率」的区间）。
    返回 (lo, hi) 比例（0-1），total<=0 时返回 None。
    """
    if total is None or total <= 0:
        return None
    n = float(total)
    p = float(successes) / n
    z2 = float(z) * float(z)
    denom = 1.0 + z2 / n
    centre = p + z2 / (2.0 * n)
    margin = (z / denom) * ((p * (1.0 - p) / n + z2 / (4.0 * n * n)) ** 0.5)
    lo = max(0.0, (centre - margin) / denom)
    hi = min(1.0, (centre + margin) / denom)
    return lo, hi


MIN_CALIBRATION_SAMPLE = 10


def calibration_verdict(n_reviewed):
    """样本量门槛说明：n_reviewed < MIN_CALIBRATION_SAMPLE 时的告警文案。

    返回 None 表示样本量足够，不需要告警。
    """
    if n_reviewed is None or n_reviewed < MIN_CALIBRATION_SAMPLE:
        remaining = max(0, MIN_CALIBRATION_SAMPLE - int(n_reviewed or 0))
        return ("样本仅 %d 份，尚不足以说明校准能力（门槛 %d 份，还差 %d 份）；"
                "在攒够门槛前，累计 Brier 只能看趋势，不能当结论。"
                % (int(n_reviewed or 0), MIN_CALIBRATION_SAMPLE, remaining))
    return None


def brier_score(probs, occurred_idx):
    """Brier 分数。probs 为 0-1 的概率列表；occurred_idx 为实际发生的情景下标，
    None 表示实际走向不在列出的情景里。返回 (brier, calibration 0-100 分)。

    brier = (1/n) * Σ(p_i - o_i)²，是**标准的多分类 Brier**：
    n=2 时退化为二分类 (p-o)²；量程 [0, 1]（n≥2 时最坏 2/n）；
    均匀分布（无信息）时为 (1-1/n)/n —— 实测与理论逐位吻合。
    注意它是随情景数变化的：跨不同情景数比较请用 Brier Skill Score，
    不要直接比原始值。
    """
    n = len(probs)
    if n == 0:
        return None, None
    total = 0.0
    for i, p in enumerate(probs):
        o = 1.0 if (occurred_idx is not None and i == occurred_idx) else 0.0
        total += (p - o) ** 2
    brier = total / n
    return brier, calibration_from_brier(brier)


def _read_scores(path):
    rows = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
    return rows


def _write_scores(rows, path):
    """原子写台账：先写 .tmp、fsync、再 os.replace。

    原来直接 open(path,"w") 逐行写：任务被 systemd 杀掉（超时/重启很常见）时
    scores.jsonl 会变成半截文件，_read_scores 只跳过坏行——已写的行直接消失。
    这个文件是复盘计分与校准页的唯一依据，丢了就不可再生。
    与 forecast._write_ledger 保持同一套做法。
    """
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def record_structural(m, score, deductions, path=SCORES_PATH):
    """结构分记入 scores.jsonl（按 memo 去重更新，保留已有的结果分）。"""
    rows = _read_scores(path)
    now = datetime.now().isoformat(timespec="seconds")
    d = m["data"]
    fm = m["frontmatter"]
    # slug：去掉文件名日期前缀，供 Week 4 的 review.py 直接用
    # （例：2026-11-21-chips-export-control -> chips-export-control）
    slug = re.sub(r"^\d{4}-\d{2}-\d{2}-", "", m["stem"])
    horizon_raw = d.get("horizon_days")
    if horizon_raw is None:
        horizon_raw = fm.get("horizon_days")
    entry = {
        "memo": m["stem"],
        "slug": slug,
        "memo_date": m["memo_date"],
        "question": d.get("question") or fm.get("question"),
        "generated_at": d.get("generated_at") or fm.get("generated_at"),
        "review_date": d.get("review_date"),
        # 情景快照：docs/track-record.html 靠它渲染“预测主情景：X 45%”
        "scenarios": _normalize_scenarios(d.get("scenarios") or []),
        "confidence": d.get("confidence"),
        "horizon_days": _as_number(horizon_raw),
        "structural": {
            "score": score,
            "deductions": [{"points": p, "reason": r} for p, r in deductions],
        },
        "outcome": None,
        "scored_at": now,
    }
    for i, row in enumerate(rows):
        if row.get("memo") == m["stem"]:
            entry["outcome"] = row.get("outcome")
            if "outcome_history" in row:
                entry["outcome_history"] = row["outcome_history"]
            rows[i] = entry
            break
    else:
        rows.append(entry)
    _write_scores(rows, path)
    return entry


def backfill_scenarios(scores_path=SCORES_PATH, decisions_dir=DECISIONS_DIR):
    """给 scores.jsonl 里缺 scenarios 的行回填同名 memo json 的情景。

    只处理 scenarios 缺失或为空的行；memo json 不存在、读不了或没有
    合法情景的行原样保留。返回更新的行数。重复调用是幂等的。
    """
    rows = _read_scores(scores_path)
    updated = 0
    for row in rows:
        if row.get("scenarios"):
            continue
        memo = row.get("memo") or ""
        path = os.path.join(decisions_dir, memo + ".json")
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        scenarios = _normalize_scenarios(
            data.get("scenarios") if isinstance(data, dict) else [])
        if not scenarios:
            continue
        row["scenarios"] = scenarios
        updated += 1
    if updated:
        _write_scores(rows, scores_path)
    return updated


def backfill_missing_memos(scores_path=SCORES_PATH, decisions_dir=DECISIONS_DIR):
    """给「有页面但没进台账」的备忘录补评结构分（补登漏网行）。

    扫描 decisions_dir 下的 .md，逐份 load_memo + structural_score + record_structural。
    record_structural 本身去重且保留 outcome，所以重复跑是幂等的；
    单份失败只跳过不中断。返回新入账的份数。
    """
    rows = _read_scores(scores_path)
    have = {r.get("memo") for r in rows}
    added = 0
    try:
        names = sorted(os.listdir(decisions_dir))
    except OSError:
        return 0
    for name in names:
        if not name.endswith(".md"):
            continue
        stem = name[:-3]
        if stem in have:
            continue
        try:
            m = memo_mod.load_memo(os.path.join(decisions_dir, name))
            s, deductions = structural_score(m)
            record_structural(m, s, deductions, path=scores_path)
            have.add(stem)
            added += 1
        except Exception:  # noqa: BLE001 — 单份坏备忘录不挡住补登其余份
            continue
    if added:
        backfill_scenarios(scores_path=scores_path, decisions_dir=decisions_dir)
    return added


def is_early_outcome(outcome):
    """该 outcome 是否「提前登记」（演练）。

    early 的定义只此一处：登记日早于 memo 的复核日（review_date），即复核日
    还没到就先写了实际走向。record_outcome 判定并写入 outcome["early"]
    （true/false）；旧台账没有该字段的 outcome 视为正式，与 review.py 原口径一致。
    """
    return bool(isinstance(outcome, dict) and outcome.get("early"))


def formal_outcomes(rows):
    """所有统计入口共用的过滤：已登记且非提前（正式）的台账行。

    校准统计、战绩页、首页战绩卡、主线页、复盘登记摘要等要排除演练结果时
    都调这个函数，不要各自判断 early。
    """
    return [r for r in rows or []
            if r.get("outcome") and not is_early_outcome(r.get("outcome"))]


def early_outcomes(rows):
    """提前登记（演练）的台账行：保留展示并标明，但不计入正式统计。"""
    return [r for r in rows or []
            if r.get("outcome") and is_early_outcome(r.get("outcome"))]


def reviewed_outcomes(rows):
    """所有已登记 outcome 的台账行（含提前登记），仅用于明细展示。"""
    return [r for r in rows or [] if r.get("outcome")]


def record_outcome(m, occurred, path=SCORES_PATH, force=False, today=None):
    """复核日登记实际走向。occurred 为情景名，或 "none"（实际走向不在情景里）。
    返回 outcome 记录；情景名不存在时抛 ValueError。
    已登记过 outcome 时默认拒绝覆盖（防止反复改判刷分），
    确需改判须显式 force=True，旧 outcome 追加到该行的 outcome_history。

    early（提前登记）在这里统一判定，所有登记入口（review.py、score.py
    --outcome、settle.py）共用：today（默认今天）早于 memo 的 review_date
    即 early=True——复核日未到就登记的「演练」结果，写入 outcome["early"]；
    复核日当天及之后登记为 early=False。review_date 缺失或非法无法判定时
    记 early=False（按正式处理）。区分的意义：演练结果保留在台账与明细里，
    但不计入校准/战绩等正式统计（见 formal_outcomes）。
    """
    if today is None:
        today = date.today()
    rd = _parse_date(m["data"].get("review_date"))
    early = bool(rd and today < rd)
    scenarios = m["data"].get("scenarios") or []
    names = [s.get("name") for s in scenarios]
    probs = [float(s.get("prob", 0)) / 100.0 for s in scenarios]
    if occurred == "none":
        idx, top_hit, coverage_failure = None, False, True
    else:
        if occurred not in names:
            raise ValueError(f"情景名 {occurred!r} 不在 memo 的情景里：{names}")
        idx = names.index(occurred)
        top_hit = idx == max(range(len(probs)), key=lambda i: probs[i])
        coverage_failure = False
    brier, calib = brier_score(probs, idx)
    rows = _read_scores(path)
    existing = next((r for r in rows if r.get("memo") == m["stem"]), None)
    prev_outcome = (existing or {}).get("outcome")
    if prev_outcome and not force:
        raise ValueError(
            f"memo {m['stem']!r} 已登记 outcome（{prev_outcome.get('occurred')}），"
            "拒绝静默覆盖；确需改判请显式加 --force（旧值会留在 outcome_history）")
    now = datetime.now().isoformat(timespec="seconds")
    outcome = {
        "occurred": occurred,
        "brier": round(brier, 4) if brier is not None else None,
        "calibration": round(calib, 1) if calib is not None else None,
        "top_hit": top_hit,
        "coverage_failure": coverage_failure,
        "scored_at": now,
        "early": early,
    }
    for i, row in enumerate(rows):
        if row.get("memo") == m["stem"]:
            if force and prev_outcome:
                row["outcome_history"] = list(row.get("outcome_history") or []) + [prev_outcome]
            row["outcome"] = outcome
            rows[i] = row
            break
    else:
        score, deductions = structural_score(m)
        entry = record_structural(m, score, deductions, path)
        entry["outcome"] = outcome
        rows = _read_scores(path)
        for i, row in enumerate(rows):
            if row.get("memo") == m["stem"]:
                rows[i] = entry
                break
    _write_scores(rows, path)
    return outcome


def _print_structural(m, score, deductions):
    print(f"memo: {m['stem']}")
    print(f"结构分：{score}/100")
    if not deductions:
        print("扣分：无")
    else:
        print("扣分：")
        for pts, reason in deductions:
            print(f"  -{pts} 分：{reason}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="给 geointel 决策 memo 打分")
    ap.add_argument("memo", nargs="?", help="memo 文件（.md）")
    ap.add_argument("--all", action="store_true", help="给 out/decisions 下所有 memo 评结构分")
    ap.add_argument("--outcome", help="复核日用：memo 文件，登记实际走向")
    ap.add_argument("--occurred", help='实际发生的情景名，或 "none"（实际走向不在情景里）')
    ap.add_argument("--force", action="store_true",
                    help="已登记 outcome 时强制改判（旧值追加到 outcome_history）")
    ap.add_argument("--backfill-missing", action="store_true",
                    help="给有页面但没进台账的备忘录补评并入账")
    args = ap.parse_args(argv)

    if args.backfill_missing:
        n = backfill_missing_memos()
        print(f"补登未入账备忘录：{n} 份")
        return 0

    if args.all:
        paths = sorted(
            os.path.join(DECISIONS_DIR, n)
            for n in os.listdir(DECISIONS_DIR)
            if n.endswith(".md")
        )
        for p in paths:
            try:
                m = memo_mod.load_memo(p)
                score, deductions = structural_score(m)
                record_structural(m, score, deductions)
                print(f"{m['stem']}: {score}/100" + ("" if not deductions else f"（扣 {len(deductions)} 项）"))
            except Exception as e:  # noqa: BLE001 — 单个 memo 失败不挡住整批
                print(f"{os.path.basename(p)}: 评分失败：{e}")
        return 0

    target = args.outcome or args.memo
    if not target:
        ap.error("请指定一个 memo 文件，或用 --all 批量评分")
    m = memo_mod.load_memo(target)
    if args.outcome:
        if not args.occurred:
            ap.error("--outcome 需要同时给 --occurred")
        try:
            outcome = record_outcome(m, args.occurred, path=SCORES_PATH, force=args.force)
        except ValueError as e:
            print(f"错误：{e}")
            return 1
        print(f"memo: {m['stem']}")
        print(f"实际走向：{args.occurred}")
        print(f"Brier：{outcome['brier']}（越低越好；标准多分类口径，"
              f"n 个情景时上限 2/n，n=2 即 0-1，均匀猜测基准 (1-1/n)/n）")
        print(f"校准分：{outcome['calibration']}/100")
        print(f"最高概率情景命中：{'是' if outcome['top_hit'] else '否'}")
        if outcome.get("early"):
            print(f"注意：未到复核日（review_date {m['data'].get('review_date')}），"
                  "记为演练（early），不计入正式统计。")
        if outcome["coverage_failure"]:
            print("注意：实际走向不在列出的情景里——情景覆盖失效，见 rubric。")
        return 0
    score, deductions = structural_score(m)
    record_structural(m, score, deductions)
    _print_structural(m, score, deductions)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
