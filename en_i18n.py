#!/usr/bin/env python3
"""en_i18n.py — English translations for the Chinese-only strings on the English site.

What gets translated (display level only; no facts added or dropped):
  - the latest weekly edition: headline, deck, each J-claim and its falsifier
  - the decision-memo question titles

Cache: out/en_translations.json  {source zh text: English}
Validation: every number in the source must appear verbatim in the translation
(same rule as translate.py). Failures leave the cache untouched; the English
page then falls back to the Chinese original — never breaks the build.

Usage:
  python3 en_i18n.py --refresh      # translate any missing strings
  python3 en_i18n.py --stats
"""
import argparse
import json
import os
import re
import sys

import jsonio
import llm
import log

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_PATH = os.path.join(HERE, "out", "en_translations.json")

SYSTEM = (
    "You are a careful translator for an economics research publication. "
    "Translate the given Simplified Chinese strings into natural, precise English. "
    "Keep every number, percentage, date, series code (e.g. USDJPY, DGS10, VIX) and "
    "citation exactly as in the source. Do not add or drop facts. Output JSON only."
)

BATCH = 12


def load_cache(path=CACHE_PATH):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except OSError as exc:
        log.debug("en_i18n.cache_missing", path=str(path), error=str(exc)[:120])
        return {}
    except ValueError as exc:
        log.warn("en_i18n.cache_corrupt", path=str(path), error=str(exc)[:120])
        return {}


def save_cache(cache, path=CACHE_PATH):
    try:
        jsonio.dump_json(path, cache, indent=1)
    except OSError as exc:
        log.warn("en_i18n.cache_write_failed", path=str(path), error=str(exc)[:160])


def _numbers(s):
    return sorted(set(re.findall(r"\d+(?:\.\d+)?", s or "")))


def translate_batch(texts, chat_json=None, max_tokens=4000, timeout=300):
    """Translate a list of strings -> {source: English} (accepted entries only)."""
    texts = [t for t in texts if isinstance(t, str) and t.strip()]
    if not texts:
        return {}
    chat_json = chat_json or llm.chat_json
    numbered = "\n".join("%d. %s" % (i + 1, t) for i, t in enumerate(texts))
    prompt = (
        "Translate each numbered Simplified Chinese string to English.\n"
        "Rules: keep numbers, dates and series codes verbatim; no commentary; "
        "return JSON {\"items\":[{\"i\":1,\"en\":\"...\"}]} with one item per input.\n\n"
        + numbered
    )

    def _check(data):
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list) or len(items) != len(texts):
            return False, "need %d items" % len(texts)
        seen = set()
        for it in items:
            if not isinstance(it, dict):
                return False, "item must be an object"
            i, en = it.get("i"), str(it.get("en") or "").strip()
            if not isinstance(i, int) or not (1 <= i <= len(texts)) or i in seen:
                return False, "bad index %r" % (i,)
            seen.add(i)
            if not en:
                return False, "empty translation for item %d" % i
            for n in _numbers(texts[i - 1]):
                if n not in en:
                    return False, "number %s missing in item %d" % (n, i)
        return True, ""

    data = chat_json(prompt, system=SYSTEM, check=_check, max_tokens=max_tokens,
                     timeout=timeout, kind="en_i18n")
    out = {}
    for it in data.get("items") or []:
        i = it.get("i")
        if isinstance(i, int) and 1 <= i <= len(texts):
            out[texts[i - 1]] = str(it.get("en") or "").strip()
    return out


def collect_strings():
    """All Chinese-only strings the English pages display."""
    out = []
    try:
        import render
        rows = render._macro_weekly_rows()
        if rows:
            r = rows[0]
            for k in ("thesis", "deck"):
                if r.get(k):
                    out.append(r[k])
    except Exception as exc:  # noqa: BLE001
        log.debug("en_i18n.weekly_strings_failed", error=str(exc)[:160])
    try:
        import macro_journal as mj
        ent = mj.load_journal()
        reports = sorted({e.get("report") for e in ent if e.get("report")})
        if reports:
            latest = reports[-1]
            for e in ent:
                if e.get("report") != latest:
                    continue
                for k in ("claim", "falsify"):
                    if e.get(k):
                        out.append(e[k])
    except Exception as exc:  # noqa: BLE001
        log.debug("en_i18n.journal_strings_failed", error=str(exc)[:160])
    try:
        with open(os.path.join(HERE, "questions.json"), encoding="utf-8") as f:
            qs = json.load(f).get("questions", [])
        for q in qs:
            if q.get("question"):
                out.append(q["question"])
    except (OSError, ValueError) as exc:
        log.debug("en_i18n.questions_failed", error=str(exc)[:160])
    # de-dup, keep order
    return list(dict.fromkeys(s for s in out if isinstance(s, str) and s.strip()))


def refresh(path=CACHE_PATH, strings=None, chat_json=None):
    """Translate anything not in the cache yet. Returns the number of new entries."""
    cache = load_cache(path)
    srcs = strings if strings is not None else collect_strings()
    todo = [s for s in srcs if s and s not in cache]
    n = 0
    for i in range(0, len(todo), BATCH):
        chunk = todo[i:i + BATCH]
        try:
            got = translate_batch(chunk, chat_json=chat_json)
        except Exception as exc:  # noqa: BLE001 — a failed batch must not kill the rest
            log.warn("en_i18n.batch_failed", error=str(exc)[:200])
            continue
        cache.update(got)
        n += len(got)
        save_cache(cache, path)
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(description="English translations for the English site")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--stats", action="store_true")
    a = ap.parse_args(argv)
    if a.refresh:
        n = refresh()
        cache = load_cache()
        print("en_i18n: +%d translated, cache now %d entries" % (n, len(cache)), flush=True)
        return 0
    if a.stats:
        print("cache entries: %d" % len(load_cache()))
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
