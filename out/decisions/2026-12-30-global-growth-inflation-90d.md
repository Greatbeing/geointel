---
question: 未来 90 天美国通胀预期是否脱锚：10 年盈亏平衡通胀（T10YIE）与核心 PCE 同比的走向，以及失业率变化对衰退概率的含义
generated_at: 2026-12-30T01:00:15Z
horizon_days: 90
items_used: 120
---

```json
{
  "scenarios": [
    {"name": "预期锚定、核心通胀渐降（软着陆）", "prob": 35},
    {"name": "供给冲击与粘性通胀并存、预期上漂但未脱锚（无着陆/滞涨倾向）", "prob": 45},
    {"name": "预期脱锚伴随衰退信号显现（硬着陆/滞胀）", "prob": 20}
  ],
  "triggers": [
    {"id": "t1", "description": "10年盈亏平衡通胀持续升破 2.30%", "keywords": ["breakeven", "T10YIE", "inflation expectation"], "keyword_groups": [["T10YIE", "breakeven", "10-year inflation expectation"], ["rise", "above", "exceed", "breach"], ["2.30", "2.3%"]], "exclude_keywords": ["fall", "drop", "decline"], "threshold": 2, "type": "value", "action": "上调情景 B/C 概率，建议增加通胀对冲", "series": "T10YIE", "op": ">=", "threshold": 2.30, "window": 3},
    {"id": "t2", "description": "10年美债收益率持续站上 5.20%", "keywords": ["DGS10", "10-year yield", "Treasury yield"], "keyword_groups": [["10-year", "DGS10", "Treasury yield"], ["above", "exceed", "breach", "top"], ["5.20", "5.2%"]], "exclude_keywords": ["below", "fall", "drop"], "threshold": 2, "type": "value", "action": "重估期限溢价风险，建议缩短久期", "series": "DGS10", "op": ">=", "threshold": 5.20, "window": 3},
    {"id": "t3", "description": "美国高收益债利差扩大至 400bp 以上", "keywords": ["high yield spread", "USHY", "credit spread"], "keyword_groups": [["high yield", "USHY", "credit spread"], ["widen", "expand", "rise", "above"], ["400", "4.00", "400bp"]], "exclude_keywords": ["narrow", "tighten", "fall"], "threshold": 2, "type": "value", "action": "启动衰退应急预案，审查外债敞口", "series": "USHY", "op": ">=", "threshold": 4.00, "window": 5},
    {"id": "t4", "description": "WTI 原油升破 100 美元/桶", "keywords": ["WTI", "crude oil", "oil price"], "keyword_groups": [["WTI", "crude oil", "oil"], ["above", "exceed", "breach", "top"], ["100", "$100"]], "exclude_keywords": ["below", "fall", "drop"], "threshold": 2, "type": "value", "action": "评估供给冲击对核心通胀的二轮传导", "series": "WTI", "op": ">=", "threshold": 100, "window": 3},
    {"id": "t5", "description": "美联储官员密集释放 2027 年继续加息信号", "keywords": ["Fed", "Powell", "FOMC", "rate hike", "2027"], "keyword_groups": [["Fed", "Powell", "FOMC", "Federal Reserve"], ["signal", "indicate", "suggest", "open to"], ["rate hike", "tighten", "hike", "higher for longer"]], "exclude_keywords": ["cut", "ease", "pause", "dovish"], "threshold": 3, "type": "count", "action": "锁定情景 B 为主线，调整提款节奏"},
    {"id": "t6", "description": "中东地缘冲突升级威胁石油供给", "keywords": ["Iran", "Strait of Hormuz", "Middle East", "oil supply"], "keyword_groups": [["Iran", "Strait of Hormuz", "Middle East", "Houthi"], ["attack", "strike", "disrupt", "blockade", "closure"], ["oil supply", "oil export", "shipping", "tanker"]], "exclude_keywords": ["de-escalation", "ceasefire", "diplomacy"], "threshold": 2, "type": "count", "action": "上调情景 C 概率，预留流动性缓冲"},
    {"id": "t7", "description": "中国宣布大规模财政/货币刺激", "keywords": ["China", "PBOC", "NBS", "stimulus", "rate cut", "RRR"], "keyword_groups": [["China", "PBOC", "NBS", "State Council"], ["stimulus", "easing", "rate cut", "RRR cut", "fiscal package"], ["announce", "unveil", "launch", "approve"]], "exclude_keywords": ["unchanged", "hold", "maintain"], "threshold": 2, "type": "count", "action": "下调全球通胀压力预期，利好情景 A"}
  ],
  "confidence": "medium",
  "review_date": "2027-03-28",
  "thesis": {
    "state": "核心 PCE 同比 3.7%（11月），T10YIE 2.18%，失业率 4.0%，2-10 年利差 +19bp，期限溢价 0.90%",
    "priced": "市场定价 2027 年仍有加息（2 年期 4.85% > 联邦基金 4.14%），通胀预期微超锚（T10YIE 2.18%），软着陆（VIX 15.4，高收益利差 3.52pp）",
    "view": "通胀预期正在上漂但未脱锚；地缘供给风险与中国去通胀博弈；增长下行风险被曲线倒挂与期限溢价低估",
    "edge": "市场低估地缘供给冲击概率与中国去通胀溢出，高估软着陆概率；曲线极度扁平（+19bp）与期限溢价 0.90% 隐含增长下行风险溢价不足",
    "chain": [
      "11月核心 PCE 同比 3.7% 创三年新高 [7,92] → 美联储维持 2027 加息预期 [44] → 实际利率偏紧抑制需求",
      "中东/古巴地缘升级 [94,95,73] → 布伦特 93 美元/桶提供通胀下行支撑 → 总体通胀粘性传导至预期 [T10YIE 2.18%]",
      "中国 CPI 仅 0.6% [100-119] → 全球商品去通胀溢出 → 抵消服务业通胀粘性 → 核心 PCE 逐季回落"
    ],
    "drivers": [
      {"variable": "核心 PCE 同比", "series": "PCEPILFE", "range": "3.5-3.8% 维持 → 情景 B；<3.3% → 情景 A；>4.0% → 情景 C", "scenario": "B/A/C"},
      {"variable": "T10YIE", "series": "T10YIE", "range": "2.15-2.30% → 情景 A/B；>2.35% 持续 → 情景 C", "scenario": "A/B/C"},
      {"variable": "失业率", "series": "UNRATE", "range": "4.0-4.2% → 情景 A/B；>4.5% → 情景 C", "scenario": "A/B/C"},
      {"variable": "WTI 原油", "series": "WTI", "range": "80-95 美元 → 情景 A/B；>100 美元持续 → 情景 C", "scenario": "A/B/C"},
      {"variable": "2-10 年利差", "series": "US210", "range": "0 至 +30bp → 情景 B；>+50bp → 情景 A；<0（倒挂） → 情景 C", "scenario": "B/A/C"}
    ]
  },
  "forecasts": [
    {"id": "f1", "question": "2027-01-04 前 T10YIE ≥ 2.25%", "prob": 40, "resolution": {"series": "T10YIE", "op": ">=", "value": 2.25, "date": "2027-01-04"}},
    {"id": "f2", "question": "2027-01-11 前 DGS10 ≥ 5.10%", "prob": 45, "resolution": {"series": "DGS10", "op": ">=", "value": 5.10, "date": "2027-01-11"}},
    {"id": "f3", "question": "2027-01-27 前 VIX ≥ 20", "prob": 35, "resolution": {"series": "VIX", "op": ">=", "value": 20, "date": "2027-01-27"}},
    {"id": "f4", "question": "2027-03-28 前 USHY ≥ 4.00pp", "prob": 40, "resolution": {"series": "USHY", "op": ">=", "value": 4.00, "date": "2027-03-28"}},
    {"id": "f5", "question": "2027-01-27 前 WTI ≥ 95 美元/桶", "prob": 30, "resolution": {"series": "WTI", "op": ">=", "value": 95, "date": "2027-01-27"}}
  ]
}
```

