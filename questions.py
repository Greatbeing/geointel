#!/usr/bin/env python3
"""geointel — 周度决策备忘录生成器。

输入 questions.json（问题清单），逐条生成决策备忘录，跳过已存在的，
状态写回 questions.json.state.json。用于把「手动挑一个问题」变成「按清单跑」。

questions.json 格式：
  {"questions": [
    {"question": "...", "slug": "fed-hike-90d", "days": 30, "horizon": 90, "items": 40},
    ...
  ]}

用法：
  run-decide.sh --questions questions.json
"""
import json
import jsonio
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import decide

QUESTIONS = [
    {
        "question": "未来 90 天美元兑人民币与美元广义指数的方向：美元相对利差（DFF−ECBDFR、DGS2）能否继续支撑美元，USDCNY 是否突破 7.0，对国际金融组织外币贷款的币种与利率转换时点意味着什么",
        "slug": "ifi-rates-fx-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "fx"
    },
    {
        "question": "未来 90 天世界银行、亚行、亚投行的气候与政策性贷款是否加速，以及 ESF/采购规则调整会否实质改变主权借款国的融资成本与准入条件",
        "slug": "mdb-lending-policy-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "fiscal_sovereign"
    },
    {
        "question": "未来 90 天全球实际利率（DFII10）与美元走势会否使主要新兴市场的 r−g 转正，哪些主权的总融资需求与评级最先承压",
        "slug": "sovereign-fiscal-external-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "fiscal_sovereign"
    },
    {
        "question": "未来 90 天全球金融条件是收紧还是放松：美国高收益利差（USHY）与 VIX 能否维持低位，美元外币债务的再融资窗口是否收窄",
        "slug": "macro-tightening-cycle-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "credit"
    },
    {
        "question": "未来 90 天美联储是否再加息：联邦基金利率（DFF）相对泰勒规则与 2 年期美债隐含路径的偏离会如何收敛",
        "slug": "global-policy-rates-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "monetary"
    },
    {
        "question": "未来 90 天 10 年期美债收益率（DGS10）是否突破 5%：上行主要来自期限溢价（TP10）还是实际利率（DFII10），2s10s 是陡峭化还是平坦化",
        "slug": "global-yield-curve-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "rates"
    },
    {
        "question": "未来 90 天美国通胀预期是否脱锚：10 年盈亏平衡通胀（T10YIE）与核心 PCE 同比的走向，以及失业率变化对衰退概率的含义",
        "slug": "global-growth-inflation-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "growth_inflation"
    },
    {
        "question": "未来 90 天布伦特原油是否跌破 60 美元：地缘风险溢价回吐与 OPEC+ 供给政策哪一个主导，对全球通胀的传导有多大",
        "slug": "oil-gas-commodities-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "commodities"
    },
    {
        "question": "未来 90 天美国高收益债利差（USHY）是否走阔到 4pp 以上：利率高位下的再融资压力会否引发违约周期",
        "slug": "credit-financial-conditions-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "credit"
    },
    {
        "question": "未来 90 天美国关税与出口管制是否升级：中美贸易摩擦与地缘冲突通过人民币汇率、油价和供应链转移对亚洲经济体的冲击",
        "slug": "tariffs-trade-geopolitics-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "trade_geo"
    }
]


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


def main():
    args = sys.argv[1:]
    if args and args[0] == "--replenish":
        n = int(args[1]) if len(args) > 1 else 5
        path = os.path.join(HERE, "questions.json")
        added = replenish(path, n=n)
        print("新增 %d 题：" % len(added))
        for q in added:
            print("  %s | %s" % (q.get("slug"), (q.get("question") or "")[:80]))
        return 0 if added else 2
    path = args[0] if args else os.path.join(HERE, "questions.json")
    if not os.path.exists(path):
        jsonio.dump_json(path, {"questions": QUESTIONS}, indent=1)
        print(f"created {path} with {len(QUESTIONS)} questions", flush=True)
        return 0
    return decide.run_questions(path)


if __name__ == "__main__":
    sys.exit(main())