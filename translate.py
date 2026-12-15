#!/usr/bin/env python3
"""translate.py — 宏观研究板块英文标题的显示层翻译。

原则：
- 只做显示层翻译，不改事实、不增删信息；原题永远保留在链接 title 属性与
  原始材料里，读者可悬停核对。
- 翻译结果缓存进 out/translations.json（随仓库提交），同一标题不重译；
  值为空串表示「试过、但译文没通过校验」——显示层退回英文原题，且不再重试；
- LLM 不可用或返回损坏时，只影响新标题（保持英文显示），绝不让建站失败
  ——宁缺毋滥，和触发告警同一套纪律。

两道改进（实现取自 PR #68 analysis/i18n.py）：

1. **分批**（BATCH_SIZE=20）。原来把所有待译标题拼成一个 prompt，一次调用。
   首次上线或积压上百条时，单请求会到几万 token，模型几乎必然返回不完整，
   而失败又被 except 静默吞掉——功能看起来存在、实际跑不通。
   分批之后单批失败只损失这一批，且每批落盘，中断可续。
2. **译文校验**。原来只查「能解析 + 长度 ≤200」，模型把 4.1% 写成 4% 也照收，
   显示层于是把假数字给读者看。现在要求原题里的每个数字都逐字出现在译文里。

用法（render.build_amro 内部调用）：
  from translate import translate_titles
  tr = translate_titles([it.get("title") for it in items])
"""
import json
import log
import jsonio
import os
import re

import llm

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_PATH = os.path.join(HERE, "out", "translations.json")

# 单条译文的长度上限：标题不是摘要，超过这个长度基本是模型在解释
MAX_TRANSLATION_CHARS = 200

# 单批标题条数。20 条约 1.8k 字符，一次请求几十秒内可完成；
# 既不会因为太长而返回不完整，也不会因为太碎而把调用次数放大。
BATCH_SIZE = 20

SYSTEM = (
    "你是新闻标题翻译器。把给定的英文标题逐条译成简体中文，严格只译不改："
    "数字、百分比、货币、机构缩写（AMRO、IMF、AIIB、ADB 等）保留原文；"
    "不解释、不扩写、不加引号。输出 JSON 数组，顺序与输入一致，"
    "每项是一个字符串（对应输入的译文），不要输出别的内容。"
)

# 机构缩写：判「是不是中文」之前先剔掉，否则「AMRO 预计增长 4.3%」这种
# 正常译文会被判成不是中文。
_ABBREV = re.compile(r"\b[A-Z]{2,}\b")

# 需要守住原样的数字。紧跟字母或数字的整段都不算：Q1 / H2 / FY27 这类序数缩写
# 译成「一季度」「下半年」时数字本来就会消失，当硬约束会误杀正确译文。
_NUM_RE = re.compile(r"(?<![A-Za-z0-9])\d+(?:[.,]\d+)*%?")
_WORD_RE = re.compile(r"[A-Za-z]{2,}")

# 中文把 million/billion 换算成万/亿：$30 Million 的正确译法是「3000 万美元」，
# 不是「30 百万美元」。所以数字不能按字面比，要按**量级**比。
# 生产实测：536 条缓存里有 12 条被判「数字不匹配」，抽查全是这种正确换算。
_SCALE = {
    "万亿": 1e12, "亿": 1e8, "万": 1e4,
    "thousand": 1e3, "k": 1e3, "million": 1e6, "mn": 1e6, "m": 1e6,
    "billion": 1e9, "bn": 1e9, "b": 1e9,
    "trillion": 1e12, "trln": 1e12, "tn": 1e12,
}
# 注意 alternation 顺序：万亿 必须排在 万 前面，否则会先匹配到 万
_AMOUNT_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d+(?:[.,]\d+)*)\s*"
    r"(万亿|亿|万|thousand|million|billion|trillion|trln|bn|tn|mn|k|m|b)(?![A-Za-z])",
    re.I)

# 中文把序数与量词写成汉字：「5th」→「第五届」、「4-month」→「四个月」。
# 只比阿拉伯数字会把这些正确译文判成漏数字，所以先把汉字数字还原成阿拉伯数字。
_CN_DIGIT = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
             "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNIT = {"十": 10, "百": 100, "千": 1000}
_CN_RUN_RE = re.compile(r"[零一二两三四五六七八九十百千]{1,6}")


def _cn_to_int(run):
    """把「十五」「二十」「一百二十」「四」还原成整数；无法解析返回 None。"""
    total, num = 0, 0
    for ch in run:
        if ch in _CN_DIGIT:
            num = _CN_DIGIT[ch]
        elif ch in _CN_UNIT:
            total += (num or 1) * _CN_UNIT[ch]
            num = 0
        else:
            return None
    return total + num


def _arabize(text):
    """把汉字数字替换成阿拉伯数字，便于与英文侧比对。"""
    def repl(m):
        v = _cn_to_int(m.group(0))
        return str(v) if v is not None and v > 0 else m.group(0)
    return _CN_RUN_RE.sub(repl, text or "")


def _values(text):
    """把文本里的数字归一成量级值集合：30 Million 与 3000 万 都是 3e+07。

    用 %.6g 做键，规避浮点尾差（650*1e6 与 6.5*1e8 的二进制表示可能不同）。
    """
    text = _arabize(text)
    out = set()
    masked = text
    for m in _AMOUNT_RE.finditer(text):
        try:
            v = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        out.add("%.6g" % (v * _SCALE[m.group(2).lower()]))
        masked = masked.replace(m.group(0), " ")
    for m in _NUM_RE.finditer(masked):
        try:
            out.add("%.6g" % float(m.group(0).rstrip("%").replace(",", "")))
        except ValueError:
            continue
    return out