# 未来 90 天美国通胀预期是否脱锚：10 年盈亏平衡通胀（T10YIE）与核心 PCE 同比的走向，以及失业率变化对衰退概率的含义

## 1. 问题与边界
本决策旨在判断未来 90 天（至 2027 年 3 月底）美国通胀预期是否发生**实质性脱锚**（定义为：T10YIE 持续突破 2.35% 且核心 PCE 同比重新加速向 4% 以上），以及该判断对省级主权外贷/转贷项目的**定价基准选择、货币转换窗口安排、提款节奏与对冲比例**的影响。  
不包含：美联储政策利率的具体路径预测、个别债券发行时点选择、企业级信用风险评估。  
**最晚决策点：2027-01-15** —— 此后若仍未锁定 2027 年上半年提款的基准利率与对冲安排，将面临美元融资成本上行 30–50bp（估计）的机会成本，且可能错过 1 月中旬相对平静的发行窗口。

## 2. 已知事实
### 硬数据快照（仅列与本题直接相关项）
| 指标 | 最新值 | 日期 | 来源 |
|---|---|---|---|
| 美联邦基金利率 | 4.14% | 2026-12-28 | FRED |
| 美债 2 年收益率 | 4.85% | 2026-12-28 | FRED |
| 美债 10 年收益率 | 5.04% | 2026-12-28 | FRED |
| 美债 2–10 年利差 | +0.19pp | 2026-12-28 | FRED-derived |
| 美元广义指数 | 125.4 | 2026-12-24 | FRED |
| 核心 PCE 指数 | 131.7 | 2026-11-01 | FRED |
| 10 年盈亏平衡通胀 | 2.18% | 2026-12-29 | FRED |
| 10 年实际利率（TIPS） | 2.87% | 2026-12-28 | FRED |
| 10 年期限溢价（Kim-Wright） | 0.90% | 2026-12-24 | FRED |
| 美国失业率 | 4.0% | 2026-11-01 | FRED |
| WTI 原油 | 86.6 | 2026-12-22 | FRED |
| 美国高收益债利差 | 3.52pp | 2026-12-28 | FRED |
| VIX 波动率 | 15.4 | 2026-12-28 | FRED |

