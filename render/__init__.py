#!/usr/bin/env python3
"""render.py -- 把 digest / decisions / alerts 渲染成静态站点。

设计取向：一份给人读的报告。单栏居中、衬线标题、发丝线分节、
正文首行缩进；只保留读者需要的信息，运维数字（库存条数、生成耗时、
触发 ID、命中计数）一律不上页面。

零外部依赖、零外链资源（CSS 内联）；支持 prefers-color-scheme 与打印。
"""
import html
try:  # POSIX 有 fcntl；Windows 用 msvcrt.locking 做同一件事（跨进程建站锁）
    import fcntl as _fcntl
except ImportError:  # pragma: no cover — 平台分支
    _fcntl = None  # type: ignore[assignment]
import time
from contextlib import contextmanager
import site_style
from md import md2html
from site_paths import href
from site_shell import NAV_ITEMS, WORDMARK, page
import log
import os
import re
import sys
from datetime import datetime, timezone
from typing import Any

from .common import (  # noqa: F401 — re-export，render.xxx 公共 API 不变
    CITE_SRC_RE, _SOURCE_ALIASES, _SOURCE_NAMES, _fmt_brier, _localize_citations,
    _source_aliases, _source_count, _source_name, _strip_publisher, build_methodology,
    build_methodology_page, cn_date, frontmatter, load_json, load_score_rows, load_scores,
    read_dir, write,
)
from .track_record import (  # noqa: F401 — re-export，render.xxx 公共 API 不变
    _due_reviews_block, _memo_scenarios, _unscored_memos, build_calibration_page,
    build_track_record, build_track_record_page,
)
from .digest import (  # noqa: F401 — re-export，render.xxx 公共 API 不变
    FENCE_RE, LINK_LINE, OPS_LINE, _OBS_CMP_RE, _OBS_LINE_RE, _VALUE_OPS,
    _active_question_slugs, _dedupe_alert_links, _display_title,
    _drop_false_value_chunks, _only_active_chunks, build_alerts_page,
    build_digest_pages, build_homepage, clean_alert, strip_data_blocks, strip_lede,
    strip_ops, strip_regional_panel,
)
from .macro import (  # noqa: F401 — re-export，render.xxx 公共 API 不变
    AMRO_REGIONAL_CATEGORIES, ASEAN3_LENS, COUNTRY_CODES, COUNTRY_NAMES_ZH,
    CORE_MACRO_TERMS, DECISION_TERMS, FIG_MARK_RE, FX_ABS_1M, FX_DEP_3M, FX_DEP_3M_HIGH,
    INSTITUTION_CATEGORIES, INSTITUTION_TERMS, JUNK_TERMS, LENS_DIR, REGION_GROUP_TO_CODE,
    REGION_TERMS, SCOPE_ZH_CANON, WEAK_MACRO_TERMS, _BOLD_LINE_RE, _GLOBAL_ONLY,
    _QUARTER_GENERIC, _SCOPE_OLD_RE, _acceptable, _amro_figures, _amro_lede_block,
    _amro_read_block, _cite_html, _country_code_for_item, _decision_rows, _diversify,
    _e, _evidence_rows, _expand_figures, _figure_library, _fx_signals, _hit, _is_english,
    _item_rows, _judge_parts, _load_items, _macro_country_coverage_panel,
    _macro_fx_panel, _macro_fx_pointer, _macro_indicator_panel, _macro_journal_panel,
    _macro_judgement_cards, _macro_kpi_strip, _macro_settlement, _macro_weekly_panel,
    _macro_weekly_rows, _md_list_items, _md_ol_items, _md_with_figures, _mj_cond_text,
    _mj_fmt, _normalize_scope, _pct_text, _prob_bars, _quarter_cover, _quarter_label,
    _quarter_meta, _quarter_title, _quarter_toc, _quarterly_files, _quarterly_panel,
    _region_group, _scenario_table, _space_after_headline, _split_chain, _strip_report_head,
    _thesis_parts, amro_material, build_amro, load_lens,
)

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "out")
SITE = os.path.join(HERE, "docs")

CONFIDENCE_CN = {"low": "低", "medium": "中", "high": "高"}



# 判断账本层（可选模块）：导入失败时保持 None，相关板块自动降级不渲染。
# 它的 CSS 追加在 site_style 里做（样式归 site_style 管）。
_lv: Any = None
try:
    import ledger_view as _lv  # noqa: E402
