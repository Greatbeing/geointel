#!/usr/bin/env python3
"""决策备忘录提示词接地规则测试（只测 TEMPLATE 文本与 build_prompt 拼接）。

覆盖本轮针对备忘录正文的四类问题：
- §3/§5/§9 的金额、百分比、bp 必须紧跟 [n] 或标注「（估计）」，选项金额只写区间；
- 市场数值只能照抄硬数据表，禁止 SOFR+80bp 这类合成报价；
- 决策主体限定为省级主权外贷/转贷项目管理机构，禁止央行/财政部最高层口吻；
- build_prompt 仍按 prev 注入「较上期变化」/「首版」段。

纯标准库：不联网、不调 LLM；store.latest_market 一律 mock，不碰真实库。
"""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import decide  # noqa: E402


class TestTemplateGroundingRules(unittest.TestCase):
    def _rules(self):
        """取「硬规则：」之后的文本：新增规则必须落在硬规则段，而不是散在各节说明里。"""
        self.assertIn("硬规则：", decide.TEMPLATE)
        return decide.TEMPLATE.split("硬规则：", 1)[1]

    def test_template_requires_citation_or_estimate_for_amounts(self):
        rules = self._rules()
        # 三节逐一点名，规则才能逐节执行
        for section in ("§3 关键不确定性", "§5 选项评估", "§9 历史周期代价对照"):
            self.assertIn(section, rules)
        # 二选一：紧跟材料引用 [n]，或在数字前标注「（估计）」
        self.assertIn("金额 / 百分比 / bp", rules)
        self.assertIn("紧跟材料引用 [n]", rules)
        self.assertIn("在数字前标注「（估计）」", rules)
        # 两头都不满足：改写为定性表述或删去，不得编造精确金额
        self.assertIn("改写为定性表述或删去", rules)
        self.assertIn("不得编造精确金额", rules)
        # 选项金额一律示意性测算：带「（估计）」的区间，禁止单点与个位美元的假精确数
        self.assertIn("示意性测算", rules)
        self.assertIn("必须写成带「（估计）」的区间", rules)
        self.assertIn("禁止单点金额", rules)
        self.assertIn("精确到个位美元", rules)
        # 估计标记口径统一为「（估计）」，不再混用不带括号的旧写法
        self.assertNotIn("「估计」", decide.TEMPLATE)

    def test_template_limits_market_numbers_to_hard_table(self):
        rules = self._rules()
        self.assertIn("只能照抄上方硬数据表", rules)
        self.assertIn("唯一来源", rules)
        self.assertIn("禁止自创合成报价", rules)
        # 典型合成报价样例写进规则，模型才知道边界在哪
        self.assertIn("SOFR+80bp", rules)
        self.assertIn("USD/CNY 6.70-6.80", rules)
        # 「（估计）」不能给自创报价开口子
        self.assertIn("也不得借「（估计）」标注写入自创报价", rules)
        # 旧规则「必须与表一致」保留并合并：同一句不重复堆叠
        self.assertEqual(decide.TEMPLATE.count("必须与表一致"), 1)
        self.assertEqual(rules.count("表里没有的数"), 1)

    def test_template_scopes_decision_actor(self):
        rules = self._rules()
        self.assertIn("省级主权外贷/转贷项目管理机构", rules)
        self.assertIn("借款执行与外债风险管理层面", rules)
        for action in ("定价基准", "货币转换窗口", "提款与承诺费节奏",
                       "对冲比例", "预算风险准备"):
            self.assertIn(action, rules)
        self.assertIn("禁止以央行/财政部最高层口吻发令", rules)
        for bad in ("暂停企业海外放款审批", "向香港窗口提供流动性"):
            self.assertIn(bad, rules)
        # 主体限定只在硬规则写一遍，§1 不再重复
        self.assertEqual(decide.TEMPLATE.count("省级主权外贷"), 1)


class TestBuildPromptDelta(unittest.TestCase):
    ITEMS = [{"source": "adb-news", "published": "2026-12-05T00:00:00Z",
              "title": "ADB climate loan", "summary": "测试摘要",
              "link": "https://example.org/a"}]
    # mock 的硬数据，结构同 store.latest_market()：序列名 → 最新一行
    MARKET = {"DFF": {"series": "DFF", "date": "2026-11-19", "value": 3.88,
                      "source": "FRED"}}

    def _build(self, prev=None):
        with mock.patch.object(decide.store, "latest_market", return_value=self.MARKET):
            if prev is None:
                # 不传 prev：走 build_prompt 的默认参数
                return decide.build_prompt("测试问题？", 90, 30, self.ITEMS)
            return decide.build_prompt("测试问题？", 90, 30, self.ITEMS, prev=prev)

    def test_build_prompt_still_injects_previous_delta(self):
        prev = ("2026-12-08-q1.json",
                {"scenarios": [{"name": "A", "prob": 40}, {"name": "B", "prob": 60}]})
        with_prev = self._build(prev)
        first = self._build()
        # 传 prev：注入上期文件名、上期概率与「较上期变化」要求
        self.assertIn("较上期变化", with_prev)
        self.assertIn("2026-12-08-q1.json", with_prev)
        self.assertIn("A 40%", with_prev)
        self.assertNotIn("首版", with_prev)
        # 不传 prev：只说明是首版，不要求写变化段
        self.assertIn("首版", first)
        self.assertNotIn("较上期变化", first)
        for prompt in (with_prev, first):
            # 上期对照段仍插在「输出顺序硬要求」之前，JSON 块要求仍先于正文结构
            self.assertLess(prompt.index("上期对照"), prompt.index("**输出顺序硬要求**"))
            self.assertLess(prompt.index("**输出顺序硬要求**"),
                            prompt.index("## 1. 问题与边界"))
            # 新规则与 mock 的硬数据随模板一并注入
            self.assertIn("（估计）", prompt)
            self.assertIn("省级主权外贷", prompt)
            self.assertIn("3.88%", prompt)


if __name__ == "__main__":
    unittest.main()
