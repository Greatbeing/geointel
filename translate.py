#!/usr/bin/env python3
"""translate.py — 宏观研究板块英文标题的显示层翻译。

原则：
- 只做显示层翻译，不改事实、不增删信息；原题永远保留在链接 title 属性与
  原始材料里，读者可悬停核对。
- 翻译结果缓存进 out/translations.json（随仓库提交），同一标题不重译；
- LLM 不可用或返回损坏时，只影响新标题（保持英文显示），绝不让建站失败
  ——宁缺毋滥，和触发告警同一套纪律。

用法（render.build_amro 内部调用）：
  from translate import translate_titles
  tr = translate_titles([it.get("title") for it in items])
"""
import json
import log
import os
import re

import llm

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_PATH = os.path.join(HERE, "out", "translations.json")

SYSTEM = (
    "你是新闻标题翻译器。把给定的英文标题逐条译成简体中文，严格只译不改："
    "数字、百分比、货币、机构缩写（AMRO、IMF、AIIB、ADB 等）保留原文；"
    "不解释、不扩写、不加引号。输出 JSON 数组，顺序与输入一致，"
    "每项是一个字符串（对应输入的译文），不要输出别的内容。"
)


def _mostly_cjk(t):
    letters = [c for c in (t or "") if c.isalpha()]
    if not letters:
        return False
    return sum(1 for c in letters if "\u4e00" <= c <= "\u9fff") / len(letters) > 0.5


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
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=0, sort_keys=True)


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


def translate_titles(titles, cache_path=CACHE_PATH, chat=None):
    """批量翻译标题（带缓存）。返回 {原题: 中文} 映射，含全部历史缓存。

    只翻缓存里没有、且不是以中文为主的标题；一次 LLM 调用翻完这批。
    chat 可注入（测试用），默认 llm.chat。
    """
    chat = chat or llm.chat
    cache = load_cache(cache_path)
    todo, seen = [], set()
    for t in titles or []:
        t = (t or "").strip()
        if not t or t in cache or t in seen or _mostly_cjk(t):
            continue
        seen.add(t)
        todo.append(t)
    if todo:
        prompt = ("把下面 %d 条英文标题译成简体中文，输出 JSON 字符串数组"
                  "（顺序一致，只要译文）：\n%s"
                  % (len(todo), "\n".join("%d. %s" % (i, t)
                                          for i, t in enumerate(todo, 1))))
        try:
            got = _parse_list(chat(prompt, system=SYSTEM, max_tokens=8000))
        except Exception:  # noqa: BLE001 — LLM 挂了不影响建站
            got = []
        n = 0
        if len(got) == len(todo):
            for t, zh in zip(todo, got):
                if zh and len(zh) <= 200:
                    cache[t] = zh
                    n += 1
        if n:
            try:
                save_cache(cache, cache_path)
            except Exception as exc:  # noqa: BLE001 — 缓存写失败只影响下次重译
                log.warn("translate.cache_write_failed", error=str(exc)[:200])
    return cache


if __name__ == "__main__":
    import sys
    _titles = [ln.strip() for ln in sys.stdin if ln.strip()]
    _map = translate_titles(_titles)
    for _t in _titles:
        print("%s => %s" % (_t, _map.get(_t) or "(未译)"))