except Exception as exc:  # noqa: BLE001
    log.debug("render.ledger_view_unavailable", error=str(exc)[:200])

_score: Any = None
try:
    import score as _score  # noqa: E402, F401 — 子模块经 common.pkg()._score 读取
except Exception as exc:  # noqa: BLE001
    log.debug("render.score_unavailable", error=str(exc)[:200])






def _memo_nav_section(name, slug, by_slug):
    """同题前后衔接：上一版（更早日期）与下一版（更新日期），避免读完一版就断链。"""
    versions = by_slug.get(slug) or []
    names = [v[0] for v in versions]  # 倒序：最新在前
    try:
        idx = names.index(name)
    except ValueError:
        return ""
    left = ""
    if idx + 1 < len(names):
        prev_name = names[idx + 1]
        left = ('<div class="prev"><span class="label">上一版</span>'
                '<a href="%s">%s</a></div>'
                % (href("/decisions/%s.html" % prev_name),
                   html.escape(prev_name[:10])))
    right = ""
    if idx > 0:
        next_name = names[idx - 1]
        right = ('<div class="next"><span class="label">下一版</span>'
                 '<a href="%s">%s</a></div>'
                 % (href("/decisions/%s.html" % next_name),
                    html.escape(next_name[:10])))
    if not left and not right:
        return ""
    return ('<nav class="memo-nav" aria-label="同题历次版本">%s%s</nav>'
            % (left or "<div></div>", right or "<div></div>"))


def materials_section(extra):
    """备忘录尾部的「材料出处」清单：编号 → 原文链接 + 来源 + 日期。

    extra["materials"] 由 decide.py 落盘（编号/标题/来源/发布日期/链接）。
    没有该字段（旧备忘录）返回空串，页面不出现空节。
    """
    mats = extra.get("materials")
    if not isinstance(mats, list) or not mats:
        return ""
    items = []
    for m in mats:
        if not isinstance(m, dict):
            continue
        n = m.get("n")
        link = (m.get("link") or "").strip()
        original_title = str(m.get("title") or "").strip()
        try:
            import translate as _translate
            title = _translate.load_cache().get(original_title) or original_title
        except Exception:
            title = original_title
        title_attr = (' title="%s"' % html.escape(original_title)) if title != original_title else ""
        src = str(_source_name(str(m.get("source") or "").strip())).strip()
        day = str(m.get("published") or "").strip()
        bits = [b for b in (src, day) if b]
        note = "，".join(bits)
        if link:
            inner = '<a href="%s" rel="nofollow"%s>%s</a>' % (html.escape(link, quote=True),
                                                               title_attr, html.escape(title or link))
        else:
            inner = html.escape(title or "（无标题）")
        items.append(
            '<li><span class="mat-n">[%s]</span> %s%s</li>'
            % (html.escape(str(n)), inner,
               ' <span class="src">（%s）</span>' % html.escape(note) if note else ""))
    if not items:
        return ""
    return ('<details class="mat-details"><summary>材料出处（%d 条）</summary>'
            '<ul class="index-list mat-list">' % len(items) +
            "".join(items) + "</ul></details>")


def exit_code(summary):
    """渲染结果的退出码：有站内死链 → 3，否则 0。

    单独成函数是为了可测：进程退出码没法在单元测试里断言，
    但「什么情况算失败」这条规则必须被测住。
    """
    return 3 if (summary or {}).get("dead_links") else 0


def check_links(site_dir=None):
    """站内一致性门禁：所有本地 href/src 都必须有对应文件。返回 [(页面, 链接)]。

    这是 render 与 bench 共用的**唯一实现**。之前 bench 里有一份、
    render.py 没有——于是「死链」只有自检能看见，而真正生成站点的那一步
    退出码永远是 0：run-*.sh 取的是后续 publish.sh 的退出码，
    systemd 与 health 都不知道这轮渲染其实是坏的。

    判定口径：
    - 绝对 URL（http:、mailto:、data: 等）不查；
    - 含 `+` 或 `{` 的跳过（浏览器端拼接的模板串，静态不可校验）；
    - `/geointel/x` 与 `/x` 都解析到站点根；相对路径按页面所在目录解析；
    - <script> 内容先剔掉，避免把 JS 里的字符串当成链接。
    """
    site_dir = site_dir or SITE
    if not os.path.isdir(site_dir):
        return []
    broken = []
    for dp, _dirs, files in os.walk(site_dir):
        for fn in files:
            if not fn.endswith(".html"):
                continue
            path = os.path.join(dp, fn)
            try:
                with open(path, encoding="utf-8") as f:
                    text = f.read()
            except OSError:
                continue
            text = re.sub(r"<script\b.*?</script>", "", text, flags=re.S)
            for url in re.findall(r'(?:href|src)="([^"#?]+)', text):
                if re.match(r"^[a-z]+:", url) or "+" in url or "{" in url:
                    continue
                if url.startswith("/geointel/"):
                    target = os.path.join(site_dir, url[len("/geointel/"):])
                elif url.startswith("/"):
                    target = os.path.join(site_dir, url[1:])
                else:
                    target = os.path.normpath(os.path.join(dp, url))
                if not os.path.exists(target):
                    broken.append((os.path.relpath(path, site_dir), url))
    return broken


