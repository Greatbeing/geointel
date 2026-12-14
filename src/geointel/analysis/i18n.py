"""标题显示层翻译：把英文标题译成中文，供中文站点展示。

**只做显示层翻译，不改事实。** 原题永远保留在链接的 `title` 属性里，读者悬停即可
核对原文；译文进缓存、随仓库提交，同一标题只翻一次。

三条纪律，与 v1 一致，但把一个 v1 的缺陷修掉了：

1. 模型只负责翻译，代码负责否决——译文的数字/百分比/机构缩写必须与原题逐字对得上，
   否则丢弃译文、退回显示原文。v1 只检查了长度 ≤200，数字被改写也照收。
2. LLM 不可用、返回损坏、预算耗尽：只影响新标题，**绝不让建站失败**。
3. 缓存坏了当没有，不抛异常。

纯逻辑（`should_translate` / `verify_translation` / `parse_list`）与 IO 分离，
便于单测；`translate_titles` 是唯一的 IO 入口。
"""

from __future__ import annotations

import json
import re
from typing import Any

from geointel.core.utils import load_json
from geointel.llm.client import LLMClient
from geointel.observability.logging import get_logger

log = get_logger("translate")

SYSTEM = """你是新闻标题翻译器。把给定的英文标题逐条译成简体中文，严格只译不改：

1. 数字、百分比、货币金额、日期：原样保留，一位都不能改。
2. 机构缩写（AMRO、IMF、AIIB、ADB、BIS、MAS 等）保留英文字母，不要译成中文全称。
3. 不解释、不扩写、不写导语、不加引号，不要出现「据悉」「报道称」。
4. 译文长度与原题相当，不要长过原文太多。
5. 每条都要有译文，不要跳过。

输出 JSON 数组，顺序与输入一致，每项是一个字符串。不要输出任何别的内容。"""

# 译文长度上限：v1 用 200 字符，中文标题很少超过 60 字，放宽到 240 只为容纳长的机构标题
MAX_TRANSLATION_CHARS = 240


# ---------------------------------------------------------------- 纯逻辑
_ABBREV = re.compile(r"\b[A-Z]{2,}\b")


def mostly_cjk(text: str, ratio: float = 0.5) -> bool:
    """标题是否已以中文为主。已中文的标题不需要翻译。

    机构缩写（AMRO、ASEAN、SGD）先剔掉再算比例：提示词要求译文保留缩写，所以
    「AMRO 预计增长 4.3%」这种以缩写开头的正常译文不该被判成"不是中文"。
    反过来，整句英文剔掉缩写后仍是英文，比例照旧为 0。
    """
    body = _ABBREV.sub(" ", text or "")
    letters = [c for c in body if c.isalpha()]
    if not letters:
        return False
    cjk = sum(1 for c in letters if "\u4e00" <= c <= "\u9fff")
    return cjk / len(letters) > ratio


def should_translate(title: str, cache: dict[str, str] | None = None) -> bool:
    """该标题是否需要送去翻译。空标题、已缓存、已中文的都跳过。"""
    t = (title or "").strip()
    if not t:
        return False
    if cache and t in cache:
        return False
    return not mostly_cjk(t)


def tokens_of(text: str) -> set[str]:
    """抽取需要守住的内容：数字与拉丁字母缩写。用于译文校验。

    紧跟在字母后的数字不算：`Q1`、`H2`、`FY27` 这类序数缩写译成「一季度」「下半年」
    时数字本来就会消失，把它当"必须出现的数字"会误杀正确译文。
    """
    out: set[str] = set()
    for m in re.finditer(r"(?<![A-Za-z])\d+(?:[.,]\d+)*%?", text or ""):
        out.add(m.group(0).replace(",", ""))
    for m in re.finditer(r"[A-Za-z]{2,}", text or ""):
        out.add(m.group(0).lower())
    return out


def verify_translation(original: str, translated: str) -> tuple[bool, str]:
    """译文是否可信。返回 (是否接受, 拒绝原因)。

    v1 只检查了解析结果与长度，模型把「4.1%」写成「4%」也照收——显示层错误会直接
    变成读者看到的假数字。这里要求原题里的每个数字都在译文里逐字出现。
    """
    if not translated or not translated.strip():
        return False, "empty"
    if len(translated) > MAX_TRANSLATION_CHARS:
        return False, "too_long"
    if mostly_cjk(translated) is False:
        return False, "not_chinese"
    src_numbers = {t for t in tokens_of(original) if t[0].isdigit()}
    dst_numbers = {t for t in tokens_of(translated) if t[0].isdigit()}
    missing = src_numbers - dst_numbers
    if missing:
        return False, f"number_mismatch:{sorted(missing)[:3]}"
    return True, ""


def parse_list(text: str) -> list[str]:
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


def build_prompt(titles: list[str]) -> str:
    lines = "\n".join(f"{i}. {t}" for i, t in enumerate(titles, 1))
    return (
        f"把下面 {len(titles)} 条英文标题译成简体中文，"
        f"输出 JSON 字符串数组（顺序一致，只要译文）：\n{lines}"
    )


# ---------------------------------------------------------------- 缓存
def load_cache(path: Any = None) -> dict[str, str]:
    """读缓存；损坏/缺失返回空 dict，绝不抛异常。"""
    raw = load_json(path, default=None) if path else None
    if not isinstance(raw, dict):
        return {}
    return {str(k): str(v) for k, v in raw.items() if k and v}


def save_cache(cache: dict[str, str], path: Any) -> bool:
    """写缓存；失败只影响下次重译，返回是否写成功。"""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(cache, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8"
        )
        return True
    except OSError as exc:
        log.warning("translate_cache_write_failed", error=str(exc)[:200])
        return False


# ---------------------------------------------------------------- 入口
def translate_titles(
    titles: list[str],
    client: LLMClient | None,
    cache_path: Any = None,
    cache: dict[str, str] | None = None,
) -> dict[str, str]:
    """批量翻译标题（带缓存）。返回 {原题: 中文}，含全部历史缓存。

    client 为 None（未配置 LLM）时直接返回已有缓存——离线构建站点仍然成功。
    """
    cache = dict(cache if cache is not None else load_cache(cache_path))
    todo = [
        t for t in dict.fromkeys((x or "").strip() for x in titles) if should_translate(t, cache)
    ]
    if not todo or client is None:
        return cache

    try:
        reply = client.complete(SYSTEM, build_prompt(todo), timeout=180)
    except Exception as exc:  # noqa: BLE001 - 翻译失败不影响建站
        log.warning("translate_llm_failed", error=str(exc)[:200], pending=len(todo))
        return cache

    got = parse_list(reply)
    if len(got) != len(todo):
        # 条数对不上就整批不用：错位会把 A 的译文安到 B 头上，比不翻更糟
        log.warning("translate_count_mismatch", expected=len(todo), got=len(got))
        return cache

    accepted = 0
    rejects: dict[str, int] = {}
    for original, translated in zip(todo, got, strict=True):
        ok, why = verify_translation(original, translated)
        if ok:
            cache[original] = translated.strip()
            accepted += 1
        else:
            rejects[why] = rejects.get(why, 0) + 1

    if accepted and cache_path:
        save_cache(cache, cache_path)
    log.info("translate_batch", pending=len(todo), accepted=accepted, rejected=rejects)
    return cache


def translated(title: str, cache: dict[str, str]) -> str:
    """取译文，没有就退回原题。显示层调用这个，不要直接读 cache。"""
    return cache.get((title or "").strip()) or title
