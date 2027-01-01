#!/usr/bin/env python3
"""geointel — 周度决策备忘录生成器。

输入 questions.json（问题清单），逐条生成决策备忘录，跳过已存在的，
状态写回 questions.json.state.json。用于把「手动挑一个问题」变成「按清单跑」。

questions.json 格式：
  {"questions": [
    {"question": "...", "slug": "fed-hike-90d", "days": 30, "horizon": 90, "items": 40,
     "pillar": "rates", "source": "handwritten"},
    ...
  ]}

source 取值：handwritten（手写种子题）| digest-signal（信号台账晋升，带 signal_id /
created_at / lineage / watch_rule）| llm-replenish（旧路径 LLM 补题，signal_id=None）。

用法：
  run-decide.sh --questions questions.json
"""
import jsonio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from question_pool import replenish  # noqa: E402,F401 — 补题逻辑下沉到 question_pool，保留同名入口

QUESTIONS = [
    {
        "question": "未来 90 天美元兑人民币与美元广义指数的方向：美元相对利差（DFF−ECBDFR、DGS2）能否继续支撑美元，USDCNY 是否突破 7.0，对国际金融组织外币贷款的币种与利率转换时点意味着什么",
        "slug": "ifi-rates-fx-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "fx",
        "source": "handwritten"
    },
    {
        "question": "未来 90 天世界银行、亚行、亚投行的气候与政策性贷款是否加速，以及 ESF/采购规则调整会否实质改变主权借款国的融资成本与准入条件",
        "slug": "mdb-lending-policy-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "fiscal_sovereign",
        "source": "handwritten"
    },
    {
        "question": "未来 90 天全球实际利率（DFII10）与美元走势会否使主要新兴市场的 r−g 转正，哪些主权的总融资需求与评级最先承压",
        "slug": "sovereign-fiscal-external-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "fiscal_sovereign",
        "source": "handwritten"
    },
    {
        "question": "未来 90 天全球金融条件是收紧还是放松：美国高收益利差（USHY）与 VIX 能否维持低位，美元外币债务的再融资窗口是否收窄",
        "slug": "macro-tightening-cycle-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "credit",
        "source": "handwritten"
    },
    {
        "question": "未来 90 天美联储是否再加息：联邦基金利率（DFF）相对泰勒规则与 2 年期美债隐含路径的偏离会如何收敛",
        "slug": "global-policy-rates-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "monetary",
        "source": "handwritten"
    },
    {
        "question": "未来 90 天 10 年期美债收益率（DGS10）是否突破 5%：上行主要来自期限溢价（TP10）还是实际利率（DFII10），2s10s 是陡峭化还是平坦化",
        "slug": "global-yield-curve-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "rates",
        "source": "handwritten"
    },
    {
        "question": "未来 90 天美国通胀预期是否脱锚：10 年盈亏平衡通胀（T10YIE）与核心 PCE 同比的走向，以及失业率变化对衰退概率的含义",
        "slug": "global-growth-inflation-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "growth_inflation",
        "source": "handwritten"
    },
    {
        "question": "未来 90 天布伦特原油是否跌破 60 美元：地缘风险溢价回吐与 OPEC+ 供给政策哪一个主导，对全球通胀的传导有多大",
        "slug": "oil-gas-commodities-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "commodities",
        "source": "handwritten"
    },
    {
        "question": "未来 90 天美国高收益债利差（USHY）是否走阔到 4pp 以上：利率高位下的再融资压力会否引发违约周期",
        "slug": "credit-financial-conditions-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "credit",
        "source": "handwritten"
    },
    {
        "question": "未来 90 天美国关税与出口管制是否升级：中美贸易摩擦与地缘冲突通过人民币汇率、油价和供应链转移对亚洲经济体的冲击",
        "slug": "tariffs-trade-geopolitics-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "trade_geo",
        "source": "handwritten"
    }
]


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
    import decide  # noqa: E402 — 仅 CLI 入口需要；模块级导入会与 questions.main 形成环

    return decide.run_questions(path)


if __name__ == "__main__":
    sys.exit(main())
