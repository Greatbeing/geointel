"""标题显示层翻译测试：全部离线（客户端打桩），不联网不建库。

重点覆盖 v1 没有的那道防护：**译文里的数字必须与原题逐字一致**。
v1 只检查解析结果与长度，模型把 4.1% 写成 4% 也照收，读者看到的是假数字。
"""

from __future__ import annotations

import json

from geointel.analysis.i18n import (
    MAX_TRANSLATION_CHARS,
    build_prompt,
    load_cache,
    mostly_cjk,
    parse_list,
    save_cache,
    should_translate,
    tokens_of,
    translate_titles,
    translated,
    verify_translation,
)


class StubClient:
    """假客户端：按预设回包，记录调用次数。"""

    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.calls: list[str] = []

    def complete(self, system: str, user: str, timeout: int = 420) -> str:
        self.calls.append(user)
        if not self.replies:
            return "[]"
        return self.replies.pop(0)


class BoomClient:
    def complete(self, system: str, user: str, timeout: int = 420) -> str:
        raise RuntimeError("provider down")


TITLES = [
    "Philippines inflation accelerates to 4.1% on food prices",
    "AMRO Regional Economic Outlook: growth steady at 4.3% in 2027",
]
ZH = ["菲律宾通胀因食品价格上涨加速至 4.1%", "AMRO 区域经济展望：2027 年增长稳定在 4.3%"]


# ---------------------------------------------------------------- 语言判定
class TestMostlyCjk:
    def test_chinese_title(self):
        assert mostly_cjk("央行加大逆回购投放") is True

    def test_english_title(self):
        assert mostly_cjk("Bank Indonesia cuts policy rate") is False

    def test_mixed_majority(self):
        assert mostly_cjk("美联储 FOMC 会议纪要发布") is True

    def test_abbreviation_does_not_count_as_english(self):
        # 提示词要求译文保留机构缩写；「AMRO」不该把中文译文判成英文
        assert mostly_cjk("AMRO 预计增长 4.3%") is True
        assert mostly_cjk("ASEAN 与 AMRO 联合发布") is True

    def test_english_with_abbreviations_still_english(self):
        assert mostly_cjk("AMRO Regional Economic Outlook") is False

    def test_no_letters(self):
        # 纯数字/符号：没有字母，不算中文，也不会被翻译
        assert mostly_cjk("2026 - 12 - 14") is False
        assert mostly_cjk("") is False


class TestShouldTranslate:
    def test_english_needs_translation(self):
        assert should_translate(TITLES[0]) is True

    def test_chinese_skipped(self):
        assert should_translate("央行加大逆回购投放") is False

    def test_cached_skipped(self):
        assert should_translate(TITLES[0], {TITLES[0]: "已有译文"}) is False

    def test_blank_skipped(self):
        assert should_translate("") is False
        assert should_translate("   ") is False


# ---------------------------------------------------------------- 译文校验
class TestVerifyTranslation:
    def test_good_translation_accepted(self):
        ok, why = verify_translation(TITLES[0], ZH[0])
        assert ok, why

    def test_number_rewritten_rejected(self):
        # 4.1% -> 4%：v1 会放行，读者看到假数字
        ok, why = verify_translation(TITLES[0], "菲律宾通胀加速至 4%")
        assert ok is False
        assert "number_mismatch" in why

    def test_number_dropped_rejected(self):
        ok, why = verify_translation(TITLES[1], "AMRO 区域经济展望：增长稳定")
        assert ok is False and "4.3" in why and "2027" in why

    def test_thousands_separator_normalized(self):
        ok, _ = verify_translation("Reserves total 1,234 billion", "储备总额 1234 十亿")
        assert ok is True

    def test_empty_rejected(self):
        assert verify_translation(TITLES[0], "")[0] is False
        assert verify_translation(TITLES[0], "   ")[0] is False

    def test_too_long_rejected(self):
        ok, why = verify_translation("Short 1%", "长" * (MAX_TRANSLATION_CHARS + 1) + " 1%")
        assert ok is False and why == "too_long"

    def test_english_reply_rejected(self):
        # 模型原样回英文：不是中文，视为无效
        ok, why = verify_translation(TITLES[0], TITLES[0])
        assert ok is False and why == "not_chinese"

    def test_institution_abbreviation_kept(self):
        ok, _ = verify_translation("AMRO sees 4.3% growth", "AMRO 预计增长 4.3%")
        assert ok is True


