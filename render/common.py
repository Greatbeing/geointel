"""render.common -- 跨页面共用的小工具：JSON 读取、来源名/引用中文化、方法论正文。

状态（HERE/OUT/SITE、_lv/_score）仍定义在 render/__init__.py：测试会 monkeypatch
render.OUT 等属性，所以子模块在调用时经 pkg() 读包属性，不在 import 时复制一份。
"""
import json
import os
import re
from datetime import datetime

from site_shell import page


def pkg():
    """返回 render 包模块本身（可变状态以包属性为准，见模块 docstring）。"""
    import render
    return render


def frontmatter(path):
    with open(path, encoding="utf-8") as _f:
        raw = _f.read()
    m = re.match(r"^---\n(.*?)\n---\n", raw, flags=re.S)
    meta, body = {}, raw
    if m:
        for line in m.group(1).split("\n"):
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
        body = raw[m.end():]
    return meta, body


def cn_date(day):
    try:
        d = datetime.strptime(day, "%Y-%m-%d")
        return "%d 年 %d 月 %d 日" % (d.year, d.month, d.day)
    except ValueError:
        return day


def read_dir(sub):
    d = os.path.join(pkg().OUT, sub)
    if not os.path.isdir(d):
        return []
    return sorted((os.path.join(d, f) for f in os.listdir(d) if f.endswith(".md")), reverse=True)


