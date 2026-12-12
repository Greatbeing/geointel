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
import os
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import decide

QUESTIONS = [
    {
        "question": "未来 90 天美联储、欧央行、日央行利率路径与美元/欧元/日元对人民币汇率变动对国际金融组织外币贷款成本及利率货币转换窗口的影响",
        "slug": "ifi-rates-fx-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "fx"
    },
    {
        "question": "未来 90 天世界银行、亚行、亚投行贷款重点投向（气候融资与绿色基建）及采购/环社框架（ESF）规则演变趋势",
        "slug": "mdb-lending-policy-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "fiscal_sovereign"
    },
    {
        "question": "未来 90 天全球利率中枢、主权信用评级与跨境资本流动变化对主权及地方财政外部融资约束的影响",
        "slug": "sovereign-fiscal-external-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "fiscal_sovereign"
    },
    {
        "question": "未来 90 天全球金融条件收紧或分化情景下的外币债务与汇率风险（对照历史紧缩周期代价）与应对",
        "slug": "macro-tightening-cycle-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "credit"
    },
    {
        "question": "未来 90 天美联储、欧央行、日央行、英央行与中国人民银行政策利率决议路径、降息/加息次数及资产负债表（缩表/QT）节奏",
        "slug": "global-policy-rates-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "monetary"
    },
    {
        "question": "未来 90 天美国国债 10 年期收益率、2s10s 利差与德国、日本国债收益率曲线形态（陡峭化或平坦化）及期限溢价变化",
        "slug": "global-yield-curve-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "rates"
    },
    {
        "question": "未来 90 天美国、欧元区、中国 GDP 增长与 CPI 通胀（核心通胀、PCE）走势、经济衰退概率与 PMI 景气变化",
        "slug": "global-growth-inflation-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "growth_inflation"
    },
    {
        "question": "未来 90 天布伦特与 WTI 原油价格、OPEC+ 产量政策、天然气（TTF/Henry Hub）价格及铜等工业金属对通胀的传导",
        "slug": "oil-gas-commodities-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "commodities"
    },
    {
        "question": "未来 90 天美国高收益债信用利差、VIX 波动率与金融条件指数变化，银行信贷收紧与企业违约风险",
        "slug": "credit-financial-conditions-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "credit"
    },
    {
        "question": "未来 90 天美国关税政策、中美贸易摩擦与出口管制、制裁及地缘冲突对全球贸易、供应链与大宗商品的冲击",
        "slug": "tariffs-trade-geopolitics-90d",
        "days": 30,
        "horizon": 90,
        "items": 40,
        "pillar": "trade_geo"
    }
]


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "questions.json")
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as _f:
            json.dump({"questions": QUESTIONS}, _f,
                      ensure_ascii=False, indent=1)
        print(f"created {path} with {len(QUESTIONS)} questions", flush=True)
        return 0
    return decide.run_questions(path)


if __name__ == "__main__":
    sys.exit(main())