_BUILD_LOCK = None


def _build_lock_path():
    # 放在仓库内（docs/ 的父目录），dev/云机同盘、无需额外配置。
    # .gitignore 追加 render.lock 以免被提交。
    return os.path.join(HERE, "render.lock")


@contextmanager
def _build_lock():
    """跨进程串行化建站。

    背景（2026-12-25）：Persistent=true 的 geointel 多任务在冻结恢复后同时补跑
    （decide / macro-daily / market / watch），各自都会 render.build() 重建同一份
    docs/。它们会互相踩 search.json.tmp / 删除正在写的页面，产生
    FileNotFoundError 或半截站点。用 flock 让同一时刻只有一个 build。
    可重入：同进程内嵌套调用（测试等）直接放行。
    """
    global _BUILD_LOCK
    if _BUILD_LOCK is not None:
        yield
        return
    fd = os.open(_build_lock_path(), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        # 最多等 5 分钟（正常 build 只需几秒；超时说明有异常，不要无限阻塞 timer）
        deadline = time.monotonic() + 300
        while True:
            try:
                if _fcntl is not None:
                    _fcntl.flock(fd, _fcntl.LOCK_EX | _fcntl.LOCK_NB)
                else:  # Windows
                    import msvcrt
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                break
            except (BlockingIOError, OSError):
                if time.monotonic() >= deadline:
                    raise TimeoutError("render.build: 等建站锁超过 300s")
                time.sleep(0.2)
        _BUILD_LOCK = fd
        try:
            yield
        finally:
            _BUILD_LOCK = None
            try:
                if _fcntl is not None:
                    _fcntl.flock(fd, _fcntl.LOCK_UN)
                else:  # Windows
                    import msvcrt
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError as exc:
                log.debug("render.build_unlock_failed", error=str(exc)[:200])
    finally:
        os.close(fd)


def build():
    with _build_lock():
        return _build_locked()


def _build_locked():
    os.makedirs(SITE, exist_ok=True)
    import kb as _kb
    import kb_refs as _kbr
    _kb_table = _kb.link_table(_kb.all_entries(), href)
    # 参考术语补位：自动词条优先，外部术语补上
    for _w, _u in _kbr.link_table(_kbr.all_refs(), href).items():
        _kb_table.setdefault(_w, _u)

    def _kbl(h):  # 正文里提到的词条自动链接到知识库
        return _kb.linkify(h, _kb_table)
    digests = read_dir("digest")
    decisions = read_dir("decisions")
    alerts = read_dir("alerts")

    digest_entries = build_digest_pages(digests, _kbl)

    decision_entries = []
    seen_slugs = set()
    all_questions = {}
    # 同题版本链（倒序）：先扫一遍文件名分组，详情页底部才能挂上一版/下一版，
    # 避免读完最新版就无路可退、或读旧版找不到更新版。
    by_slug = {}
    for _p in decisions:
        _n = os.path.splitext(os.path.basename(_p))[0]
        _m = re.match(r"^(\d{4}-\d\d-\d\d)-(.+)$", _n)
        _slug = _m.group(2) if _m else _n
        by_slug.setdefault(_slug, []).append((_n, _m.group(1) if _m else ""))
    for _slug in by_slug:
        by_slug[_slug].sort(reverse=True)
    scores = load_scores()
    try:
        _lv_rows = _lv.load_all() if _lv else []
    except Exception:  # noqa: BLE001
        _lv_rows = []
    for path in decisions:
        name = os.path.splitext(os.path.basename(path))[0]
        meta, body = frontmatter(path)
        extra = load_json(path[:-3] + ".json")
        question = meta.get("question") or extra.get("question") or name
        all_questions[name] = question
        day = name[:10] if re.match(r"^\d{4}-\d\d-\d\d", name) else ""
        conf_raw = str(extra.get("confidence") or "").strip()
        conf = CONFIDENCE_CN.get(conf_raw.lower(), conf_raw)
        under = []
        if conf:
            under.append("置信度 %s" % conf)
        if name in scores:
            under.append("结构分 %s/100" % scores[name])
        if isinstance((extra.get("analysis") or {}).get("score"), (int, float)):
            under.append("分析分 %s/100" % extra["analysis"]["score"])
        if extra.get("review_date"):
            under.append("复盘 %s" % extra["review_date"])
        if meta.get("horizon_days"):
            under.append("视界 %s 天" % meta["horizon_days"])
        _m2 = re.match(r"^\d{4}-\d\d-\d\d-(.+)$", name)
        _slug = _m2.group(1) if _m2 else name
        _lv_top = ""
        if _lv:
            try:
                _lv_top = _lv.thesis_html(extra.get("thesis"))
                _mine = [r for r in _lv_rows if r["memo"] == name]
                if _mine:
                    _lv_top += "<h2>子预测（自动结算）</h2>" + _lv.forecast_table(_mine, href("/decisions/"))
            except Exception:  # noqa: BLE001
                _lv_top = ""
        _body_html = (_lv_top + _kbl(md2html(strip_data_blocks(strip_ops(strip_lede(body))))) +
                      '<p class="note">—— 正文完 ——</p>' +
                      materials_section(extra) +
                      _memo_nav_section(name, _slug, by_slug))
        write(os.path.join("decisions", name + ".html"),
              page(question, "决策备忘录", _body_html, "decisions",
                   under=under, big=False))
        # 旧日期的备忘录页面保留（可回看同一问题此前的判断），
        # 但索引只列每个 slug 的最新一条，否则周度重跑后首页会重复堆叠。
        m = re.match(r"^\d{4}-\d\d-\d\d-(.+)$", name)
        slug = m.group(1) if m else name
        if slug in seen_slugs:
            continue
        seen_slugs.add(slug)
        decision_entries.append({
            "name": name, "question": question, "day": day,
            "conf": conf, "score": scores.get(name), "extra": extra,
            "url": href("/decisions/" + name + ".html"),
        })

    # 决策索引：按日期倒序列出全部版本（不只每题最新一版）——
    # 判断留痕要能顺着日期看，缺日期会让人以为漏发了判断。
    latest_names = {e["name"] for e in decision_entries}
    all_entries = []
    for path in decisions:
        name = os.path.splitext(os.path.basename(path))[0]
        meta, _body = frontmatter(path)
        extra = load_json(path[:-3] + ".json")
        question = meta.get("question") or extra.get("question") or name
        day = name[:10] if re.match(r"^\d{4}-\d\d-\d\d", name) else ""
        conf_raw = str(extra.get("confidence") or "").strip()
        all_entries.append({
            "name": name, "question": question, "day": day, "extra": extra,
            "conf": CONFIDENCE_CN.get(conf_raw.lower(), conf_raw),
            "score": scores.get(name),
            "url": href("/decisions/" + name + ".html"),
            "is_latest": name in latest_names,
        })
    all_entries.sort(key=lambda e: (e["day"] or "", e["name"]), reverse=True)
    rows, old_rows = [], []
    for e in all_entries:
        note = []
        if e["conf"]:
            note.append("置信度 %s" % html.escape(e["conf"]))
        if e.get("score") is not None:
            note.append("结构分 %s/100" % e["score"])
        scen = e["extra"].get("scenarios") or []
        if scen:
            top = max(scen, key=lambda s: s.get("prob") or 0)
            note.append("主情景 %s %s%%" % (html.escape(str(top.get("name", ""))), top.get("prob", "")))
        if e["extra"].get("review_date"):
            note.append("复盘 %s" % e["extra"]["review_date"])
        if not e.get("is_latest"):
            note.append("旧版")
        li = (
            '<li><div class="when">%s</div><div><p class="what"><a href="%s">%s</a></p>'
            '<p class="note">%s</p></div></li>'
            % (html.escape(e["day"] or "—"), e["url"], html.escape(e["question"]),
               " · ".join(note) or "—"))
        (rows if e.get("is_latest") else old_rows).append(li)
    total_memos = len(decisions)
    latest_n = len(decision_entries)
    # 主列表只放「每题最新一版」：以前 53 版平铺，同一题出现 8 次，看起来就是重复循环。
    # 旧版不删——折叠在页尾，判断留痕仍在（每篇备忘录底部也有上一版/下一版链）。
    old_html = ""
    if old_rows:
        old_html = ('<details class="dec-archive"><summary>历次版本 · %d 条旧版'
                    '（同一问题的历史判断，按日期倒序）</summary>'
                    '<ul class="index-list">%s</ul></details>'
                    % (len(old_rows), "".join(old_rows)))
    write("decisions.html",
          page("决策备忘录", "情景 · 概率 · 行动建议",
               '<p class="lede">每个条目只回答一个问题：边界、已知事实、关键不确定性、'
               '情景与概率、选项评估、建议动作与触发条件、反面证据、复盘日期。'
               '本页每题只列最新一版（%d 个问题）；同一问题此前的 %d 版判断折叠在页尾，'
               '每篇备忘录底部有「上一版 / 下一版」链；'
               '完整台账与到期对账见<a href="%s">预测战绩</a>。</p>'
               '<ul class="index-list">%s</ul>%s'
               % (latest_n, total_memos - latest_n, href("/track-record.html"),
                  "".join(rows) or "<li>暂无</li>", old_html),
               "decisions"))

    # 告警页
    build_alerts_page(alerts, all_questions)

    # 战绩页：累计 Brier + 已复盘/待复盘 + 每条备忘录预测 vs 结果
    score_rows = build_track_record_page(all_questions, _lv_rows)

    # 概率校准页
    build_calibration_page()

    # 方法论页：静态正文，每次建站重写（内容见 common.build_methodology）
    build_methodology_page()

    # 10+3 宏观研究板块：机构产出 + 区域宏观信号 + 相关判断
    amro = build_amro(decision_entries)

    # G5 全球主线视图：判断 · 结算 · 材料按 pillar 聚合；失败不阻断建站
    pillar_card = ""
    try:
        import pillars_view
        try:
            _p_items = _load_items()
        except Exception:
            _p_items = []
        _pg = pillars_view.group(decision_entries, score_rows, _p_items,
                                 pillars_view.question_pillars())
        write("pillars.html", page("全球宏观主线", "判断 · 结算 · 材料",
                                   pillars_view.body(_pg), "pillars", big=False,
                                   urlpath="/pillars.html"))
        pillar_card = (
            '<div class="track-card"><a href="%s">'
            '<p class="kicker" style="margin:0 0 6px">全球宏观主线</p>'
            "<p>%s</p></a></div>" % (href("/pillars.html"), pillars_view.summary_line(_pg)))
    except Exception:
        pillar_card = ""

    # 全站检索索引（纯静态：search.json + 浏览器端过滤）
    search_entries = []
    for path in digests:
        day = os.path.splitext(os.path.basename(path))[0]
        _m, body = frontmatter(path)
        search_entries.append({"title": cn_date(day) + " 简报", "kicker": "简报",
                               "url": href("/digest/" + day + ".html"), "date": day, "text": body})
    for path in decisions:
        name = os.path.splitext(os.path.basename(path))[0]
        meta, body = frontmatter(path)
        search_entries.append({"title": meta.get("question") or name, "kicker": "决策备忘录",
                               "url": href("/decisions/" + name + ".html"),
                               "date": name[:10] if re.match(r"^\d{4}-\d\d-\d\d", name) else "",
                               "text": body})
    for path in alerts:
        day = os.path.splitext(os.path.basename(path))[0]
        with open(path, encoding="utf-8") as _f:
            search_entries.append({"title": cn_date(day) + " 告警", "kicker": "触发告警",
                                   "url": href("/alerts.html"), "date": day, "text": _f.read()})
    # AMRO 板块的条目也进全站检索，否则站内搜「东盟」搜不到机构材料
    for it in amro["published"] + amro["regional"]:
        search_entries.append({"title": it.get("title") or "", "kicker": "10+3 宏观研究",
                               "url": it.get("link") or href("/macro.html"),
                               "date": (it.get("published") or "")[:10],
                               "text": it.get("summary") or ""})
    import kb
    kb_search, kb_names, kb_links = kb.build_site(write, page, href)
    search_entries += kb_search
    import search_index
    _nav = "".join('<a href="%s">%s</a>' % (href(path), label)
                   for label, path, _key in NAV_ITEMS)
    _nav += '<a class="lang-switch" href="%s">EN</a>' % href("/en/")
    search_index.write_search(SITE, search_entries, site_style.CSS, href("/index.html"), WORDMARK, _nav)

    # 首页：最新简报 + 档案
    build_homepage(digests, digest_entries, score_rows, pillar_card, _kbl, _lv_rows)

    keep = {
        "digest": {os.path.splitext(os.path.basename(p))[0] + ".html" for p in digests},
        "decisions": {os.path.splitext(os.path.basename(p))[0] + ".html" for p in decisions},
        "kb": kb_names,
    }
    for sub, names in keep.items():
        # 空的 kb 集合几乎总是「这个数据库没有知识库」，而不是「所有页面都该删」：
        # 对全新/部分数据库跑 render 时，kb_names 为空曾把 245 个已提交的词条页清空。
        # 其余子目录的 keep 集合来自磁盘上的源文件，空集即确实没有可保留项。
        if sub == "kb" and not names:
            continue
        d = os.path.join(SITE, sub)
        if not os.path.isdir(d):
            continue
        for f in os.listdir(d):
            if f.endswith(".html") and f not in names:
                os.remove(os.path.join(d, f))

    # 英文站：四页（Home / 10+3 Macro / Track record / Methodology），同一份数据。
    # 失败不阻断中文站；en_site 只读 out/ 与账本，不调 LLM。
    try:
        import en_site as _en
        _en.build(OUT, SITE)
    except Exception as exc:  # noqa: BLE001 — 英文页失败不阻断建站
        log.warn("render.en_site_failed", error=str(exc)[:200])

    # 订阅与发现：Atom feed / sitemap / robots（原来三者在线上都是 404）
    try:
        import feeds as _feeds
        from site_shell import SITE_ORIGIN as _origin
        entries = []
        for _d, _meta in digest_entries:
            entries.append({
                "title": "每日简报 · " + cn_date(_d),
                "link": _origin + href("/digest/" + _d + ".html"),
                "updated": _meta.get("generated_at") or (_d + "T00:00:00Z"),
            })
        for _p in decisions:
            _name = os.path.basename(_p)[:-3]
            _meta = frontmatter(_p)[0]
            entries.append({
                "title": _meta.get("question") or _name,
                "link": _origin + href("/decisions/" + _name + ".html"),
                "updated": _meta.get("generated_at") or (_name[:10] + "T00:00:00Z"),
            })
        entries.sort(key=lambda e: e.get("updated") or "", reverse=True)
        write("feed.xml", _feeds.atom(
            entries[:60],
            feed_url=_origin + href("/feed.xml"),
            site_url=_origin + href("/index.html"),
            title="geointel · 每日简报与决策备忘录",
            subtitle="判断留痕，到期对账。",
            updated=entries[0]["updated"] if entries else None))
        _pages = []
        for _dp, _dirs, _fs in os.walk(SITE):
            for _f in _fs:
                if not _f.endswith(".html"):
                    continue
                _full = os.path.join(_dp, _f)
                _rel = os.path.relpath(_full, SITE).replace(os.sep, "/")
                _mod = datetime.fromtimestamp(os.path.getmtime(_full), timezone.utc).strftime("%Y-%m-%d")
                _pages.append((_origin + href("/" + _rel), _mod))
        _pages.sort()
        write("sitemap.xml", _feeds.sitemap(_pages))
        write("robots.txt", _feeds.robots(_origin + href("/sitemap.xml")))
    except Exception as exc:  # noqa: BLE001 — 订阅入口失败不阻断建站
        log.warn("render.feeds_failed", error=str(exc)[:200])

    broken = check_links()
    return {"digests": len(digests), "decisions": len(decisions), "alerts": len(alerts),
            "track_records": len(score_rows), "dead_links": len(broken),
            "dead_samples": broken[:5]}


if __name__ == "__main__":
    # 退出码是契约：死链意味着有页面把读者送到 404，这不该是一个「成功」的渲染。
    # 用 3 而不是 1，便于和「渲染本身崩了」区分。
    summary = build()
    print(summary)
    if summary.get("dead_links"):
        print("render: %d 处站内死链，例如 %s"
              % (summary["dead_links"], summary["dead_samples"]), file=sys.stderr)
    sys.exit(exit_code(summary))
