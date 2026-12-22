#!/usr/bin/env python3
"""backup.py — 把不可再生与难再生的状态打成快照，按日期保留最近 N 份。

## 为什么需要

- `data/intel.db`（62MB，全史条目与行情）：可从 artifacts 的 `docs/` 部分重建，
  但重建不了 FTS 索引之外的历史细节；
- `out/decisions/*.json`（决策备忘录）：**LLM 产物，重跑不保证同文**，丢就真丢了；
- `scores.jsonl` / `forecasts.jsonl`：复盘计分与校准页的唯一依据。

这三样都在 `.gitignore` 里，既不进 main 也不进 artifacts——磁盘一坏就全没。

## 目的地

`GEOINTEL_BACKUP_DIR`，默认 `<仓库>/data/backups`。**默认值在同一块盘上，
只能防误删/损坏，防不了盘坏**。真要防盘坏，把它指到另一块盘或外部存储：

    GEOINTEL_BACKUP_DIR=/mnt/backup/geointel python3 backup.py

## 用法

    python3 backup.py                  # 今天还没备份就做一份
    python3 backup.py --force          # 覆盖今天已有的
    python3 backup.py --keep-db 3 --keep-state 5
    python3 backup.py --dry-run        # 只打印将要做什么
"""
import argparse
import glob
import gzip
import log
import os
import re
import shutil
import sqlite3
import sys
import tarfile
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DIR = os.path.join(HERE, "data", "backups")
DB_PATH = os.environ.get("GEOINTEL_DB", os.path.join(HERE, "data", "intel.db"))

# 状态包：不可再生的东西都在这里
STATE_PATHS = ["out/decisions", "scores.jsonl", "forecasts.jsonl",
               "questions.json.state.json", "out/translations.json",
               "out/macro/journal.json"]

_DATE_RE = re.compile(r"^(?:intel|state)-(\d{4}-\d{2}-\d{2})\.(?:db|tgz)")


def same_device(a, b):
    """两个路径是否在同一块盘上。默认目录只能防误删/损坏，防不了盘坏，要明说。"""
    try:
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError as exc:
        # 判不出是否同盘时按「同盘」处理（即发出警告），宁可多提醒一次
        log.debug("backup.stat_failed", path=str(a), error=str(exc)[:120])
        return True


def backup_dir(explicit=None):
    return explicit or os.environ.get("GEOINTEL_BACKUP_DIR") or DEFAULT_DIR


def _dated(kind, day):
    return {"intel": "intel-%s.db.gz" % day, "state": "state-%s.tgz" % day}[kind]


def plan(day, out_dir, force=False):
    """返回今天要做的两件事（可能为空）。纯函数，便于测试。"""
    todo = []
    for kind in ("intel", "state"):
        path = os.path.join(out_dir, _dated(kind, day))
        if force or not os.path.exists(path):
            todo.append((kind, path))
    return todo


def prune(out_dir, kind, keep):
    """按日期保留最近 keep 份，返回删掉的文件名列表。纯函数。"""
    pat = os.path.join(out_dir, "intel-*.db.gz" if kind == "intel" else "state-*.tgz")
    found = []
    for p in glob.glob(pat):
        m = _DATE_RE.match(os.path.basename(p))
        if m:
            found.append((m.group(1), p))
    found.sort(reverse=True)
    removed = []
    for _day, p in found[keep:]:
        try:
            os.remove(p)
            removed.append(os.path.basename(p))
        except OSError as exc:
            # 删不掉过期备份不影响本次备份成功，但要留痕，否则磁盘会悄悄涨满
            log.debug("backup.prune_failed", file=os.path.basename(p), error=str(exc)[:120])
    return removed


def backup_db(db_path, target):
    """用 sqlite3 的在线备份 API 落一份一致性快照，再 gzip。"""
    tmp_db = target[:-3] + ".raw"          # 去掉 .gz
    if os.path.exists(db_path):
        src = sqlite3.connect("file:%s?mode=ro" % db_path, uri=True)
        dst = sqlite3.connect(tmp_db)
        try:
            src.backup(dst)                # WAL 模式下也保证一致
        finally:
            dst.close()
            src.close()
    else:
        raise FileNotFoundError(db_path)
    with open(tmp_db, "rb") as fi, gzip.open(target, "wb", compresslevel=6) as fo:
        shutil.copyfileobj(fi, fo)
    os.remove(tmp_db)


def backup_state(target, paths=None):
    """把 STATE_PATHS 里存在的东西打成 tar.gz。"""
    entries = [p for p in (paths or STATE_PATHS) if os.path.exists(p)]
    if not entries:
        raise FileNotFoundError("没有任何可备份的状态文件")
    with tarfile.open(target, "w:gz") as tar:
        for rel in entries:
            tar.add(rel, arcname=rel)
    return entries


def main(argv=None):
    ap = argparse.ArgumentParser(description="geointel 状态备份")
    ap.add_argument("--dir", help="备份目录（默认 GEOINTEL_BACKUP_DIR 或 data/backups）")
    ap.add_argument("--db", default=DB_PATH)
    ap.add_argument("--keep-db", type=int, default=7, help="保留几份库快照")
    ap.add_argument("--keep-state", type=int, default=14, help="保留几份状态包")
    ap.add_argument("--force", action="store_true", help="覆盖今天已有的")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--day", help="按指定日期命名（回填/测试用）")
    args = ap.parse_args(argv)

    day = args.day or date.today().isoformat()
    out_dir = backup_dir(args.dir)
    todo = plan(day, out_dir, args.force)
    if not todo:
        print("backup: 今天已有备份（%s），跳过" % day)
        return 0

    if args.dry_run:
        for kind, path in todo:
            print("backup: 将生成 %s" % path)
        return 0

    os.makedirs(out_dir, exist_ok=True)
    if same_device(out_dir, HERE):
        print("backup: 注意——备份目录与仓库在同一块盘上，只能防误删/损坏，防不了盘坏。\n"
              "        要防盘坏请设 GEOINTEL_BACKUP_DIR 指向另一块盘。", file=sys.stderr)

    failed = 0
    for kind, path in todo:
        try:
            if kind == "intel":
                backup_db(args.db, path)
                n = os.path.getsize(path)
                print("backup: %s（%.1f MB）" % (os.path.basename(path), n / 1048576.0))
                removed = prune(out_dir, "intel", args.keep_db)
            else:
                entries = backup_state(path)
                n = os.path.getsize(path)
                print("backup: %s（%.1f MB，含 %d 项）"
                      % (os.path.basename(path), n / 1048576.0, len(entries)))
                removed = prune(out_dir, "state", args.keep_state)
            for name in removed:
                print("backup: 清理过期 %s" % name)
        except Exception as exc:  # noqa: BLE001 — 一项失败不该挡住另一项
            log.error("backup.failed", kind=kind, error=str(exc)[:200])
            print("backup: %s 失败：%s" % (kind, exc), file=sys.stderr)
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())