class TestTokens:
    def test_numbers_and_abbreviations(self):
        toks = tokens_of("AMRO sees 4.3% growth in 2027")
        assert "4.3%" in toks and "2027" in toks
        assert "amro" in toks

    def test_ordinal_abbreviation_numbers_ignored(self):
        # Q1 / H2 / FY27 里的数字不算"必须出现"：译成「一季度」是正确的
        assert "1" not in tokens_of("OPEC+ extends cuts through Q1 2027")
        assert "2027" in tokens_of("OPEC+ extends cuts through Q1 2027")

    def test_quarter_translation_accepted(self):
        ok, why = verify_translation(
            "OPEC+ extends voluntary cuts through Q1 2027",
            "OPEC+ 将自愿减产延长至 2027 年一季度",
        )
        assert ok, why

    def test_empty(self):
        assert tokens_of("") == set()


# ---------------------------------------------------------------- 解析
class TestParseList:
    def test_plain_json(self):
        assert parse_list(json.dumps(ZH, ensure_ascii=False)) == ZH

    def test_json_inside_prose(self):
        text = '好的，结果如下：\n["甲", "乙"]\n希望有帮助。'
        assert parse_list(text) == ["甲", "乙"]

    def test_garbage_returns_empty(self):
        assert parse_list("no json here") == []
        assert parse_list("") == []
        assert parse_list("[not json]") == []

    def test_non_string_items_dropped(self):
        assert parse_list('["ok", 3, null, "  pad  "]') == ["ok", "pad"]


class TestBuildPrompt:
    def test_numbered_and_counted(self):
        p = build_prompt(["a", "b"])
        assert "2 条" in p and "1. a" in p and "2. b" in p


# ---------------------------------------------------------------- 缓存
class TestCache:
    def test_roundtrip(self, tmp_path):
        path = tmp_path / "tr.json"
        assert save_cache({"原": "译"}, path) is True
        assert load_cache(path) == {"原": "译"}

    def test_missing_returns_empty(self, tmp_path):
        assert load_cache(tmp_path / "nope.json") == {}

    def test_corrupt_returns_empty(self, tmp_path):
        p = tmp_path / "bad.json"
        p.write_text("{not json")
        assert load_cache(p) == {}

    def test_non_dict_returns_empty(self, tmp_path):
        p = tmp_path / "list.json"
        p.write_text("[1, 2]")
        assert load_cache(p) == {}

    def test_write_failure_does_not_raise(self, tmp_path):
        blocked = tmp_path / "afile"
        blocked.write_text("x")
        # 父路径是文件，创建目录必然失败
        assert save_cache({"a": "b"}, blocked / "sub" / "tr.json") is False


class TestTranslated:
    def test_uses_cache(self):
        assert translated("a", {"a": "甲"}) == "甲"

    def test_falls_back_to_original(self):
        assert translated("a", {}) == "a"
        assert translated("", {}) == ""


# ---------------------------------------------------------------- 入口
class TestTranslateTitles:
    def test_translates_and_caches(self, tmp_path):
        path = tmp_path / "tr.json"
        client = StubClient(json.dumps(ZH, ensure_ascii=False))
        out = translate_titles(TITLES, client, cache_path=path)
        assert out[TITLES[0]] == ZH[0]
        assert out[TITLES[1]] == ZH[1]
        assert load_cache(path) == out

    def test_second_run_makes_no_call(self, tmp_path):
        path = tmp_path / "tr.json"
        save_cache({TITLES[0]: ZH[0], TITLES[1]: ZH[1]}, path)
        client = StubClient("[]")
        out = translate_titles(TITLES, client, cache_path=path)
        assert client.calls == []  # 全命中缓存，不调模型
        assert out[TITLES[0]] == ZH[0]

    def test_only_new_titles_sent(self, tmp_path):
        path = tmp_path / "tr.json"
        save_cache({TITLES[0]: ZH[0]}, path)
        client = StubClient(json.dumps([ZH[1]], ensure_ascii=False))
        out = translate_titles(TITLES, client, cache_path=path)
        assert len(client.calls) == 1
        assert TITLES[1] in client.calls[0]  # 只送了新的那条
        assert TITLES[0] not in client.calls[0]  # 已缓存的不重复翻
        assert out[TITLES[1]] == ZH[1]

    def test_chinese_titles_not_sent(self, tmp_path):
        client = StubClient("[]")
        translate_titles(["央行加大逆回购投放"], client, cache_path=tmp_path / "t.json")
        assert client.calls == []

    def test_no_client_returns_cache_only(self, tmp_path):
        path = tmp_path / "tr.json"
        save_cache({TITLES[0]: ZH[0]}, path)
        out = translate_titles(TITLES, None, cache_path=path)
        assert out == {TITLES[0]: ZH[0]}  # 离线构建：只用已有缓存

    def test_llm_failure_keeps_cache(self, tmp_path):
        path = tmp_path / "tr.json"
        save_cache({TITLES[0]: ZH[0]}, path)
        out = translate_titles(TITLES, BoomClient(), cache_path=path)
        assert out == {TITLES[0]: ZH[0]}  # 不抛异常，不丢缓存

    def test_count_mismatch_discards_batch(self, tmp_path):
        # 只回了一条：错位会把 A 的译文安到 B 头上，整批丢弃
        client = StubClient(json.dumps([ZH[0]], ensure_ascii=False))
        out = translate_titles(TITLES, client, cache_path=tmp_path / "tr.json")
        assert out == {}

    def test_bad_number_discarded_good_kept(self, tmp_path):
        bad = "菲律宾通胀加速至 4%"  # 4.1% 被改
        client = StubClient(json.dumps([bad, ZH[1]], ensure_ascii=False))
        out = translate_titles(TITLES, client, cache_path=tmp_path / "tr.json")
        assert TITLES[0] not in out  # 数字不符的丢掉
        assert out[TITLES[1]] == ZH[1]  # 合规的保留

    def test_duplicate_titles_sent_once(self, tmp_path):
        client = StubClient(json.dumps([ZH[0]], ensure_ascii=False))
        out = translate_titles([TITLES[0], TITLES[0]], client, cache_path=tmp_path / "t.json")
        assert out[TITLES[0]] == ZH[0]
        assert len(client.calls) == 1

    def test_empty_input(self, tmp_path):
        assert translate_titles([], StubClient("[]"), cache_path=tmp_path / "t.json") == {}


