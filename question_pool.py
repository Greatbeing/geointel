#!/usr/bin/env python3
"""question_pool -- 题池补题：题池耗尽时让 LLM 基于近期材料出新题。

单独成模块是为了断开 decide ↔ questions 的环：decide.run_rotate 在池空时要补题，
而 questions.main 又要调 decide.run_questions。两边都只向下依赖本模块。
"""
import json
import jsonio
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


REPLENISH_SYSTEM = (
    "你是 geointel 的选题编辑，负责为「决策备忘录」出新的 90 天决策题。"
    "题目要能落到可证伪的市场判据上（利率、汇率、利差、油价、政策动作等），"
    "只问一个明确的决策问题，且必须与已有题目不重复。"
)

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,40}$")


def _question_key(text):
    """归一化比较用：去空白与标点。"""
    return re.sub(r"[\s，。、；：？！,.;:?!\-—–()（）]", "", text or "").lower()


def _pillar_choices():
    try:
        import taxonomy
        return "、".join(k for k in taxonomy.PILLARS if k != "offtopic")
    except ImportError as exc:
        import log
        log.warn("questions.taxonomy_unavailable", error=str(exc)[:120])
        return "commodities、fiscal_sovereign、trade_geo、monetary"


def replenish(path, n=5, out_dir=None, chat=None, max_tokens=4000):
    """用近两周材料让 LLM 出 n 个新题，追加进 questions.json，返回新增的题目。

    为什么要有它：run_rotate 每天取「最久没更新」的一题，池子固定 10 题时
    每 10 天就原地转一圈（实测 ifi-rates-fx 做了 8 次）。所以每题做满
    MAX_ROUNDS 次就退役，池子耗尽时由这里出新的题。
    """
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    qs = data.get("questions", []) if isinstance(data, dict) else data
    have_slugs = {q.get("slug") for q in qs if q.get("slug")}
    have_qs = {_question_key(q.get("question")) for q in qs}

    import store
    rows = store.window(14, limit=200) or []
    titles = "\n".join("- " + (r.get("title") or "")[:120] for r in rows[:120]
                       if r.get("title"))
    existing = "\n".join("- %s: %s" % (q.get("slug"), (q.get("question") or "")[:100])
                         for q in qs)

    prompt = (
        "已有题目（不能重复）：\n" + existing +
        "\n\n最近两周的材料标题（可作为选题线索）：\n" + (titles or "（无）") +
        "\n\n请提出 %d 个新的 90 天决策问题。要求：\n"
        "1) 每题只问一个明确的决策判断，带具体阈值/对象/时间窗，可证伪；\n"
        "2) 与已有题目主题不重复，尽量从上面材料里找新出现的风险点；\n"
        "3) slug 用英文小写+连字符，≤40 字符，不能与已有 slug 重复；\n"
        "4) pillar 只能从这些里选：%s；\n"
        "5) 输出 JSON：{\"questions\":[{\"question\":\"...\",\"slug\":\"...\","
        "\"days\":30,\"horizon\":90,\"items\":40,\"pillar\":\"commodities\"}]}"
        % (n, _pillar_choices())
    )

    def _check(candidate):
        items = candidate.get("questions") if isinstance(candidate, dict) else candidate
        if not isinstance(items, list) or not items:
            return False, "需要 questions 非空数组"
        for it in items:
            if not isinstance(it, dict):
                return False, "questions 元素必须是对象"
            qtext = str(it.get("question") or "").strip()
            slug = str(it.get("slug") or "").strip()
            if len(qtext) < 15:
                return False, "question 太短"
            if not _SLUG_RE.match(slug):
                return False, "slug 格式不对：%r" % slug
            if slug in have_slugs:
                return False, "slug 重复：%s" % slug
            if _question_key(qtext) in have_qs:
                return False, "问题与已有题目重复"
            try:
                import taxonomy
            except ImportError as exc:
                import log
                log.warn("questions.taxonomy_unavailable", error=str(exc)[:120])
            else:
                if it.get("pillar") not in taxonomy.PILLARS or it.get("pillar") == "offtopic":
                    return False, "pillar 必须是 taxonomy 里的宏观类之一：%s" % it.get("pillar")
        return True, ""

    if chat is None:
        import llm
        chat = llm.chat_json
    data2 = chat(prompt, system=REPLENISH_SYSTEM, check=_check, max_tokens=max_tokens)
    new_items = data2.get("questions") if isinstance(data2, dict) else data2
    added = []
    for it in new_items or []:
        added.append({
            "question": str(it.get("question")).strip(),
            "slug": str(it.get("slug")).strip(),
            "days": int(it.get("days") or 30),
            "horizon": int(it.get("horizon") or 90),
            "items": int(it.get("items") or 40),
            "pillar": it.get("pillar") or "macro",
        })
    if added:
        qs = list(qs) + added
        jsonio.dump_json(path, {"questions": qs}, indent=1)
    return added