def _has_letters(t):
    return any(c.isalpha() for c in (t or ""))


def _mostly_cjk(t, ratio=0.5):
    body = _ABBREV.sub(" ", t or "")
    letters = [c for c in body if c.isalpha()]
    if not letters:
        return False
    return sum(1 for c in letters if "\u4e00" <= c <= "\u9fff") / len(letters) > ratio


def tokens_of(text):
    """抽出要守住的内容：数字集合 + 拉丁词集合。"""
    nums = {m.group(0).replace(",", "") for m in _NUM_RE.finditer(text or "")}
    words = {m.group(0).lower() for m in _WORD_RE.finditer(text or "")}
    return nums, words


def verify_translation(original, translated):
    """译文是否可信。返回 (是否接受, 拒绝原因)。

    数字逐字比对是这里的核心：标题里的数字是读者最可能直接引用的部分，
    4.1% 被译成 4% 是事实层面的错误，不是风格问题。
    """
    if not translated or not translated.strip():
        return False, "empty"
    if len(translated) > MAX_TRANSLATION_CHARS:
        return False, "too_long"
    if not _mostly_cjk(translated):
        return False, "not_chinese"
    missing = _values(original) - _values(translated)
    if missing:
        return False, "number_mismatch:" + ",".join(sorted(missing)[:3])
    return True, ""


def load_cache(path=CACHE_PATH):
    """读缓存；损坏/缺失返回空 dict，不抛异常。"""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:  # noqa: BLE001 — 缓存坏了就当没有，重建
        return {}


def save_cache(cache, path=CACHE_PATH):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    jsonio.dump_json(path, cache, indent=0, sort_keys=True)


def _parse_list(text):
    """从模型输出里抠出 JSON 字符串数组；解析失败返回 []。"""
    m = re.search(r"\[.*\]", text or "", re.S)
    if not m:
        return []
    try:
        arr = json.loads(m.group(0))
    except ValueError:
        return []
    if not isinstance(arr, list):
        return []
    return [str(x).strip() for x in arr if isinstance(x, str) and x.strip()]


def _prompt_for(batch):
    return ("把下面 %d 条英文标题译成简体中文，输出 JSON 字符串数组"
            "（顺序一致，只要译文）：\n%s"
            % (len(batch), "\n".join("%d. %s" % (i, t)
                                     for i, t in enumerate(batch, 1))))


def _translate_batch(batch, chat, cache, cache_path):
    """翻一批，返回接受条数。单批失败只损失这一批。"""
    try:
        got = _parse_list(chat(_prompt_for(batch), system=SYSTEM, max_tokens=8000))
    except Exception as exc:  # noqa: BLE001 — LLM 挂了不影响建站
        log.warn("translate.llm_failed", error=str(exc)[:200], pending=len(batch))
        return 0

    if len(got) != len(batch):
        # 条数对不上就整批不用：错位会把 A 的译文安到 B 头上，
        # 显示层看到的是「每条都译好了」，实际全是错的——比不翻更危险。
        log.warn("translate.count_mismatch", expected=len(batch), got=len(got))
        return 0

    accepted, rejects = 0, {}
    for original, zh in zip(batch, got):
        ok, why = verify_translation(original, zh)
        if ok:
            cache[original] = zh.strip()
            accepted += 1
        else:
            key = why.split(":", 1)[0]
            rejects[key] = rejects.get(key, 0) + 1
            # 记空串表示「试过、被拒」：下次不再重试（模型不会自己变好，
            # 否则每轮建站都会为这几十条白烧 token）。
            # 显示层是 `cache.get(t) or t`，空串自动退回英文原题。
            cache[original] = ""

    if accepted or rejects:
        try:
            save_cache(cache, cache_path)  # 每批落盘 → 中断可续
        except Exception as exc:  # noqa: BLE001 — 缓存写失败只影响下次重译
            log.warn("translate.cache_write_failed", error=str(exc)[:200])
    log.info("translate.batch", pending=len(batch), accepted=accepted,
             rejected=rejects, cache_size=len(cache))
    return accepted


def translate_titles(titles, cache_path=CACHE_PATH, chat=None,
                     batch_size=BATCH_SIZE, max_batches=None):
    """批量翻译标题（带缓存、分批、断点续传）。返回 {原题: 中文}，含全部历史缓存。

    只翻缓存里没有、以英文为主、且确实含字母的标题；
    max_batches 用于限制单次跑几批（积压很多时可以分几次推进）。
    chat 可注入（测试用），默认 llm.chat。
    """
    chat = chat or llm.chat
    cache = load_cache(cache_path)

    todo, seen = [], set()
    for t in titles or []:
        t = (t or "").strip()
        if not t or t in cache or t in seen or _mostly_cjk(t):
            continue
        # 纯数字/符号标题（如 "2026-12-14"）不需要翻译，送进模型只是白烧 token
        if not _has_letters(t):
            continue
        seen.add(t)
        todo.append(t)

    if not todo:
        return cache

    batches = [todo[i:i + batch_size] for i in range(0, len(todo), batch_size)]
    if max_batches is not None:
        batches = batches[:max_batches]

    total = 0
    for idx, batch in enumerate(batches, 1):
        total += _translate_batch(batch, chat, cache, cache_path)
        log.info("translate.progress", batch="%d/%d" % (idx, len(batches)),
                 accepted=total)
    if total:
        log.info("translate.done", batches=len(batches), accepted=total,
                 cache_size=len(cache))
    return cache


if __name__ == "__main__":
    import sys
    _titles = [ln.strip() for ln in sys.stdin if ln.strip()]
    _map = translate_titles(_titles)
    for _t in _titles:
        print("%s => %s" % (_t, _map.get(_t) or "(未译)"))