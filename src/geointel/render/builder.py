"""站点构建编排：数据加载 → 页面渲染 → 原子写出 → 增量清单 → 一致性门禁。

v1 render.py 一次全量重建；v2：
- 内容哈希增量（render_manifest.json）：未变页面跳过
- 原子写（tmp + replace），构建中断不会留半截站
- 门禁：死链 / 导航 / 页面存在性，构建完成后自检
- 返回 BuildReport，供 CLI/CI/bench 使用
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from geointel.analysis.search_index import write_search
from geointel.core.config import Settings
from geointel.core.config import settings as default_settings
from geointel.core.models import Item
from geointel.core.store import Store
from geointel.core.utils import cn_date, dump_json, escape, load_json, utcnow
from geointel.observability.logging import get_logger
from geointel.render import (
    archive_pages,
    kb_pages,
    kb_refs,
    methodology,
    pages,
    region_pages,
    review_pages,
)
from geointel.render.aliases import write_aliases
from geointel.render.archive_pages import archive_index, archive_page, load_archives
from geointel.render.enrich import (
    build_region_material,
    load_review_rows,
    load_translations,
)
from geointel.render.markdown import render as md_render
from geointel.render.templates import render_page

log = get_logger("render")


@dataclass
class BuildReport:
    pages: list[str] = field(default_factory=list)
    skipped: int = 0
    written: int = 0
    errors: list[str] = field(default_factory=list)
    duration_ms: int = 0
    dead_links: list[str] = field(default_factory=list)
    search: dict[str, Any] = field(default_factory=dict)
    # 旧地址跳转页（见 render/aliases.py）：它们不是真实页面，不计入 pages
    aliases: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "pages": len(self.pages),
            "written": self.written,
            "skipped": self.skipped,
            "errors": self.errors,
            "dead_links": self.dead_links,
            "aliases": len(self.aliases),
            "duration_ms": self.duration_ms,
        }


# ---------------------------------------------------------------- 数据加载
def load_memos(data_dir: Path) -> list[dict[str, Any]]:
    """读取 memo-*.json（v1 memo 输出目录结构保持兼容）。"""
    memos: list[dict[str, Any]] = []
    for p in sorted(data_dir.glob("memo-*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        d = load_json(p, default=None)
        if not isinstance(d, dict):
            continue
        d.setdefault("slug", p.stem.replace("memo-", ""))
        body_md = ""
        md_path = p.with_suffix(".md")
        if md_path.exists():
            body_md = md_path.read_text(encoding="utf-8")
        d["body"] = d.get("body") or body_md
        memos.append(d)
    return memos


def load_ledger(data_dir: Path) -> dict[str, Any]:
    """判断台账：settled 结果 + 校准（v1 forecasts.jsonl 兼容）。"""
    path = data_dir / "forecast_results.json"
    data = load_json(path, default=None)
    return data if isinstance(data, dict) else {}


# ---------------------------------------------------------------- 写出
def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


@dataclass
class SiteBuilder:
    settings: Settings = field(default_factory=lambda: default_settings)
    store: Store | None = None
    incremental: bool = True
    version: str = "2.0.0"

    _search_stats: dict[str, Any] = field(default_factory=dict)
    # 显示层翻译用的 LLM 客户端。None = 未配置，此时只用已提交的缓存，不发起调用。
    translate_client: Any = None
    translate_cache_path: Path | None = None

    @staticmethod
    def _load_kb(store: Store) -> list[Any]:
        try:
            from geointel.analysis.kb_store import KnowledgeBase

            return KnowledgeBase(store).all()
        except Exception as exc:  # noqa: BLE001 - 无 KB 表时不应阻断整站
            log.warning("kb_load_failed", error=str(exc)[:200])
            return []

    @staticmethod
    def _kb_revisions(store: Store, slug: str) -> list[dict[str, Any]]:
        try:
            from geointel.analysis.kb_store import KnowledgeBase

            return KnowledgeBase(store).revisions(slug)
        except Exception:  # noqa: BLE001
            return []

    @staticmethod
    def _search_entries(
        items: list[Item], memos: list[dict[str, Any]], kb_entries: list[Any]
    ) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for it in items:
            entries.append(
                {
                    "title": it.title,
                    "kicker": "材料",
                    "url": it.link or "index.html",
                    "date": (it.published or "")[:10],
                    "text": it.summary,
                }
            )
        for m in memos:
            entries.append(
                {
                    "title": str(m.get("question", "")),
                    "kicker": "备忘",
                    "url": f"memo-{m.get('slug')}.html",
                    "date": str(m.get("memo_date", "")),
                    "text": str(m.get("body", "")),
                }
            )
        for e in kb_entries:
            body = " ".join([*e.points, *(f.text for f in e.facts)])
            entries.append(
                {
                    "title": e.title,
                    "kicker": e.kind_zh,
                    "url": f"kb/{e.slug}.html",
                    "date": (e.updated or "")[:10],
                    "text": body,
                }
            )
        return entries

    def build(self, out_dir: Path | None = None, days: int = 45, limit: int = 1500) -> BuildReport:
        import time

        start = time.monotonic()
        out = Path(out_dir) if out_dir else self.settings.resolved_docs()
        out.mkdir(parents=True, exist_ok=True)
        data_dir = self.settings.resolved_data()

        store = self.store or Store(self.settings.resolved_db())
        items: list[Item] = store.recent(days=days, limit=limit)
        memos = load_memos(data_dir)
        ledger = load_ledger(data_dir)

        manifest_path = out / "render_manifest.json"
        old_manifest = load_json(manifest_path, default={}) or {}
        manifest: dict[str, str] = {}
        report = BuildReport()

        tr = load_translations(items, self.translate_client, self.translate_cache_path, data_dir)

        now = utcnow()
        today = now.strftime("%Y-%m-%d")
        # v1 页脚的「12 月 14 日 02:00 UTC 更新」：取构建时刻，全站同一个数
        stamp = f"{now.month} 月 {now.day} 日 {now:%H:%M}"
        pages_to_write: dict[str, str] = {
            "index.html": render_page(
                # v1 的首页大标题是中文长日期（2026 年 12 月 14 日），不是 ISO 串
                f"{cn_date(today)} 简报",
                # v1 的 kicker 是栏目名（四个字），不是整句口号——
                # 口号已经由 masthead 的 tagline 输出，重复一遍只是噪音
                "每日简报",
                pages.home(today, items, memos, tr=tr),
                current="index.html",
                generated=stamp,
            ),
            "memos.html": render_page(
                "研究备忘",
                "框架诊断与情景概率。",
                pages.memos_index(memos),
                current="memos.html",
                generated=stamp,
            ),
            "forecasts.html": render_page(
                "判断账本",
                "子预测自动结算与 Brier 校准。",
                pages.forecasts_page(
                    ledger.get("ledger", []), ledger.get("stats", {}), ledger.get("calibration", [])
                ),
                current="forecasts.html",
                generated=stamp,
            ),
            "pillars.html": render_page(
                "主线框架",
                "八条全球宏观主线的机制与领先指标。",
                pages.pillars_page(),
                current="pillars.html",
                generated=stamp,
            ),
            "lenses.html": render_page(
                "东南亚透镜",
                "十国 + 三议题，换副眼镜看同一批材料。",
                pages.lenses_page(items),
                current="lenses.html",
                generated=stamp,
            ),
            "calendar.html": render_page(
                "日历",
                "央行会议、数据发布、结算到期。",
                pages.calendar_page(load_json(data_dir / "calendar.json", default=[]) or []),
                current="calendar.html",
                generated=stamp,
            ),
            "about.html": render_page(
                "方法论",
                "判断留痕 · 到期对账 · 可核查",
                pages.about_page(
                    self.version,
                    {
                        "items": len(items),
                        "memos": len(memos),
                        "settled": len(ledger.get("settled", [])),
                    },
                )
                # v1 的方法论正文（8 节）：讲清规则、怎么被检验、边界在哪
                + methodology.BODY
                # 免责放在全文最末，而不是夹在方法论正文之前
                + "<h2>免责</h2><p>本站所有内容为分析练习，不构成投资建议。"
                "数据以原始来源为准。</p>",
                current="about.html",
                generated=stamp,
            ),
        }

        # ---- 复盘战绩（备忘层面的到期对账）----
        review_rows, next_up = load_review_rows(data_dir)
        pages_to_write["review.html"] = render_page(
            "复盘战绩",
            "备忘到期就对答案：主情景命中率、Brier、待对账清单。",
            review_pages.review_page(review_rows, next_up),
            current="review.html",
            generated=stamp,
        )

        # ---- 触发告警（页脚入口，v1 有这一页）----
        pages_to_write["alerts.html"] = render_page(
            "触发告警",
            "备忘里写下的触发条件，成立即复核。",
            pages.alerts_page(memos),
            current="alerts.html",
            generated=stamp,
        )

        # ---- 10+3 区域板块（v1 amro_material 规则迁移）----
        region_material = build_region_material(items, memos)
        pages_to_write["region.html"] = render_page(
            "10+3 区域",
            "东盟十国 + 中日韩：机构研究与区域宏观信号。",
            region_pages.region_page(region_material, tr=tr),
            current="region.html",
            generated=stamp,
        )

        # ---- 知识库（v1 独有能力迁移）----
        # ---- 知识库 ----
        # 线上 305 个 kb 页面的路径是 kb/<slug>.html。v2 早先写成根目录的
        # kb-<slug>.html，等于把 305 个地址全换了——包括那些只存在于线上的
        # 参考层词条。改成和线上同构，旧形态的地址交给别名表兜（见 aliases.py）。
        kb_entries = self._load_kb(store)
        refs = kb_refs.load_refs(self.settings.resolved_db())

        # 空库保护：自动词条与参考层都没有时，kb.html 会被写成「还没有词条」，
        # 把已有的索引页冲掉。v1 的原话：「线上 245 个词条页曾因此集体失联」。
        # 但要区分两种情况——
        #   覆盖已有页面 → 危险，宁可不动；
        #   全新构建（目录里还没有 kb.html）→ 必须写，否则导航全是死链。
        if kb_entries or refs or not (out / "kb.html").exists():
            pages_to_write["kb.html"] = render_page(
                "知识库",
                "机构、指标、术语，每条事实都带可核验出处。",
                kb_pages.kb_index(kb_entries) + "\n" + kb_refs.refs_index(refs),
                current="kb.html",
                generated=stamp,
            )
        else:
            log.warning("kb_empty_kept_old_index")

        for entry in kb_entries:
            pages_to_write[f"kb/{entry.slug}.html"] = render_page(
                entry.title,
                f"{entry.kind_zh} · 知识库词条",
                kb_pages.kb_entry_page(entry, self._kb_revisions(store, entry.slug)),
                current="kb.html",
                generated=stamp,
            )
        titles = {e.slug: e.title for e in kb_entries}
        titles.update({r.slug: r.title_zh for r in refs})
        for ref in refs:
            pages_to_write[f"kb/{ref.slug}.html"] = render_page(
                ref.title_zh,
                f"知识库 · {ref.kind_zh}" if ref.kind_zh else "知识库",
                kb_refs.ref_page(ref, titles),
                current="kb.html",
                generated=stamp,
            )

        # ---- 站内检索（search.json + search.html）----
        pages_to_write["search.html"] = render_page(
            "检索",
            "全站按词检索：简报、备忘、知识库。",
            kb_pages.search_page(),
            current="search.html",
            generated=stamp,
        )
        self._search_stats = write_search(
            out, self._search_entries(items, memos, kb_entries) + kb_refs.ref_search_entries(refs)
        )

        for memo in memos:
            slug = str(memo.get("slug"))
            body_html = md_render(str(memo.get("body", "")))
            pages_to_write[f"memo-{slug}.html"] = render_page(
                str(memo.get("question", slug)),
                "研究备忘 · 情景与概率",
                pages.memo_page(memo, body_html, []),
                current="memos.html",
                generated=stamp,
            )

        # ---- 历史归档（digest/ decisions/ macro-weekly/）----
        # v1 就有这三块，共 84 个页面；v2 重构时漏了，直接发布会让它们 404。
        archives = load_archives(self.settings.resolved_out())
        for kind, entries in archives.items():
            pages_to_write[f"{kind}/index.html"] = render_page(
                f"{archive_pages.KINDS[kind]}归档",
                "历史归档",
                archive_index(kind, entries),
                generated=stamp,
            )
            for page in entries:
                pages_to_write[f"{kind}/{page.slug}.html"] = render_page(
                    page.title,
                    archive_pages.KINDS[kind],
                    archive_page(page),
                    generated=stamp,
                )

        pages_to_write["feed.xml"] = _rss(items, today)

        for name, html in pages_to_write.items():
            h = _hash(html)
            manifest[name] = h
            report.pages.append(name)
            if self.incremental and old_manifest.get(name) == h and (out / name).exists():
                report.skipped += 1
                continue
            _write_atomic(out / name, html)
            report.written += 1

        dump_json(manifest_path, manifest)
        # v1 的旧地址（calibration/decisions/track-record/…）必须继续可达，
        # 否则合并当天就有 6 个已发布地址变 404。别名页在真实页面写完之后生成。
        report.aliases = write_aliases(out, set(pages_to_write))
        report.dead_links = check_links(out)
        report.search = dict(self._search_stats)
        report.duration_ms = int((time.monotonic() - start) * 1000)
        log.info(
            "site_built",
            written=report.written,
            skipped=report.skipped,
            pages=len(report.pages),
            dead_links=len(report.dead_links),
            duration_ms=report.duration_ms,
        )
        return report


def _rss(items: list[Item], today: str) -> str:
    """RSS 2.0 输出（v1 无订阅，v2 新增）。"""
    entries = []
    for it in items[:50]:
        entries.append(
            "<item>"
            f"<title>{escape(it.title)}</title>"
            f"<link>{escape(it.link)}</link>"
            f'<guid isPermaLink="false">{escape(it.id)}</guid>'
            f"<pubDate>{escape(it.published)}</pubDate>"
            f"<description>{escape(it.summary[:400])}</description>"
            f"<category>{escape(it.category)}</category>"
            "</item>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0"><channel>'
        "<title>地缘情报</title>"
        "<link>/index.html</link>"
        "<description>全球宏观与地缘情报，框架先行，判断留痕。</description>"
        "<language>zh-CN</language>"
        f"<lastBuildDate>{today}</lastBuildDate>" + "".join(entries) + "</channel></rss>"
    )


def check_links(out_dir: Path) -> list[str]:
    """站内一致性门禁：所有本地 href 必须有对应文件（v1 CI gate 语义）。"""
    import re

    problems: list[str] = []
    # 用相对路径而不是文件名：只比文件名时，en/index.html 会被当成 index.html
    # 而放行（目录根本不存在的死链就这样漏过去了）。
    existing = {
        str(f.relative_to(out_dir)).replace("\\", "/")
        for f in list(out_dir.rglob("*.html")) + list(out_dir.rglob("*.xml"))
    }
    for page in out_dir.glob("*.html"):
        text = page.read_text(encoding="utf-8")
        for href in re.findall(r'href="([^"#?]+)(?:[#?][^"]*)?"', text):
            if href.startswith(("http://", "https://", "mailto:", "data:")):
                continue
            # 浏览器端模板字符串（search.html 里的 href="${esc(r.u)}"）无法静态校验
            if "${" in href or "{{" in href or not href:
                continue
            target = href.lstrip("./").lstrip("/")
            if target and target not in existing:
                problems.append(f"{page.name} -> {href}")
    return sorted(set(problems))
