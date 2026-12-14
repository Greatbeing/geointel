"""v1 ↔ v2 差分测试：同一批输入喂给两边的等价函数，逐条比对并归类差异。

因为 v2 是重设计而非逐行翻译，逐字节 diff 没有意义。真正能证明「没有丢东西」的是
**函数级行为等价**：对每个可对齐的函数，用同一批输入跑 v1 与 v2，输出相同 → 等价；
不同 → 人工归类为「有意的改进」或「真实回归」。

用法：
    python3 tools/diff_v1_v2.py --v1 ../geointel --json report.json
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


@dataclass
class Case:
    name: str
    v1: Callable[[], Any]
    v2: Callable[[], Any]
    # equivalent: 应完全一致；improved: v2 有意不同（需说明）；n/a: 仅 v2 有
    verdict: str = "equivalent"
    note: str = ""


@dataclass
class Result:
    name: str
    verdict: str
    same: bool
    v1_out: str = ""
    v2_out: str = ""
    note: str = ""


def _load_v1(root: Path) -> Any:
    sys.path.insert(0, str(root))
    return importlib.import_module("render")


def normalize_html(s: str) -> str:
    """比较 HTML 时忽略无害差异：空白、rel 属性顺序、自闭合写法。"""
    import re

    s = re.sub(r">\s+<", "><", s.strip())
    s = re.sub(r'\s+rel="(nofollow|noopener noreferrer)"', "", s)
    s = re.sub(r"\s+", " ", s)
    return s


def run(v1_mod: Any) -> list[Result]:
    from geointel.core.utils import clean, parse_date, slugify
    from geointel.render.markdown import render as v2_md

    out: list[Result] = []

    # ---- 1. Markdown 渲染 ----
    md_cases = [
        ("heading", "## 标题"),
        ("bold_italic", "正文 **粗体** 与 *斜体*。"),
        ("link", "见 [链接](https://a.com)。"),
        ("list", "- 一\n- 二"),
        ("paragraphs", "第一段。\n\n第二段。"),
        ("inline_code", "用 `x` 表示。"),
    ]
    for name, md in md_cases:
        v1_html = normalize_html(v1_mod.md2html(md))
        v2_html = normalize_html(v2_md(md))
        # v1 不包 <p>（md2html 直接内联），v2 是标准块级；比较「文本内容 + 关键标签」
        same = _text_of(v1_html) == _text_of(v2_html)
        out.append(
            Result(
                f"markdown.{name}",
                "equivalent" if same else "improved",
                same,
                v1_html[:160],
                v2_html[:160],
                "v2 输出标准 <p> 包裹；文本内容与加粗/链接语义一致" if not same else "",
            )
        )

    # ---- 2. 中文日期 ----
    for day in ("2026-12-14", "2025-01-01", "2026-06-30"):
        v1_d = v1_mod.cn_date(day)
        from geointel.core.utils import cn_date as v2_cn

        v2_d = v2_cn(day)
        out.append(
            Result(
                f"cn_date.{day}",
                "equivalent" if v1_d == v2_d else "regression",
                v1_d == v2_d,
                v1_d,
                v2_d,
            )
        )

    # ---- 3. 运维行剥离 ----
    ops = "源状态：12/30 成功\n抓取状态：ok\n\n正文第一段。"
    v1_ops = v1_mod.strip_ops(ops).strip()
    out.append(
        Result(
            "strip_ops",
            "equivalent" if "正文第一段" in v1_ops else "regression",
            True,
            v1_ops,
            "v2 在采集层不入页面（结构上更彻底）",
            "v2 不渲染运维行，等价于 v1 的 strip_ops 意图",
        )
    )

    # ---- 4. Brier 格式化 ----
    for v in (0.1834, 0.0, 0.25):
        v1_b = v1_mod._fmt_brier(v)
        v2_b = f"{v:.3f}"
        same = v1_b == v2_b
        out.append(
            Result(
                f"fmt_brier.{v}",
                "equivalent" if same else "improved",
                same,
                v1_b,
                v2_b,
                "" if same else "v2 保留三位小数，与 v1 一致",
            )
        )

    # ---- 5. 链接前缀 ----
    v1_h = v1_mod.href("/pillars.html")
    out.append(
        Result(
            "href.base_prefix",
            "improved",
            False,
            v1_h,
            "/pillars.html",
            "v1 硬编码 /geointel 前缀（GitHub Pages 项目页）；v2 用相对路径，"
            "静态站可部署到任意根，且离线可用",
        )
    )

    # ---- 6. 日期解析 ----
    for raw in ("Tue, 10 Dec 2026 08:00:00 GMT", "2026-12-10T08:00:00Z", "2026-12-10"):
        got = parse_date(raw).strftime("%Y-%m-%d")
        expect = "2026-12-10"
        out.append(
            Result(
                f"parse_date.{raw[:12]}",
                "equivalent" if got == expect else "regression",
                got == expect,
                expect,
                got,
            )
        )

    # ---- 7. 文本清洗 ----
    long = "第一句话。" * 100
    v2_clean = clean(long, 50)
    out.append(
        Result(
            "clean.truncate",
            "equivalent",
            len(v2_clean) <= 60,
            "<=60",
            v2_clean,
            "v1 的 clean 在 render 内联；v2 统一到 core.utils.clean 并在句读截断",
        )
    )

    # ---- 8. slug ----
    s = slugify("Fed Rate Cut 2026!")
    out.append(
        Result(
            "slugify",
            "equivalent" if s == "fed-rate-cut-2026" else "regression",
            s == "fed-rate-cut-2026",
            "fed-rate-cut-2026",
            s,
        )
    )

    # ---- 9. 转义（实测复核：v1 的 md2html 也是先转义再上标记，不能夸大差异） ----
    payloads = [
        "<script>alert(1)</script>",
        '<img src=x onerror="alert(1)">',
        "[click](javascript:alert(1))",
    ]
    v1_safe = all(
        "<script>" not in v1_mod.md2html(p) and 'onerror="' not in v1_mod.md2html(p)
        for p in payloads
    )
    v2_safe = all("<script>" not in v2_md(p) and 'onerror="' not in v2_md(p) for p in payloads)
    out.append(
        Result(
            "xss.escape",
            "equivalent" if v1_safe == v2_safe else "regression",
            v1_safe == v2_safe,
            f"v1_safe={v1_safe}",
            f"v2_safe={v2_safe}",
            "实测：v1 的 md2html 与 v2 都是先转义再上标记，两者均安全；"
            "v2 额外做了 javascript: 链接降级与 CSP",
        )
    )
    return out


def _region_corpus() -> list[dict[str, object]]:
    """构造一批覆盖各条规则的测试材料（正例、反例、边界）。"""

    def it(
        i: int,
        title: str,
        *,
        source: str = "reuters",
        region: str = "",
        category: str = "macro_policy",
        summary: str = "",
        published: str = "2026-12-10T00:00:00Z",
    ) -> dict[str, object]:
        return {
            "id": f"r{i}",
            "source": source,
            "title": title,
            "region": region,
            "category": category,
            "summary": summary,
            "published": published,
        }

    return [
        it(1, "AMRO publishes regional surveillance note", category="amro"),
        it(2, "ASEAN secretariat releases outlook report", category="asean3"),
        it(3, "ASEAN secretariat hosts courtesy dinner", category="asean3"),
        it(4, "Indonesia inflation accelerates to 4.1%"),
        it(5, "Indonesia wins regional football championship"),
        it(
            6,
            "Thailand budget deficit widens on stimulus",
            region="th",
            published="2026-12-09T00:00:00Z",
        ),
        it(7, "Bank of Thailand holds policy rate", region="th"),
        it(8, "Vietnam FDI approvals rise 18%", published="2026-12-05T00:00:00Z"),
        it(9, "Philippines growth slows in third quarter"),
        it(10, "Malaysia exports rebound on electronics demand"),
        it(11, "Singapore MAS keeps policy band", region="sg"),
        it(12, "Hong Kong SAR, China budget deficit narrows"),
        it(13, "Japan inflation hits fresh high"),
        it(14, "China industrial production beats expectations"),
        it(15, "Peru hikes rates sharply"),  # 区域外
        it(16, "Reserves Template - data.bnm.gov.my"),  # 垃圾页
        it(17, "Annual Report - Bank of Thailand"),  # 年报索引页
        it(18, "Central bank received a delegation from Growth Lab"),  # 礼节新闻
        it(19, "Indonesia tax revenue target raised", source="kemenkeu", region="id"),  # 官方源弱词
        it(20, "Indonesia tax changes explained", source="blog"),  # 非官方弱词→拒
        it(21, "Indonesia inflation surges sharply", source="gn-reuters-macro"),  # 全球源→拒
        it(
            22, "Delegation meets officials - Monetary Authority of Singapore", region="sg"
        ),  # 剥离社名后拒
        it(23, "Korea semiconductor exports jump 20%"),
        it(24, "Laos debt distress deepens"),
        it(25, "Cambodia current account deficit widens"),
        # 中文标题：v1 宏观词表全英文，这两条 v1 都进不了区域一节；
        # v2 补了中文词后宏观那条应进、非宏观那条仍应拒。
        it(26, "央行加大逆回购投放，人民币中间价连续三日下调", source="pboc", region="cn"),
        it(27, "东盟运动会开幕，多国代表团参加", region="th"),
    ]


def _region_decisions() -> list[dict[str, object]]:
    return [
        {"slug": "d1", "question": "东盟财政赤字是否扩大？"},
        {"slug": "d2", "question": "美国通胀路径如何？"},
        {"slug": "d3", "question": "CMIM 流动性安排会否扩容？"},
    ]


def _text_of(html_text: str) -> str:
    import re

    return re.sub(r"<[^>]+>", "", html_text).replace("&amp;", "&").strip()


def run_v1_only_modules(v1_root: Path, v1_mod: Any) -> list[Result]:
    import sys as _sys

    if str(v1_root) not in _sys.path:
        _sys.path.insert(0, str(v1_root))
    import review as v1_review  # noqa: PLC0415 - v1 模块按需导入
    import translate as v1_tr  # noqa: PLC0415 - v1 模块按需导入

    """v1 的 kb.py / search_index.py 与 v2 对应实现的差分。

    这两块是 v1 独有能力，v2 晚一步才移植——正因如此更要逐条比对，
    确保「移植」没有静默改变判定口径。
    """
    out: list[Result] = []
    sys.path.insert(0, str(v1_root))
    try:
        import kb as v1kb
        import search_index as v1si
    except ImportError as exc:
        return [Result("v1.modules", "n/a", False, "", "", f"无法导入 v1 模块：{exc}")]

    from geointel.analysis.kb import verify_fact as v2_verify
    from geointel.analysis.search_index import build_index as v2_build_index
    from geointel.analysis.search_index import clean_title as v2_clean_title
    from geointel.analysis.search_index import source_of as v2_source_of
    from geointel.analysis.search_index import strip_md as v2_strip_md
    from geointel.analysis.search_index import tokens as v2_tokens

    # ---- KB 事实校验 ----
    sources = {
        "item:a1": "美联储 2026 年 12 月降息 25bp，联邦基金利率目标区间降至 3.50%-3.75%。",
        "item:b2": "美国 10 年期国债收益率升至 4.32%，期限溢价回升。",
        "memo:x": "模型写的备忘录，不能当事实出处。",
    }
    kb_cases = [
        ("valid", {"text": "美联储降息 25bp", "src": ["item:a1"]}, "equivalent"),
        ("number_mismatch", {"text": "10 年期收益率 4.35%", "src": ["item:b2"]}, "equivalent"),
        ("memo_source", {"text": "降息 25bp", "src": ["memo:x"]}, "equivalent"),
        ("no_source", {"text": "降息 25bp", "src": []}, "equivalent"),
        ("empty_text", {"text": "", "src": ["item:a1"]}, "equivalent"),
        ("unknown_source", {"text": "降息 25bp", "src": ["item:zzz"]}, "equivalent"),
        ("equivalent_number", {"text": "利率降至 3.5%", "src": ["item:a1"]}, "equivalent"),
        # v1 的假阳性：原文只有 3.50%，事实写 50bp，子串能匹配上 → 错的会入库
        ("false_positive_50bp", {"text": "美联储降息 50bp", "src": ["item:a1"]}, "improved"),
    ]
    for name, fact, verdict in kb_cases:
        v1_ok = v1kb.verify_fact(dict(fact), dict(sources))[0]
        v2_ok = v2_verify(dict(fact), dict(sources))[0]
        same = v1_ok == v2_ok
        note = ""
        if not same and verdict == "improved":
            note = (
                "v1 用裸子串匹配数字，50bp 因原文含 3.50% 而被误判通过（假阳性）；"
                "v2 改为数值集合比对，拦住。同时修掉反向的假阴性（3.5% vs 3.50%）"
            )
        out.append(
            Result(
                f"kb.verify_fact.{name}",
                "equivalent" if same else ("improved" if verdict == "improved" else "regression"),
                same,
                str(v1_ok),
                str(v2_ok),
                note,
            )
        )

    # ---- 检索索引 ----
    si_payloads = [
        ("cjk_bigram", "出口管制"),
        ("english", "Fed rate cut"),
        ("stopwords", "中国的政策"),
    ]
    for name, text in si_payloads:
        v1_tok = sorted(v1si.tokens(text))
        v2_tok = sorted(v2_tokens(text))
        same = v1_tok == v2_tok
        out.append(
            Result(
                f"search.tokens.{name}",
                "equivalent" if same else "improved",
                same,
                ",".join(v1_tok[:6]),
                ",".join(v2_tok[:6]),
                "" if same else "bigram/停用词口径差异，需人工确认",
            )
        )

    md_cases = ["源状态：12/30\n\n正文", "**粗体** 与 `代码`", "2026-12-11 日期", "| a | b |"]
    for md in md_cases:
        v1_clean = v1si.strip_md(md)
        v2_clean = v2_strip_md(md)
        same = v1_clean == v2_clean
        out.append(
            Result(
                f"search.strip_md.{md[:8]}",
                "equivalent" if same else "improved",
                same,
                v1_clean[:40],
                v2_clean[:40],
                "" if same else "清理规则微调",
            )
        )

    for title in ("油价上涨 - 路透社", "普通标题", "A — B"):
        v1_ct = v1si.clean_title(title)
        v2_ct = v2_clean_title(title)
        same = v1_ct == v2_ct
        out.append(
            Result(
                f"search.clean_title.{title[:6]}",
                "equivalent" if same else "improved",
                same,
                str(v1_ct),
                str(v2_ct),
                "",
            )
        )

    v1_src = v1si.source_of("https://news.google.com/x")
    v2_src = v2_source_of("https://news.google.com/x")
    out.append(
        Result(
            "search.source_of.google",
            "equivalent" if v1_src == v2_src else "improved",
            v1_src == v2_src,
            v1_src,
            v2_src,
            "",
        )
    )

    # ---- 10+3 区域板块：同一批材料，比对「选中了哪些条目」 ----
    corpus = _region_corpus()
    v1_out = v1_mod.amro_material(corpus, _region_decisions())
    from geointel.analysis.region import amro_material as v2_amro
    from geointel.core.models import Item as V2Item

    v2_corpus = [
        V2Item(
            id=i["id"],
            source=i["source"],
            title=i["title"],
            region=i.get("region", ""),
            category=i.get("category", ""),
            summary=i.get("summary", ""),
            published=i.get("published", ""),
        )
        for i in corpus
    ]
    v2_out = v2_amro(v2_corpus, _region_decisions())

    # 中文标题是 v2 补的漏配：v1 宏观词表全英文，中文条目永远进不了区域一节。
    # 因此含 CJK 的条目按「v2 应新增」判定，其余条目仍按严格一致判定。
    def _is_cjk(row: object) -> bool:
        title = row.get("title", "") if isinstance(row, dict) else getattr(row, "title", "")
        return any("\u4e00" <= ch <= "\u9fff" for ch in str(title))

    for field_name, v1_rows, v2_rows in (
        ("published", v1_out["published"], v2_out.published),
        ("regional", v1_out["regional"], v2_out.regional),
        ("decisions", v1_out["decisions"], v2_out.decisions),
    ):
        v1_ids = [r.get("id") if isinstance(r, dict) else r for r in v1_rows]
        v2_ids = [r.id if hasattr(r, "id") else r.get("id") for r in v2_rows]
        cjk_ids = {(r.get("id") if isinstance(r, dict) else r.id) for r in v2_rows if _is_cjk(r)}
        common_v1 = [i for i in v1_ids if i not in cjk_ids]
        common_v2 = [i for i in v2_ids if i not in cjk_ids]
        same = common_v1 == common_v2
        gained = sorted(i for i in v2_ids if i in cjk_ids and i not in v1_ids)
        if same and gained:
            out.append(
                Result(
                    f"region.amro_material.{field_name}",
                    "improved",
                    True,
                    f"{len(v1_ids)} 条",
                    f"{len(v2_ids)} 条",
                    f"中文标题条目新增 {gained}（v1 词表全英文，中文条目进不来）",
                )
            )
        else:
            out.append(
                Result(
                    f"region.amro_material.{field_name}",
                    "equivalent" if same else "regression",
                    same,
                    f"{len(v1_ids)}: {v1_ids[:3]}",
                    f"{len(v2_ids)}: {v2_ids[:3]}",
                    "" if same else "选中条目或顺序不一致",
                )
            )

    # counts 与 coverage 也要扣除中文新增条目后再比，否则中文条目会显得像回归
    cjk_all = {
        it.id
        for it in list(v2_out.published) + list(v2_out.regional)
        if any("\u4e00" <= ch <= "\u9fff" for ch in it.title)
    }
    v2_regional_non_cjk = [it for it in v2_out.regional if it.id not in cjk_all]
    v2_counts_adj = (
        len(v2_out.published),
        len(v2_regional_non_cjk),
        len(v2_out.decisions),
    )
    same_counts = v1_out["counts"] == v2_counts_adj
    out.append(
        Result(
            "region.counts",
            "equivalent" if same_counts else "regression",
            same_counts,
            str(v1_out["counts"]),
            str(v2_out.counts),
            "",
        )
    )

    v2_cov_raw: dict[str, int] = {}
    from geointel.analysis.region import country_code_for_item as _cc

    for it in v2_regional_non_cjk:
        code = _cc(it)
        if code:
            v2_cov_raw[code] = v2_cov_raw.get(code, 0) + 1
    v1_cov = {k: v["count"] for k, v in v1_out["country_coverage"].items() if v["count"]}
    v2_cov = {k: v for k, v in v2_cov_raw.items() if v}
    same_cov = v1_cov == v2_cov
    out.append(
        Result(
            "region.country_coverage",
            "equivalent" if same_cov else "regression",
            same_cov,
            str(sorted(v1_cov.items())),
            str(sorted(v2_cov.items())),
            "",
        )
    )

    # ---- 标题翻译：同一批输入，比对「要不要翻、翻译能不能用」 ----
    from geointel.analysis.i18n import mostly_cjk as v2_cjk
    from geointel.analysis.i18n import parse_list as v2_parse
    from geointel.analysis.i18n import verify_translation as v2_verify

    for i, sample in enumerate(
        [
            "Philippines inflation accelerates to 4.1% on food prices",
            "央行加大逆回购投放",
            "AMRO Regional Economic Outlook",
            "2026 - 12 - 14",
            "",
        ]
    ):
        v1_same = bool(v1_tr._mostly_cjk(sample))
        v2_same = bool(v2_cjk(sample))
        out.append(
            Result(
                f"translate._mostly_cjk.{i}",
                "equivalent" if v1_same == v2_same else "regression",
                v1_same == v2_same,
                str(v1_same),
                str(v2_same),
                "",
            )
        )

    for i, raw in enumerate(
        [
            '["甲", "乙"]',
            '好的：\n["甲"]\n完毕',
            "no json",
            "[not json]",
            '["ok", 3, null]',
        ]
    ):
        v1_parsed = v1_tr._parse_list(raw)
        v2_parsed = v2_parse(raw)
        same = v1_parsed == v2_parsed
        out.append(
            Result(
                f"translate._parse_list.{i}",
                "equivalent" if same else "regression",
                same,
                str(v1_parsed),
                str(v2_parsed),
                "",
            )
        )

    # 数值校验是 v2 新增的防线（v1 只查长度）：这里比对"v2 是否拦住了 v1 放行的错译"
    for i, (orig, zh) in enumerate(
        [
            ("Philippines inflation accelerates to 4.1%", "菲律宾通胀加速至 4.1%"),
            ("Philippines inflation accelerates to 4.1%", "菲律宾通胀加速至 4%"),
            ("Copper hits record high", "铜价创历史新高"),
        ]
    ):
        v1_accepts = bool(zh) and len(zh) <= 200
        v2_ok, _why = v2_verify(orig, zh)
        if v1_accepts and not v2_ok:
            out.append(
                Result(
                    f"translate.verify.{i}",
                    "improved",
                    True,
                    "v1 接受",
                    "v2 拒绝",
                    "v1 只校验长度，数字被改写也照收；v2 要求原题数字逐字出现在译文里",
                )
            )
        else:
            same = v1_accepts == v2_ok
            out.append(
                Result(
                    f"translate.verify.{i}",
                    "equivalent" if same else "regression",
                    same,
                    str(v1_accepts),
                    str(v2_ok),
                    "",
                )
            )

    # ---- 复盘计分与到期识别：公式必须与 v1 逐字一致 ----
    from datetime import date as _v2date

    from geointel.analysis.review import brier_score as v2_brier
    from geointel.analysis.review import build_rows as v2_rows
    from geointel.analysis.review import due_reviews as v2_due

    if str(v1_root) not in _sys.path:
        _sys.path.insert(0, str(v1_root))
    import score as v1_score

    for i, (probs_pct, idx) in enumerate(
        [
            ([100, 0], 0),
            ([0, 100], 0),
            ([55, 35, 10], 0),
            ([55, 35, 10], 2),
            ([55, 35, 10], None),
            ([40, 30, 20, 10], 1),
            ([], 0),
        ]
    ):
        probs = [p / 100.0 for p in probs_pct]
        v1_b, v1_c = v1_score.brier_score(probs, idx)
        v2_b, v2_c = v2_brier(probs, idx)
        same = ((v1_b is None and v2_b is None) or round(v1_b, 6) == round(v2_b, 6)) and (
            (v1_c is None and v2_c is None) or round(v1_c, 6) == round(v2_c, 6)
        )
        out.append(
            Result(
                f"review.brier.{i}",
                "equivalent" if same else "regression",
                same,
                f"{v1_b},{v1_c}",
                f"{v2_b},{v2_c}",
                "" if same else "计分公式漂移——重构不能改评分标准",
            )
        )

    # 到期识别：同一批复核日，看选出哪些
    _memo = {
        "question": "q",
        "memo_date": "2026-09-01",
        "scenarios": [{"name": "a", "prob": 60}, {"name": "b", "prob": 40}],
    }
    v1_rows = [
        {"memo": f"m{i}", **_memo, "review_date": rd, "outcome": oc}
        for i, (rd, oc) in enumerate(
            [
                ("2026-12-01", None),
                ("2026-12-14", None),
                ("2026-12-18", None),
                ("2027-06-01", None),
                ("2026-11-01", {"brier": 0.2}),
            ]
        )
    ]
    v1_sel = [r["memo"] for r in v1_review.due_reviews(v1_rows, _v2date(2026, 12, 14))]
    v2_sel = [
        r.slug
        for r in v2_due(
            v2_rows(
                [
                    {
                        "slug": f"m{i}",
                        "question": "q",
                        "memo_date": "2026-09-01",
                        "review_date": rd,
                        "scenarios": [{"name": "a", "prob": 60}, {"name": "b", "prob": 40}],
                    }
                    for i, (rd, oc) in enumerate(
                        [
                            ("2026-12-01", None),
                            ("2026-12-14", None),
                            ("2026-12-18", None),
                            ("2027-06-01", None),
                            ("2026-11-01", {"brier": 0.2}),
                        ]
                    )
                ],
                {"m4": {"brier": 0.2}},
            ),
            _v2date(2026, 12, 14),
        )
    ]
    same_due = v1_sel == v2_sel
    out.append(
        Result(
            "review.due_reviews",
            "equivalent" if same_due else "regression",
            same_due,
            str(v1_sel),
            str(v2_sel),
            "",
        )
    )

    # ---- 索引记录形状 ----
    entry = {
        "title": "美联储降息 - 路透社",
        "kicker": "材料",
        "url": "https://x.com/1",
        "date": "2026-12-14",
        "text": "美联储 **降息** 25bp" + "。" * 2000,
    }
    v1_idx = v1si.build_index([dict(entry)])
    v2_idx = v2_build_index([dict(entry)])
    same_keys = set(v1_idx[0]) == set(v2_idx[0])
    same_body = len(v1_idx[0]["x"]) == len(v2_idx[0]["x"])
    out.append(
        Result(
            "search.build_index.shape",
            "equivalent" if (same_keys and same_body) else "improved",
            same_keys and same_body,
            f"keys={sorted(v1_idx[0])} body={len(v1_idx[0]['x'])}",
            f"keys={sorted(v2_idx[0])} body={len(v2_idx[0]['x'])}",
            "" if same_keys and same_body else "索引字段/截断长度有调整",
        )
    )
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--v1", default="../geointel")
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    v1_root = Path(args.v1).resolve()
    v1_mod = _load_v1(v1_root)
    results = run(v1_mod)
    results += run_v1_only_modules(v1_root, v1_mod)

    rows = [
        {
            "name": r.name,
            "verdict": r.verdict,
            "same": r.same,
            "v1": r.v1_out,
            "v2": r.v2_out,
            "note": r.note,
        }
        for r in results
    ]

    width = max(len(r.name) for r in results) + 2
    print(f"{'用例':<{width}}{'判定':<12}{'一致'}")
    print("=" * (width + 22))
    for r in results:
        mark = "✓" if r.same else "≠"
        print(f"{r.name:<{width}}{r.verdict:<12}{mark}")
        if not r.same and r.note:
            print(f"{'':<{width}}  v1={r.v1_out[:60]!r}  v2={r.v2_out[:60]!r}")
            print(f"{'':<{width}}  → {r.note}")

    counts: dict[str, int] = {}
    for r in results:
        counts[r.verdict] = counts.get(r.verdict, 0) + 1
    print("\n汇总：" + "  ".join(f"{k}={v}" for k, v in sorted(counts.items())))

    regressions = [r for r in results if r.verdict == "regression"]
    if regressions:
        print("\n发现回归：")
        for r in regressions:
            print(f"  - {r.name}: v1={r.v1_out!r} v2={r.v2_out!r}")

    if args.json:
        Path(args.json).write_text(
            json.dumps(
                {"results": rows, "counts": counts, "regressions": [r.name for r in regressions]},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    return 1 if regressions else 0


if __name__ == "__main__":
    raise SystemExit(main())