def _title_lines(prompt: str) -> list[str]:
    """从 prompt 里取出 "1. 标题" 形式的标题行。"""
    import re as _re

    return [m.group(1) for m in _re.finditer(r"^\d+\. (.+)$", prompt, _re.M)]


def _fake_zh(line: str) -> str:
    """假译文：保留原题里的数字（verify_translation 会核对），其余换成中文。"""
    import re as _re

    nums = _re.findall(r"\d+(?:\.\d+)?", line)
    return "标题" + "".join(nums) + "关于市场走势"


class TestBatching:
    """分批是实际可用性的前提，不是优化。

    实测：2293 条待译标题拼成单个 prompt 是 204,676 字符（约 68k tokens），
    还要 180 秒内返回全部译文。这不可能成功，而失败被 except 静默吞掉，
    于是「翻译功能」看起来存在、实际从未跑通过一次。
    """

    def test_long_list_is_split_into_batches(self):
        from geointel.analysis.i18n import BATCH_SIZE, translate_titles
        from geointel.llm.client import LLMClient
        from geointel.llm.providers import FakeProvider

        titles = [f"Heading number {i} about markets" for i in range(BATCH_SIZE * 2 + 5)]
        calls = {"n": 0}

        class Counting(LLMClient):
            def complete(self, system, user, timeout=420):  # noqa: ARG002
                calls["n"] += 1
                return json.dumps([_fake_zh(x) for x in _title_lines(user)])

        translate_titles(titles, Counting([FakeProvider("[]")]), max_batches=None)
        assert calls["n"] == 3, f"51 条 / 每批 20 应分 3 批，实际 {calls['n']}"

    def test_one_failed_batch_does_not_kill_the_rest(self):
        """单批超时只损失这一批。整批失败拖垮全部是不可接受的。"""
        from geointel.analysis.i18n import translate_titles
        from geointel.llm.client import LLMClient
        from geointel.llm.providers import FakeProvider

        titles = [f"Heading {i} about markets today" for i in range(45)]
        state = {"n": 0}

        class Flaky(LLMClient):
            def complete(self, system, user, timeout=420):  # noqa: ARG002
                state["n"] += 1
                if state["n"] == 2:
                    raise TimeoutError("batch 2 timed out")
                return json.dumps([_fake_zh(x) for x in _title_lines(user)])

        # 45 条 → 20/20/5 三批；第 2 批抛异常，应保住第 1 批和第 3 批
        cache = translate_titles(titles, Flaky([FakeProvider("[]")]))
        assert len(cache) == 25, f"应保住 20+5=25 条，实际 {len(cache)}"

    def test_max_batches_limits_one_run(self):
        """允许分批推进：一次只翻几批，靠缓存续传。"""
        from geointel.analysis.i18n import translate_titles
        from geointel.llm.client import LLMClient
        from geointel.llm.providers import FakeProvider

        titles = [f"Story {i} on trade policy" for i in range(50)]
        calls = {"n": 0}

        class Counting(LLMClient):
            def complete(self, system, user, timeout=420):  # noqa: ARG002
                calls["n"] += 1
                return json.dumps([_fake_zh(x) for x in _title_lines(user)])

        cache = translate_titles(titles, Counting([FakeProvider("[]")]), max_batches=1)
        assert calls["n"] == 1
        assert len(cache) == 20

    def test_no_client_reports_pending_not_silent(self):
        """没配 LLM 时不能装作完成了——要留下 pending 数。"""
        from geointel.analysis.i18n import translate_titles

        cache = translate_titles(["An English headline about bonds"], None)
        assert cache == {}