def write(rel, content):
    path = os.path.join(pkg().SITE, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as _f:
        _f.write(content)


def load_json(path):
    try:
        with open(path, encoding="utf-8") as _f:
            return json.load(_f)
    except Exception:
        return {}


def load_scores(path=None):
    """读 scores.jsonl：{memo 名: 结构分}。文件缺失返回 {}；坏行跳过，不阻断建站。"""
    path = path or os.path.join(pkg().HERE, "scores.jsonl")
    out = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                s = (row.get("structural") or {}).get("score")
                if row.get("memo") and isinstance(s, (int, float)):
                    out[row["memo"]] = s
    except OSError:
        return {}
    return out


def load_score_rows(path=None):
    """读 scores.jsonl 的整行（战绩页用：需要 outcome 与日期，不只结构分）。

    返回按 (memo_date, memo) 排序的行列表；坏行跳过。"""
    path = path or os.path.join(pkg().HERE, "scores.jsonl")
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and row.get("memo"):
                    rows.append(row)
    except OSError:
        return rows
    rows.sort(key=lambda r: (r.get("memo_date") or "", r.get("memo") or ""), reverse=True)
    return rows


def _fmt_brier(v):
    return "%.3f" % v if isinstance(v, (int, float)) else "—"


def _strip_publisher(title):
    """去掉 Google News 标题尾部的「 - 出版方」，只用于词项匹配。

    出版方名常含宏观词（"Monetary Authority of Singapore"），不剥离的话
    一篇纯礼节新闻也会命中 monetary。只剥最后一段且该段不超过 6 个词；
    更长的段更可能是标题自身的一部分，保持原样。
    """
    title = title or ""
    head, sep, tail = title.rpartition(" - ")
    if not sep or not head.strip() or not tail.strip():
        return title
    if len(tail.split()) > 6:
        return title
    return head


_SOURCE_ALIASES = None


def _source_aliases():
    """英文展示名 -> 中文展示名（含去掉尾部机构后缀的宽松匹配）。

    简报正文里的来源是生成时写下的英文名（Financial Times、Nikkei Asia），
    页面上要统一为中文名；映射只做等值匹配，绝不猜测。
    """
    global _SOURCE_ALIASES
    if _SOURCE_ALIASES is None:
        try:
            with open(os.path.join(pkg().HERE, "sources.json"), encoding="utf-8") as _f:
                data = json.load(_f)
        except Exception:
            data = {}
        rows = data.get("sources") or []
        m = {}
        for r in rows:
            en, zh = (r.get("name") or "").strip(), (r.get("name_zh") or "").strip()
            if en and zh:
                m[en.lower()] = zh
        # 简报正文常写短名（Financial Times / Google News Trade），补别名表
        for en, zh in (data.get("cite_aliases") or {}).items():
            m.setdefault(str(en).lower(), str(zh))
        _SOURCE_ALIASES = m
    return _SOURCE_ALIASES


CITE_SRC_RE = re.compile(r"（([^（）]{2,40})，(\s*)(\d{4}-\d{2}-\d{2}[^）]*)）")


def _localize_citations(html_text):
    """把「（Financial Times，2026-12-10 21:08Z）」里的英文来源换成中文名。

    只替换英文名部分，日期原样；查不到映射就保留原文。
    """
    alias = _source_aliases()

    def repl(m):
        name, sep, tail = m.group(1).strip(), m.group(2), m.group(3)
        zh = alias.get(name.lower())
        if not zh:
            return m.group(0)
        # 英文名换成中文名，原分隔符（半角逗号/空格）与日期原样保留
        return "（%s%s%s）" % (zh, sep or "，", tail)

    return CITE_SRC_RE.sub(repl, html_text or "")


_SOURCE_NAMES = None


def _source_name(sid):
    """信源 id → 展示名。一律取中文名（name_zh），缺失才退回英文名，
    最后才退回 id——页面上不该出现 amro-main 这种内部标识。"""
    global _SOURCE_NAMES
    if _SOURCE_NAMES is None:
        try:
            with open(os.path.join(pkg().HERE, "sources.json"), encoding="utf-8") as _f:
                _SOURCE_NAMES = {s["id"]: s.get("name_zh") or s.get("name") or s["id"]
                                 for s in json.load(_f)["sources"]}
        except Exception:
            _SOURCE_NAMES = {}
    return _SOURCE_NAMES.get(sid or "", sid or "")


def _source_count():
    """信源数从 sources.json 现算，避免文案里的数字和配置脱节。"""
    try:
        with open(os.path.join(pkg().HERE, "sources.json"), encoding="utf-8") as _f:
            return len(json.load(_f)["sources"])
    except Exception:
        return 0


def build_methodology():
    """方法论页正文（静态）。讲清这套系统怎么下判断、怎么被检验、边界在哪。"""
    return (
        '<p class="lede">geointel 不是新闻聚合站。它每天读公开材料，给主权外贷与区域宏观'
        "问题写带概率的判断，把判断钉在到期日上，到期认账。下面是这套做法的规则。</p>"

        "<h2>1. 判断长什么样</h2>"
        "<p>每份决策备忘录回答一个问题，固定九节：问题与边界、已知事实、关键不确定性、"
        "情景与概率、选项评估、建议与触发条件、反面证据与证伪条件、复盘日期、历史周期代价对照。"
        "情景必须互斥、概率合计 100；建议必须能执行，禁止「密切关注」这类空话；每个触发条件"
        "都要写明可观测指标、阈值与触发后动作。</p>"

        "<h2>2. 只说材料里有的</h2>"
        "<p>每条事实、每个情景观察点都必须带材料编号 [n]，编号在备忘录末尾对应来源、日期与原文链接。"
        "材料不足就直接写「材料不足」，不让模型补。硬数据表（利率/汇率）是唯一可用的市场数值来源，"
        "备忘录里的数字必须与表一致。另有一层确定性接地校验：已知事实与历史对照两节里出现的数字，"
        "若在材料、触发阈值和硬数据表里都找不到出处，会被标记并留在记录里——不改分，但可审计。</p>"

        "<h2>3. 给概率，不给形容词</h2>"
        "<p>「可能」「或将」不算判断。备忘录写情景概率、触发条件、证伪条件和复盘日期；"
        "同一问题每隔数日生成新版时，系统会把上一版的情景与概率一起交给模型，新版必须逐项说明"
        "概率为何上调、下调或不变、证据是什么——概率变化要有理由，不能每次从零编一套。</p>"

        "<h2>4. 到期对账</h2>"
        "<p>复核日到了，由人登记实际走向（系统不猜「发生了什么」），然后计算 Brier 分："
        "Brier = (1/N) × Σ(pᵢ − oᵢ)²，越低越准；同时记录最高概率情景是否命中。"
        "若实际走向不在列出的情景里，单独记为「情景覆盖失效」——漏掉一种可能比押错概率更严重。"
        "猜对猜错都留在预测战绩页上。</p>"

        "<h2>5. 触发器怎么监控</h2>"
        "<p>两类触发器：count 型靠关键词命中条数判定，关键词必须拆成「主体 × 动作 × 对象」词组"
        "（组内任一、组间全部），并设排除词；value 型靠硬数据数值判定，绑定市场序列与比较符。"
        "关键词粗筛之后可经 LLM 逐条语义复核；复核不可用时降级回规则口径并标注「未复核」，"
        "不会静默吞掉告警。这条规则只对当前在役的问题生效，退役题目的旧告警不再上页面。</p>"

        "<h2>6. 10+3 宏观监测</h2>"
        "<p>板块覆盖 10+3 的 13 个成员：东盟十国、中国、日本、韩国；中国香港作为单列经济体一并研究，不占成员名额，数据不与内地合并。监测设计借鉴 "
        '<a href="https://www.amro-asia.org/about-us/surveillance/">AMRO 公开的监测框架</a>：'
        "国别脆弱性、区域溢出、金融与财政风险，以及专题研究；这是独立的自动化研究辅助工具，"
        "不代表 AMRO，也不声称覆盖其完整职能。机构材料收 AMRO 与东盟秘书处研究产出；区域信号需同时命中成员/机制词和宏观变量词。</p>"

        "<p>年度比较表使用 World Bank Indicators API，指标名称链接至对应序列：实际 GDP 增速、CPI 通胀、"
        "经常账户余额占 GDP、外储覆盖进口月数、ILO 模型失业率、中央政府债务占 GDP。"
        "数据是年度频率而非实时值，各国最新观测年可能不同；政府债务序列覆盖有限，缺失值不补零、也不推断为低风险。"
        '接口说明见 <a href="https://datahelpdesk.worldbank.org/knowledgebase/articles/889392-about-the-indicators-api-documentation">World Bank API 文档</a>。</p>'

        "<p>周报从过去 7 日公开情报与结构化数据构建带编号的证据包，使用开放经济宏观、外部脆弱性、"
        "财政空间、货币政策权衡与区域溢出框架解释传导；引用编号校验失败或正文段落缺少引用时拒绝发布。"
        "年度数据不能用于推断周内变化，情报覆盖受公开源与关键词筛选约束。"
        "区域汇率（印尼盾、泰铢、林吉特、比索、新加坡元、韩元对美元，含 1 周/1 月/3 月变动）"
        "在每日简报的「10+3 区域汇率」面板呈现。</p>"

        "<h2>7. 知识库</h2>"
        "<p>术语与主题框架来自外部参考，自动维护的机构/指标词条只收能用原文逐字核验的事实："
        "引用必须存在，事实里的数字与日期必须在被引材料原文里出现；涉及数值的修改标记「待复核」。"
        "正确优先于全面。</p>"

        "<h2>8. 局限</h2>"
        "<p>这套系统 2026 年 11 月上线，首批备忘录的复核日在 2026 年 12 月中旬起陆续到期；"
        "在攒够已复盘样本之前，校准结论只能看结构分与过程指标，不能下「准不准」的结论。"
        "材料来自公开 RSS 与官方发布，覆盖面受各信源可得性限制；触发器的关键词口径会漏检同义表述，"
        "LLM 复核能减少误报但不能消除。本页规则如有变更，以代码与测试为准。</p>"

        '<p class="note">英文简介见 <a href="/geointel/en/">/en/</a>。</p>'
    )


def build_methodology_page():
    """写 methodology.html（静态正文，每次建站重写）。"""
    write("methodology.html",
          page("方法论", "判断留痕 · 到期对账 · 可核查", build_methodology(), "methodology", big=False,
               urlpath="/methodology.html"))