### 关键事实（材料编号对应上方情报列表）
1. 11 月核心 PCE 同比升至 3.7%，创三年新高，超预期 ——（CNBC，2026-12-23）[7]  
2. 路透社：粘性通胀使美联储维持 2027 年加息预期 ——（Reuters，2026-12-23）[44]  
3. 11 月 CPI 同比维持 3.7%，汽油价格下降提供有限缓解 ——（Financial Times，2026-12-10）[89]  
4. 美国对古巴实施军事打击，地缘风险骤升 ——（Al Jazeera，2026-12-28）[94]  
5. 中东局势紧张，欧洲央行因以美对伊冲突推高通胀而加息 ——（Middle East Eye，2026-12-17）[73]  
6. 中国 11 月 CPI 同比仅 0.6%，PPI 5.3%，内需疲软持续 ——（国家统计局，2026-12-09）[120]  
7. 假日季消费同比增长 5%，显示需求韧性 ——（Al Jazeera，2026-12-24）[96]  
8. 美墨贸易协议谈判陷入僵局，关税压力升级 ——（Reuters，2026-12-12）[71]  
9. 美国芯片出口管制扩展至 14 个经济体 ——（The Asian Banker，2026-11-30）[82]  
10. 英国 11 月通胀维持 3.6%，英央行面临加压 ——（The Guardian，2026-12-16）[28]

## 2A. 框架诊断
| 关键变量 | 当前值/状态 | 框架含义 |
|---|---|---|
| 核心 PCE 同比 | 3.7%（2026-11） | 显著高于 2% 目标，菲利普斯曲线斜率仍为正：失业率 4.0% 对应核心通胀上行压力 |
| T10YIE | 2.18%（2026-12-29） | 微超 2% 锚点，但未进入脱锚区间（>2.35%）；市场定价“高位徘徊”而非“失控” |
| 失业率 | 4.0%（2026-11） | 仍低于自然率估计（~4.3%），劳动力市场偏紧，工资-价格螺旋风险存续 |
| 2-10 年利差 | +19bp | 极度扁平，隐含增长放缓预期；若倒挂（
