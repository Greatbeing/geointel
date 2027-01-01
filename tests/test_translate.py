#!/usr/bin/env python3
"""translate.py 测试：批量翻译、缓存复用、LLM 失败降级；_item_rows 显示层译文。

全部离线（chat 打桩），不联网、不建库。
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from render.macro import _item_rows  # noqa: E402
import translate  # noqa: E402


TITLES = [
    "The Philippines: Navigating Today's Shocks, Building Tomorrow's Resilience",
    "Japan: Balancing Monetary Normalization, Fiscal Discipline, and Growth",
]
ZH = ["菲律宾：应对今日冲击，构筑明日韧性", "日本：平衡货币政策正常化、财政纪律与增长"]


class ChatStub:
    def __init__(self, reply=None, raise_exc=None):
        self.reply = reply if reply is not None else json.dumps(ZH, ensure_ascii=False)
        self.raise_exc = raise_exc
        self.calls = []

    def __call__(self, prompt, system=None, model=None, timeout=None, max_tokens=None):
        self.calls.append(prompt)
        if self.raise_exc:
            raise self.raise_exc
        return self.reply


class _QuietLogs(unittest.TestCase):
    """translate 每批都会打 INFO 日志；压到 off 免得污染 CI 输出。"""

    def setUp(self):
        env = mock.patch.dict(os.environ, {"GEOINTEL_LOG_LEVEL": "off"})
        env.start()
        self.addCleanup(env.stop)


class TranslateTitlesTest(_QuietLogs):
    def test_translates_and_caches(self):
        with tempfile.TemporaryDirectory() as d:
            cache = os.path.join(d, "translations.json")
            stub = ChatStub()
            got = translate.translate_titles(TITLES, cache_path=cache, chat=stub)
            self.assertEqual(got, dict(zip(TITLES, ZH)))
            self.assertEqual(len(stub.calls), 1)  # 一次调用翻完整批
            # 缓存落盘且可重读
            self.assertEqual(translate.load_cache(cache), dict(zip(TITLES, ZH)))
            # 第二次：全命中缓存，不再调 LLM
            stub2 = ChatStub()
            got2 = translate.translate_titles(TITLES, cache_path=cache, chat=stub2)
            self.assertEqual(got2, dict(zip(TITLES, ZH)))
            self.assertEqual(stub2.calls, [])

    def test_llm_failure_degrades_to_english(self):
        with tempfile.TemporaryDirectory() as d:
            cache = os.path.join(d, "translations.json")
            stub = ChatStub(raise_exc=RuntimeError("gateway down"))
            got = translate.translate_titles(TITLES, cache_path=cache, chat=stub)
            self.assertEqual(got, {})
            self.assertFalse(os.path.exists(cache))  # 失败不写缓存

    def test_count_mismatch_not_cached(self):
        with tempfile.TemporaryDirectory() as d:
            cache = os.path.join(d, "translations.json")
            stub = ChatStub(reply=json.dumps(["只有一条"]))
            got = translate.translate_titles(TITLES, cache_path=cache, chat=stub)
            self.assertEqual(got, {})
            self.assertFalse(os.path.exists(cache))

    def test_chinese_titles_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            cache = os.path.join(d, "translations.json")
            stub = ChatStub()
            got = translate.translate_titles(["东盟发布宏观经济展望"], cache_path=cache, chat=stub)
            self.assertEqual(got, {})
            self.assertEqual(stub.calls, [])  # 中文标题不进翻译批次

    def test_model_junk_around_json_still_parsed(self):
        with tempfile.TemporaryDirectory() as d:
            cache = os.path.join(d, "translations.json")
            stub = ChatStub(reply="好的，译文如下：\n%s\n以上。" % json.dumps(ZH, ensure_ascii=False))
            got = translate.translate_titles(TITLES, cache_path=cache, chat=stub)
            self.assertEqual(got, dict(zip(TITLES, ZH)))


class ItemRowsTranslationTest(unittest.TestCase):
    def _it(self, title):
        return {"title": title, "link": "https://example.org/a", "source": "amro-main",
                "published": "2026-12-09T00:00:00Z"}

    def test_translated_title_shown_with_original_in_hover(self):
        tr = {TITLES[0]: ZH[0]}
        out = _item_rows([self._it(TITLES[0])], tr)
        self.assertIn(ZH[0], out)                       # 正文显示中文
        self.assertIn('title="%s"' % TITLES[0].replace("'", "&#x27;"), out)  # 原题进悬停
        self.assertNotIn("lang=\"en\"", out)            # 译文不再按英文排版

    def test_untranslated_keeps_english_and_lang_attr(self):
        out = _item_rows([self._it(TITLES[1])], {})
        self.assertIn(TITLES[1], out)
        self.assertIn('lang="en"', out)


# ---- 以下为「分批 + 译文校验」的回归（实现取自 PR #68 analysis/i18n.py）----

import re  # noqa: E402


def _echo_stub(fail_on=None, translate=None):
    translate_tokens = __import__("translate").tokens_of
    """按 prompt 里的条目数返回等长数组；可指定第 N 次调用抛错。"""
    def chat(prompt, system=None, model=None, timeout=None, max_tokens=None):
        titles = re.findall(r"^\d+\. (.+)$", prompt, re.M)
        chat.calls.append(len(titles))
        if fail_on is not None and len(chat.calls) == fail_on:
            raise RuntimeError("batch boom")
        out = []
        for i, t in enumerate(titles, 1):
            if translate:
                out.append(translate(t, i))
            else:
                # 默认译文保留原题数字：新的数字校验会（正确地）拒掉改了数字的译文，
                # 桩数据必须守规矩，否则测的是桩而不是被测逻辑
                nums, _ = translate_tokens(t)
                out.append(("译文%d" % i) + ((" " + " ".join(sorted(nums))) if nums else ""))
        return json.dumps(out, ensure_ascii=False)
    chat.calls = []
    return chat


EN = ["Fed holds rates as inflation cools %d" % i for i in range(1, 46)]


class VerifyTranslationTest(unittest.TestCase):
    def test_accepts_faithful_translation(self):
        ok, why = translate.verify_translation(
            "GDP grows 4.1% in 2026", "2026 年 GDP 增长 4.1%")
        self.assertTrue(ok, why)

    def test_rejects_changed_number(self):
        # 4.1% 被译成 4% 是事实层面的错误，不是风格问题
        ok, why = translate.verify_translation("GDP grows 4.1%", "GDP 增长 4%")
        self.assertFalse(ok)
        self.assertTrue(why.startswith("number_mismatch"))

    def test_thousand_separator_normalized(self):
        # 1,234 与 1234 是同一个值；顺带验证量级换算走的是同一条路
        ok, why = translate.verify_translation("1,200 jobs added", "新增 1200 个岗位")
        self.assertTrue(ok, why)
        ok, why = translate.verify_translation("loan of 1,200 million", "12 亿美元贷款")
        self.assertTrue(ok, why)

    def test_rejects_empty_and_too_long(self):
        self.assertEqual(translate.verify_translation("x", "")[1], "empty")
        ok, why = translate.verify_translation("x", "中" * 300)
        self.assertFalse(ok)
        self.assertEqual(why, "too_long")

    def test_rejects_english_output(self):
        ok, why = translate.verify_translation("Fed holds rates", "Fed holds rates")
        self.assertFalse(ok)
        self.assertEqual(why, "not_chinese")

    def test_abbreviation_does_not_break_cjk_ratio(self):
        # 剔掉 AMRO 之后剩下的都是中文，不能因为开头有缩写就判成不是中文
        ok, why = translate.verify_translation(
            "AMRO sees 4.3% growth in 2026", "AMRO 预计 2026 年增长 4.3%")
        self.assertTrue(ok, why)

    def test_ordinal_abbreviation_numbers_ignored(self):
        # Q1 译成「一季度」时数字 1 消失，这是正确译文，不能误杀
        ok, why = translate.verify_translation(
            "Q1 GDP growth beats forecasts", "一季度 GDP 增长超出预期")
        self.assertTrue(ok, why)

    def test_million_converted_to_wan_is_accepted(self):
        # 中文把 million 换算成万：$30 Million 的正确译法是「3000 万美元」，
        # 按字面比数字会误杀。生产实测有 12 条这种误杀。
        ok, why = translate.verify_translation(
            "ADB approves $30 Million financing", "亚行批准 3000 万美元融资")
        self.assertTrue(ok, why)

    def test_billion_converted_to_yi_is_accepted(self):
        ok, why = translate.verify_translation(
            "$650 Million loan to the Philippines", "向菲律宾提供 6.5 亿美元贷款")
        self.assertTrue(ok, why)

    def test_trillion_converted_to_wanyi_is_accepted(self):
        ok, why = translate.verify_translation(
            "assets hit $2 trillion", "资产规模达 2 万亿美元")
        self.assertTrue(ok, why)

    def test_magnitude_mismatch_still_rejected(self):
        # 30 million 译成 30 万是数量级错误，必须拒
        ok, why = translate.verify_translation(
            "ADB approves $30 Million financing", "亚行批准 30 万美元融资")
        self.assertFalse(ok)
        self.assertTrue(why.startswith("number_mismatch"))

    def test_scale_aliases_accepted(self):
        # 生产审计里被误杀的真实写法：trln / B 后缀
        ok, why = translate.verify_translation(
            "SOEs to invest 1.1 trln yuan in 2026", "国企计划 2026 年投资 1.1 万亿元研发")
        self.assertTrue(ok, why)
        ok, why = translate.verify_translation(
            "AIIB agrees $1.6B climate financing", "亚投行同意 16 亿美元气候融资")
        self.assertTrue(ok, why)

    def test_chinese_numerals_accepted(self):
        # 中文把序数与量词写成汉字：5th→第五届、4-month→四个月。
        # 只比阿拉伯数字会把这些正确译文判成漏数字（生产审计里 3 条）。
        ok, why = translate.verify_translation(
            "Opening Remarks at the 5th AMRO Forum", "在第五届 AMRO 论坛上的开幕致辞")
        self.assertTrue(ok, why)
        ok, why = translate.verify_translation(
            "Yen hits 4-month low against dollar", "日元兑美元跌至四个月低点")
        self.assertTrue(ok, why)
        ok, why = translate.verify_translation(
            "Yuan's 4-year high", "人民币升至四年新高")
        self.assertTrue(ok, why)

    def test_cn_to_int(self):
        self.assertEqual(translate._cn_to_int("四"), 4)
        self.assertEqual(translate._cn_to_int("十五"), 15)
        self.assertEqual(translate._cn_to_int("二十"), 20)
        self.assertEqual(translate._cn_to_int("一百二十"), 120)

    def test_values_normalizes_magnitude(self):
        self.assertEqual(translate._values("30 Million"), translate._values("3000 万"))
        self.assertEqual(translate._values("2 trillion"), translate._values("2 万亿"))

    def test_tokens_of_ignores_digits_after_letters(self):
        nums, words = translate.tokens_of("Q1 FY27 growth 4.1% amro")
        self.assertEqual(nums, {"4.1%"})
        self.assertIn("growth", words)


class BatchingTest(_QuietLogs):
    def _run(self, titles, **kw):
        d = tempfile.mkdtemp()
        cache = os.path.join(d, "translations.json")
        got = translate.translate_titles(titles, cache_path=cache, **kw)
        return got, cache

    def test_long_backlog_is_split(self):
        stub = _echo_stub()
        got, cache = self._run(EN, chat=stub)
        self.assertEqual(stub.calls, [20, 20, 5])      # 45 条 → 3 批
        self.assertEqual(len(got), 45)
        self.assertEqual(len(translate.load_cache(cache)), 45)  # 每批落盘

    def test_one_failed_batch_keeps_the_rest(self):
        stub = _echo_stub(fail_on=2)
        got, _ = self._run(EN, chat=stub)
        self.assertEqual(len(stub.calls), 3)           # 第 2 批失败不中断后续
        self.assertEqual(len(got), 25)                 # 20 + 5，只损失中间一批

    def test_max_batches_limits_calls(self):
        stub = _echo_stub()
        got, _ = self._run(EN, chat=stub, max_batches=1)
        self.assertEqual(len(stub.calls), 1)
        self.assertEqual(len(got), 20)

    def test_pure_numeric_titles_not_sent(self):
        stub = _echo_stub()
        got, _ = self._run(["2026-12-14", "12/14", "---"], chat=stub)
        self.assertEqual(stub.calls, [])               # 不含字母，不必翻译
        self.assertEqual(got, {})

    def test_partial_acceptance_only_caches_good_ones(self):
        def tr(t, i):
            return "GDP 增长 4%" if i == 1 else "译文%d" % i
        stub = _echo_stub(translate=tr)
        got, cache = self._run(["GDP grows 4.1% in 2026", "Fed holds rates"],
                               chat=stub)
        self.assertEqual(len(stub.calls), 1)
        # 数字被改的那条记为 ""（试过、不合格 → 显示英文、不再重试）
        self.assertEqual(got, {"GDP grows 4.1% in 2026": "", "Fed holds rates": "译文2"})
        self.assertEqual(translate.load_cache(cache),
                         {"GDP grows 4.1% in 2026": "", "Fed holds rates": "译文2"})

    def test_all_rejected_marked_and_not_retried(self):
        # 被拒的标题记空串（试过、不合格）：显示层退回英文，且下一轮不再重试，
        # 否则每轮建站都会为这几十条白烧 token。
        def tr(_t, i):
            return "英文 unchanged %d" % i
        stub = _echo_stub(translate=tr)
        got, cache = self._run(["Fed holds rates", "ECB cuts rates"], chat=stub)
        self.assertEqual(got, {"Fed holds rates": "", "ECB cuts rates": ""})
        stub2 = _echo_stub()
        translate.translate_titles(["Fed holds rates", "ECB cuts rates"],
                                   cache_path=cache, chat=stub2)
        self.assertEqual(stub2.calls, [])          # 不再重试

    def test_llm_failure_leaves_no_marker(self):
        # 与「被拒」区分：LLM 挂了不算试过，下轮应该再试
        stub = ChatStub(raise_exc=RuntimeError("gateway down"))
        got, cache = self._run(TITLES, chat=stub)
        self.assertEqual(got, {})
        self.assertFalse(os.path.exists(cache))


if __name__ == "__main__":
    unittest.main()
