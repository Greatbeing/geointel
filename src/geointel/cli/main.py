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


def _send_weekly(text: str, webhook: str | None) -> int:
    """推送周报到飞书自定义机器人。缺地址就停下并明说缺什么，不猜地址。"""
    import os
    import urllib.request

    from geointel.analysis.weekly import build_webhook_payload

    env = "GEOINTEL_WEEKLY_WEBHOOK"
    url = webhook or os.environ.get(env)
    if not url:
        print(
            f"未配置推送渠道：没有 Webhook URL。设置环境变量 {env}=<URL>，或用 --webhook <URL>。",
            file=sys.stderr,
        )
        return 2
    body = json.dumps(build_webhook_payload(text), ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310 - 用户提供的地址
            status = resp.status
            raw = resp.read()
    except Exception as exc:  # noqa: BLE001 - 网络问题如实报错
        print(f"推送失败：{exc}", file=sys.stderr)
        return 1
    try:
        data = json.loads(raw.decode("utf-8")) if raw else {}
    except ValueError:
        data = {}
    code = data.get("code") if isinstance(data, dict) else None
    if code is not None and code != 0:
        print(f"推送被拒：code={code}，msg={data.get('msg')}", file=sys.stderr)
        return 1
    print(f"已推送，HTTP {status}。")
    return 0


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

    rv = sub.add_parser("review", help="到期复盘：列出该对账的备忘")
    rv.add_argument("--draft", action="store_true", help="用 LLM 起草判断（默认不联网）")
    rv.add_argument(
        "--record", action="store_true", help="把有证据的起草结果登记入账（需配合 --draft）"
    )
    rv.add_argument("--today", help="按指定日期算（YYYY-MM-DD），默认今天")

    wk = sub.add_parser("weekly", help="生成周报（纯数据，不调 LLM）")
    wk.add_argument("--days", type=int, default=7, help="汇总过去几天，默认 7")
    wk.add_argument("--today", help="按指定日期算（YYYY-MM-DD），默认今天")
    wk.add_argument("--out", help="把周报写到文件")
    wk.add_argument("--send", action="store_true", help="推送到 Webhook（默认只打印）")
    wk.add_argument("--webhook", help="Webhook URL；不给则读 GEOINTEL_WEEKLY_WEBHOOK")
    sub.add_parser("health", help="健康检查")

    # 翻译是长跑：2293 个待译标题要 115 批，一次跑完可能一小时。
    # 独立成命令，才能分批推进、随时看进度、中断不丢已完成的。
    tr = sub.add_parser("translate", help="标题显示层翻译（分批、可续传）")
    tr.add_argument("--days", type=int, default=200, help="回看天数")
    tr.add_argument("--limit", type=int, default=5000)
    tr.add_argument("--batches", type=int, default=None, help="本次最多跑几批（默认全跑）")
    tr.add_argument("--status", action="store_true", help="只看进度，不调 LLM")

    r = sub.add_parser("render", help="构建静态站")
    r.add_argument("--incremental", action="store_true", default=True)
    r.add_argument("--full", action="store_true", help="禁用增量，全量重建")
    r.add_argument("--out", help="输出目录")
    r.add_argument(
        "--translate",
        action="store_true",
        help="用 LLM 翻译新的英文标题（写入 data/translations.json；默认不联网）",
    )

    ts = sub.add_parser("triggers", help="触发器扫描：材料对已有判断的覆盖与触发情况")
    ts.add_argument("--days", type=int, default=200, help="回看天数")
    ts.add_argument("--limit", type=int, default=5000)
    ts.add_argument("--top", type=int, default=15, help="列出前 N 个逼近阈值的触发器")
    ts.add_argument("--json", action="store_true", help="机器可读输出")

    pub = sub.add_parser("publish", help="发布：生成物走 artifacts 分支，代码走当前分支")
    pub.add_argument("-m", "--message", default="update", help="提交信息")
    pub.add_argument("--dry-run", action="store_true", help="只检查有没有变更，不提交不推送")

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
    run.add_argument(
        "job",
        choices=["all", "collect", "market", "settle", "render", "health", "review", "weekly"],
    )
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
    if cmd == "review":
        result = _pipeline(args).review(draft=args.draft, record=args.record, today=args.today)
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        return 0 if result.ok else 1
    if cmd == "weekly":
        result = _pipeline(args).weekly(today=args.today, days=args.days)
        text = str(result.stats.get("text") or "")
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
        if args.send:
            code = _send_weekly(text, args.webhook)
            return code
        print(text)
        return 0 if result.ok else 1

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
    if cmd == "translate":
        from geointel.analysis.i18n import load_cache, should_translate

        settings: Settings = args.settings
        store = Store(settings.resolved_db())
        items = store.recent(days=args.days, limit=args.limit)
        titles = list(dict.fromkeys((it.title or "").strip() for it in items if it.title))
        cache_path = settings.resolved_data() / "translations.json"
        cache = load_cache(cache_path)
        todo = [t for t in titles if should_translate(t, cache)]

        pct = (1 - len(todo) / len(titles)) * 100 if titles else 100.0
        print("标题翻译进度")
        print("=" * 52)
        print(f"材料标题 {len(titles)} 条（不重复）")
        print(f"已译     {len(titles) - len(todo)} 条  →  {pct:.1f}%")
        print(f"待译     {len(todo)} 条")
        if args.status:
            return 0

        if not settings.llm_base_url or not settings.llm_model:
            print()
            print("✗ LLM 未配置（llm_base_url / llm_model 均为空），无法翻译。")
            print("  这不是参数问题：翻译必须调模型，没有模型就译不出来。")
            print("  页面上英文标题会原样显示——原题保留是有意的，悬停可核对。")
            return 2

        from geointel.analysis.i18n import translate_titles
        from geointel.llm.client import build_client

        client = build_client(store)
        if client is None:
            print("✗ 无法构造 LLM 客户端，见 geointel health")
            return 2

        before = len(cache)
        cache = translate_titles(todo, client, cache_path, cache=cache, max_batches=args.batches)
        print()
        print(f"本次新增 {len(cache) - before} 条，缓存共 {len(cache)} 条")
        remain = len(todo) - (len(cache) - before)
        if remain > 0:
            print(f"还剩 {remain} 条待译，再跑一次可继续（已译的不会重复调模型）")
        return 0
    if cmd == "triggers":
        from geointel.analysis.trigger_scan import load_triggers, scan, summary

        settings: Settings = args.settings
        store = Store(settings.resolved_db())
        items = store.recent(days=args.days, limit=args.limit)
        trigs = load_triggers(settings.resolved_out() / "decisions")
        hits = scan(trigs, items)
        rep = summary(hits, len(items))

        if args.json:
            print(json.dumps(rep, ensure_ascii=False, indent=2))
            return 0

        print("触发器扫描")
        print("=" * 52)
        print(f"回看 {args.days} 天，材料 {rep['items']} 条")
        unscannable_n = len(rep["unscannable"])
        n_all, n_scan = rep["triggers"], rep["scannable"]
        print(f"触发器 {n_all} 个（可自动扫 {n_scan}，value 型 {unscannable_n}）")
        print(f"越过阈值 {rep['fired']} 个")
        rate = rep["consumption_rate"] * 100
        print(f"材料消费率 {rate:.1f}%（{rep['consumed_items']}/{rep['items']}）")
        print(f"命中放大中位数 {rep['median_inflation']}×（原始命中/有效命中，越大说明关键词越泛）")
        print()
        fired = [h for h in hits if h.fired]
        if fired:
            print(f"已触发的判断（前 {args.top} 个）")
            print("-" * 52)
            for h in sorted(fired, key=lambda x: -x.count)[: args.top]:
                print(f"  {h.count:3d}/{h.threshold:<3d} {h.trigger.memo}:{h.trigger.id}")
                print(f"        {h.trigger.description[:60]}")
        near = [h for h in hits if h.trigger.scannable and not h.fired and h.count > 0]
        if near:
            print()
            print("逼近阈值（值得盯）")
            print("-" * 52)
            for h in sorted(near, key=lambda x: -(x.count / max(x.threshold, 1)))[: args.top]:
                print(f"  {h.count:3d}/{h.threshold:<3d} {h.trigger.memo}:{h.trigger.id}")
        return 0
    if cmd == "publish":
        from geointel.release.publish import publish

        report = publish(settings, message=args.message, dry_run=args.dry_run)
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
        return 0 if report.ok else 4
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
