"""统一 CLI：替代 v1 的 15 个 run-*.sh。

geointel collect            采集全部情报源
geointel market             拉取市场序列
geointel decide --slug x    生成研究备忘（需材料 + LLM）
geointel watch              扫描触发条件
geointel settle             结算子预测
geointel render             构建静态站
geointel health             健康检查
geointel bench              记分卡
geointel llm stats          看 LLM 成本
geointel serve              API + 静态站
geointel run all            全流程
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from geointel.core.config import Settings
from geointel.core.store import Store
from geointel.observability.logging import configure, get_logger

log = get_logger("cli")


def _pipeline(args: argparse.Namespace, store: Store | None = None):
    from geointel.pipeline.orchestrator import Pipeline

    return Pipeline(args.settings, store)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="geointel", description="全球宏观 · 判断账本 · 到期对账")
    p.add_argument("--db", help="SQLite 路径（默认 data/intel.db）")
    p.add_argument("--verbose", action="store_true")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("collect", help="采集情报源")
    sub.add_parser("market", help="拉取市场序列")
    sub.add_parser("watch", help="扫描触发条件")

    d = sub.add_parser("decide", help="生成研究备忘")
    d.add_argument("--slug", required=True)
    d.add_argument("--question", default="")
    d.add_argument("--horizon", type=int, default=90)
    d.add_argument("--dry-run", action="store_true")

    sub.add_parser("settle", help="结算子预测")
    sub.add_parser("health", help="健康检查")

    r = sub.add_parser("render", help="构建静态站")
    r.add_argument("--incremental", action="store_true", default=True)
    r.add_argument("--full", action="store_true", help="禁用增量，全量重建")
    r.add_argument("--out", help="输出目录")
    r.add_argument(
        "--translate",
        action="store_true",
        help="用 LLM 翻译新的英文标题（写入 data/translations.json；默认不联网）",
    )

    b = sub.add_parser("bench", help="记分卡")
    b.add_argument("--v1-root", help="v1 仓库路径，用于计算倍数")
    b.add_argument("--json", action="store_true")

    kb_parser = sub.add_parser("kb", help="知识库")
    kb_parser.add_argument("action", choices=["update", "list", "show", "reviewed", "stats"])
    kb_parser.add_argument("slug", nargs="?", default="")
    kb_parser.add_argument("--max-new", type=int, default=10)

    llm_parser = sub.add_parser("llm", help="LLM 相关")
    llm_parser.add_argument("action", choices=["stats", "ping"])

    s = sub.add_parser("serve", help="启动 API + 静态站")
    s.add_argument("--host", default="")
    s.add_argument("--port", type=int, default=0)
    s.add_argument("--reload", action="store_true")

    run = sub.add_parser("run", help="跑管线")
    run.add_argument("job", choices=["all", "collect", "market", "settle", "render", "health"])
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.db:
        import os

        os.environ["GEOINTEL_DB"] = args.db
    args.settings = Settings()
    configure()

    try:
        return _dispatch(args)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        log.error("cli_failed", command=args.command, error=str(exc))
        print(f"错误：{exc}", file=sys.stderr)
        return 1


def _dispatch(args: argparse.Namespace) -> int:
    cmd = args.command
    settings: Settings = args.settings

    if cmd == "collect":
        print(json.dumps(_pipeline(args).collect().to_dict(), ensure_ascii=False, indent=2))
        return 0
    if cmd == "market":
        print(json.dumps(_pipeline(args).market().to_dict(), ensure_ascii=False, indent=2))
        return 0
    if cmd == "watch":
        print(json.dumps(_pipeline(args).watch().to_dict(), ensure_ascii=False, indent=2))
        return 0
    if cmd == "settle":
        print(json.dumps(_pipeline(args).settle().to_dict(), ensure_ascii=False, indent=2))
        return 0
    if cmd == "health":
        result = _pipeline(args).health()
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        return 0 if result.ok else 2
    if cmd == "render":
        result = _pipeline(args).render(
            incremental=not args.full,
            out_dir=Path(args.out) if args.out else None,
            translate=args.translate,
        )
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        return 0 if result.ok else 3
    if cmd == "bench":
        from geointel.analysis.bench import render_text

        result = _pipeline(args).bench(args.v1_root)
        print(
            json.dumps(result.stats, ensure_ascii=False, indent=2)
            if args.json
            else render_text(result.stats)
        )
        return 0
    if cmd == "kb":
        return _kb(args)
    if cmd == "llm":
        store = Store(settings.resolved_db())
        if args.action == "stats":
            print(json.dumps(store.llm_stats(), ensure_ascii=False, indent=2))
            return 0
        from geointel.llm.client import build_client

        client = build_client(store)
        providers = [p.name for p in client.providers]
        print(json.dumps({"providers": providers}, ensure_ascii=False))
        return 0
    if cmd == "serve":
        import uvicorn

        from geointel.api.app import create_app

        app = create_app(settings)
        uvicorn.run(app, host=args.host or settings.api_host, port=args.port or settings.api_port)
        return 0
    if cmd == "run":
        pipe = _pipeline(args)
        results = pipe.run_all() if args.job == "all" else [getattr(pipe, args.job)()]
        print(json.dumps([r.to_dict() for r in results], ensure_ascii=False, indent=2))
        return 0 if all(r.ok for r in results) else 1
    if cmd == "decide":
        return _decide(args)
    return 1


def _kb(args: argparse.Namespace) -> int:
    from geointel.analysis.kb_store import KnowledgeBase

    settings: Settings = args.settings
    store = Store(settings.resolved_db())
    kb = KnowledgeBase(store)

    if args.action == "list":
        entries = kb.all()
        print(
            json.dumps(
                [
                    {
                        "slug": e.slug,
                        "kind": e.kind,
                        "title": e.title,
                        "facts": len(e.facts),
                        "status": e.status,
                    }
                    for e in entries
                ],
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    if args.action == "show":
        entry = kb.get(args.slug)
        if not entry:
            print(f"词条不存在：{args.slug}", file=sys.stderr)
            return 1
        print(
            json.dumps(
                {**entry.to_dict_like(), "revisions": kb.revisions(args.slug)},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    if args.action == "reviewed":
        ok = kb.mark_reviewed(args.slug)
        print(json.dumps({"slug": args.slug, "reviewed": ok}, ensure_ascii=False))
        return 0 if ok else 1
    if args.action == "stats":
        entries = kb.all()
        by_kind: dict[str, int] = {}
        for e in entries:
            by_kind[e.kind] = by_kind.get(e.kind, 0) + 1
        print(
            json.dumps(
                {
                    "total": len(entries),
                    "by_kind": by_kind,
                    "facts": sum(len(e.facts) for e in entries),
                    "needs_review": sum(1 for e in entries if e.status == "review"),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    # update：起草 + 校验
    from geointel.analysis.kb_draft import update_kb
    from geointel.llm.client import build_client

    items = store.recent(days=3, limit=60)
    if not items:
        print("没有近期材料，跳过 KB 更新", file=sys.stderr)
        return 0
    stats = update_kb(store, items, build_client(store), max_new=args.max_new, kb=kb)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


def _decide(args: argparse.Namespace) -> int:
    from geointel.analysis.decide import generate_memo
    from geointel.core.utils import dump_json
    from geointel.llm.client import build_client

    settings: Settings = args.settings
    store = Store(settings.resolved_db())
    question = args.question or args.slug.replace("-", " ")
    items = store.recent(days=30, limit=60)
    client = build_client(store)
    result = generate_memo(question, items, client, horizon=args.horizon)
    if not result.ok:
        print(f"失败：{result.error}", file=sys.stderr)
        return 1
    if args.dry_run:
        print(json.dumps(result.memo, ensure_ascii=False, indent=2)[:4000])
        return 0
    data_dir = settings.resolved_data()
    dump_json(data_dir / f"memo-{args.slug}.json", result.memo)
    (data_dir / f"memo-{args.slug}.md").write_text(
        str((result.memo or {}).get("body", "")), encoding="utf-8"
    )
    print(
        json.dumps(
            {"saved": str(data_dir / f"memo-{args.slug}.json"), "issues": result.issues or []},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
