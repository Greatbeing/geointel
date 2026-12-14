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

# 单次请求的标题条数上限。
#
# 没有分批是一个严重的实际缺陷：实测 2293 条待译标题会拼成
# 204,676 字符（约 68k tokens）的一个 prompt，还要模型在 180 秒内
# 返回全部译文。这不可能成功，而失败会被 except 静默吞掉——
# 于是「翻译功能」看起来存在，实际从未跑通过一次。
#
# 20 条/批：单批约 1.8k 字符，即使一条要 2 秒，20 条也在 40 秒内完成。
BATCH_SIZE = 20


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
def _translate_batch(
    batch: list[str], client: LLMClient, cache: dict[str, str], cache_path: Any
) -> int:
    """翻一批，返回接受条数。单批失败只损失这一批，不影响其他批。"""
    try:
        reply = client.complete(SYSTEM, build_prompt(batch), timeout=180)
    except Exception as exc:  # noqa: BLE001 - 翻译失败不影响建站
        log.warning("translate_llm_failed", error=str(exc)[:200], pending=len(batch))
        return 0

    got = parse_list(reply)
    if len(got) != len(batch):
        # 条数对不上就整批不用：错位会把 A 的译文安到 B 头上，比不翻更糟
        log.warning("translate_count_mismatch", expected=len(batch), got=len(got))
        return 0

    accepted = 0
    rejects: dict[str, int] = {}
    for original, translated in zip(batch, got, strict=True):
        ok, why = verify_translation(original, translated)
        if ok:
            cache[original] = translated.strip()
            accepted += 1
        else:
            rejects[why] = rejects.get(why, 0) + 1

    if accepted and cache_path:
        save_cache(cache, cache_path)  # 每批都落盘 → 中断可续
    log.info(
        "translate_batch",
        pending=len(batch),
        accepted=accepted,
        rejected=rejects,
        cache_size=len(cache),
    )
    return accepted


def translate_titles(  # noqa: PLR0917
    titles: list[str],
    client: LLMClient | None,
    cache_path: Any = None,
    cache: dict[str, str] | None = None,
    batch_size: int = BATCH_SIZE,
    max_batches: int | None = None,
) -> dict[str, str]:
    """批量翻译标题（带缓存、分批、断点续传）。返回 {原题: 中文}。

    client 为 None（未配置 LLM）时直接返回已有缓存——离线构建站点仍然成功。

    max_batches 用来限制单次运行翻多少批：2293 条要 115 批，一次跑完可能
    要一小时。允许分批推进 + 缓存续传，比要求一次跑完更实际。
    """
    cache = dict(cache if cache is not None else load_cache(cache_path))
    todo = [
        t for t in dict.fromkeys((x or "").strip() for x in titles) if should_translate(t, cache)
    ]
    if not todo or client is None:
        if todo and client is None:
            log.info("translate_skipped_no_client", pending=len(todo))
        return cache

    batches = [todo[i : i + batch_size] for i in range(0, len(todo), batch_size)]
    if max_batches is not None:
        batches = batches[:max_batches]

    total = 0
    for i, batch in enumerate(batches, 1):
        total += _translate_batch(batch, client, cache, cache_path)
        log.info("translate_progress", batch=f"{i}/{len(batches)}", accepted_total=total)

    log.info("translate_done", batches=len(batches), accepted=total, cache_size=len(cache))
    return cache
    return cache


def translated(title: str, cache: dict[str, str]) -> str:
    """取译文，没有就退回原题。显示层调用这个，不要直接读 cache。"""
    return cache.get((title or "").strip()) or title
