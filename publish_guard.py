#!/usr/bin/env python3
"""publish_guard.py — publish.sh 的发布闸门与原子同步。

发布前先校验站点关键入口齐全（index / search.json / kb / en / rubric），
任何一项不达标就中止发布，artifacts 目录保持原状；校验通过后先在 artifacts
同级临时目录里构建完整副本，全部复制成功后再逐项原子替换，避免半成品上线。

用法（publish.sh 内部调用）：
  python3 publish_guard.py --source-root . --art ../geointel-artifacts
  python3 publish_guard.py --source-root . --check-only   # 只校验，不复制
"""
import argparse
import json
import os
import shutil
import sys
import tempfile

DEFAULT_MIN_PAGES = 8
# 关键入口：缺任何一个都会让线上出现 404 或空首页。
REQUIRED_FILES = (
    "index.html",
    "search.json",
    "kb.html",
    "en/index.html",
    "scoring-rubric.md",
)
TREES = ("docs", "out")
FILES = ("scores.jsonl", "forecasts.jsonl", "questions.json.state.json")


def _is_nonempty_file(path):
    try:
        return os.path.isfile(path) and os.path.getsize(path) > 0
    except OSError:
        return False


def _count_pages(docs):
    n = 0
    for _dp, _dirs, files in os.walk(docs):
        n += sum(1 for f in files if f.endswith(".html"))
    return n


def _check_search(path):
    """search.json 必须存在、是合法 JSON 且为数组。"""
    if not _is_nonempty_file(path):
        return False, "search.json 缺失或为空"
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as exc:
        return False, "search.json 不是合法 JSON：%s" % exc
    if not isinstance(data, list):
        return False, "search.json 顶层不是数组"
    return True, ""


def validate_site(docs_dir, min_pages=DEFAULT_MIN_PAGES):
    """校验站点是否可以发布。返回 {ok, errors, pages, missing}，永不抛异常。"""
    errors = []
    missing = []
    docs_dir = os.path.abspath(docs_dir)
    if not os.path.isdir(docs_dir):
        return {"ok": False, "errors": ["docs 目录不存在：%s" % docs_dir],
                "pages": 0, "missing": list(REQUIRED_FILES)}

    for rel in REQUIRED_FILES:
        path = os.path.join(docs_dir, rel)
        if rel == "search.json":
            ok, why = _check_search(path)
            if not ok:
                errors.append(why)
                missing.append(rel)
        elif not _is_nonempty_file(path):
            errors.append("缺少关键入口：%s" % rel)
            missing.append(rel)

    pages = _count_pages(docs_dir)
    if pages < min_pages:
        errors.append("页面数 %d 低于下限 %d" % (pages, min_pages))

    return {"ok": not errors, "errors": errors, "pages": pages, "missing": missing}


def _remove(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.remove(path)


def recover_leftovers(art):
    """清理上次中断留下的临时目录；若目标缺失则用备份恢复，避免半成品残留。"""
    try:
        entries = os.listdir(art)
    except OSError:
        return
    for entry in entries:
        path = os.path.join(art, entry)
        if entry.startswith(".publish-stage-"):
            _remove(path)
        elif entry.startswith(".publish-backup-"):
            rest = entry[len(".publish-backup-"):]
            name, sep, _pid = rest.rpartition("-")
            if not sep or not name:
                continue
            dst = os.path.join(art, name)
            if os.path.lexists(dst):
                _remove(path)
            else:
                os.replace(path, dst)


def _prepare(source_root, stage):
    """把要发布的生成物复制到 stage，返回待替换的顶层名称列表。"""
    names = []
    for name in TREES:
        src = os.path.join(source_root, name)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(stage, name), symlinks=True)
            names.append(name)
    for name in FILES:
        src = os.path.join(source_root, name)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(stage, name))
            names.append(name)
    return names


def _apply(stage, art, names):
    """逐项原子替换；任一失败则回滚已替换项，恢复 artifacts 原状。"""
    applied = []  # [(dst, backup)]
    try:
        for name in names:
            src = os.path.join(stage, name)
            dst = os.path.join(art, name)
            backup = os.path.join(art, ".publish-backup-%s-%d" % (name, os.getpid()))
            _remove(backup)
            if os.path.lexists(dst):
                os.replace(dst, backup)
            else:
                backup = None
            try:
                os.replace(src, dst)
            except OSError:
                if backup:
                    os.replace(backup, dst)
                raise
            applied.append((dst, backup))
    except OSError:
        for dst, backup in reversed(applied):
            try:
                _remove(dst)
                if backup:
                    os.replace(backup, dst)
            except OSError:
                pass
        raise
    finally:
        for _dst, backup in applied:
            if backup:
                _remove(backup)


def publish(source_root, art, min_pages=DEFAULT_MIN_PAGES):
    """校验并同步生成物。返回 (rc, report)；rc=0 成功，2 校验失败，1 复制失败。"""
    source_root = os.path.abspath(source_root)
    art = os.path.abspath(art)
    report = validate_site(os.path.join(source_root, "docs"), min_pages)
    if not report["ok"]:
        return 2, report
    if not os.path.isdir(art):
        report["errors"].append("artifacts 目录不存在：%s" % art)
        report["ok"] = False
        return 1, report

    recover_leftovers(art)
    stage = tempfile.mkdtemp(prefix=".publish-stage-", dir=art)
    try:
        names = _prepare(source_root, stage)
        _apply(stage, art, names)
    except OSError as exc:
        report["errors"].append("复制生成物失败：%s" % exc)
        report["ok"] = False
        return 1, report
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return 0, report


def main(argv=None):
    ap = argparse.ArgumentParser(description="geointel 发布闸门")
    ap.add_argument("--source-root", default=".")
    ap.add_argument("--art", default="", help="artifacts 克隆目录")
    ap.add_argument("--min-pages", type=int, default=DEFAULT_MIN_PAGES)
    ap.add_argument("--check-only", action="store_true")
    args = ap.parse_args(argv)

    if args.check_only or not args.art:
        report = validate_site(os.path.join(args.source_root, "docs"), args.min_pages)
        rc = 0 if report["ok"] else 2
    else:
        rc, report = publish(args.source_root, args.art, args.min_pages)

    if report["ok"]:
        print("publish: site OK (%d pages)" % report["pages"])
        return 0
    print("publish: site validation failed (%d pages)" % report["pages"], file=sys.stderr)
    for err in report["errors"]:
        print("  - " + err, file=sys.stderr)
    return rc or 1


if __name__ == "__main__":
    sys.exit(main())
