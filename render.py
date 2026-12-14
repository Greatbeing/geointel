#!/usr/bin/env python3
"""render.py -- 把 digest / decisions / alerts 渲染成静态站点。

设计取向：一份给人读的报告。单栏居中、衬线标题、发丝线分节、
正文首行缩进；只保留读者需要的信息，运维数字（库存条数、生成耗时、
触发 ID、命中计数）一律不上页面。

零外部依赖、零外链资源（CSS 内联）；支持 prefers-color-scheme 与打印。
"""
import html
import json
import math
import os
import re
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
SITE = os.path.join(HERE, "docs")
# GitHub Pages 项目页根在 /geointel/，链接必须以它开头，否则会串到个人主页根目录。
BASE = os.environ.get("GEOINTEL_BASE", "/geointel")

CONFIDENCE_CN = {"low": "低", "medium": "中", "high": "高"}

# 标记 + wordmark：圆=世界，横线=地平线，砖红方块=写下的概率；字母部分（几何单线条骨架，小写、正圆、直竖），由 geointel-brand/gen.py 生成：
# 统一线宽 16/100 x-height + geo/intel 之间留一格呼吸 + i 的点改成小方块（数据点）。
# currentColor 继承页面文字色，深色模式自动跟随。
WORDMARK = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="-250.00 -162.00 998.00 236.00" '
    'role="img" aria-label="geointel">'
    '<g fill="none" stroke="currentColor" stroke-width="12" stroke-linecap="round"><circle cx="-150" cy="-50" r="70"/><path d="M -220 -50 H -80"/></g><rect x="-112" y="-122" width="26" height="26" style="fill:var(--accent,#9b2c1f)"/>'
    '<g fill="none" stroke="currentColor" stroke-width="16.0" stroke-linecap="round" '
    'stroke-linejoin="round">'
    '<path d="M 100.00 -50.00 A 50.00 50.00 0 0 1 0.00 -50.00 A 50.00 50.00 0 0 1 100.00 -50.00 M 100.00 -50.00 V 30 A 32.00 32.00 0 0 1 68.00 62.00"/>'
    '<path d="M 126.00 -50.00 H 226.00 A 50.00 50.00 0 1 0 211.36 -14.64"/>'
    '<path d="M 352.00 -50.00 A 50.00 50.00 0 0 1 252.00 -50.00 A 50.00 50.00 0 0 1 352.00 -50.00"/>'
    '<path d="M 388.00 0.00 V -100"/>'
    '<path d="M 418.00 0.00 V -50.00 A 50.00 50.00 0 0 1 518.00 -50.00 V 0"/>'
    '<path d="M 556.00 0.00 V -145 M 542.00 -100.00 H 574.00"/>'
    '<path d="M 614.00 -50.00 H 714.00 A 50.00 50.00 0 1 0 699.36 -14.64"/>'
    '<path d="M 740.00 0.00 V -152.00"/></g>'
    '<g fill="currentColor" stroke="none">'
    '<rect x="379.00" y="-142.00" width="18.0" height="18.0"/></g></svg>'
)

SLOGAN = "判断留痕，到期对账。"
SLOGAN_SUB = "先读世界，再下判断。"

# 对外评分规则（docs/scoring-rubric.md）。此前只存在于 artifacts/云机本地，
# 换机后发布即 404；现在由 render.build 每次重建，口径与 score.py 保持一致。
SCORING_RUBRIC = """# geointel 评分规则

本文件由 `render.py` 生成，与 `score.py` 的实现保持一致。

## 一、结构分（生成备忘录当天评，满分 100）

结构分只检查「这份判断是否可被检验」，不评价观点对错：

| 项目 | 分值 | 检查内容 |
|---|---|---|
| 情景与概率完整性 | 20 | 至少 2 个情景；每个情景有名字和概率；概率合计为 100（±1） |
| 触发条件可证伪 | 40 | 每条触发器须有 ≥10 字描述、数值阈值、对应动作；count 型有关键词/词组，value 型描述含数字；少于 4 条时按条数降低上限 |
| 置信度 | 10 | `confidence` 必须是 low / medium / high |
| 复核日期 | 15 | 有合法复核日期；晚于生成日期；与 `horizon_days` 相差不超过 3 天 |
| 最晚决策点 | 10 | 正文写明「最晚决策点/日/期限/时点」并给出日期 |
| 证据基础 | 5 | 记录 `items_used`；≥10 条得满分，1–9 条得 2 分 |

结构分记入 `scores.jsonl`，重复评分按备忘录去重更新，并保留已有的结果分。

## 二、结果分（复核日到期后评）

复核日由人登记实际走向，系统只做确定性计算：

- **Brier 分**：`Brier = (1/N) × Σ(pᵢ − oᵢ)²`，其中 `pᵢ` 是第 i 个情景的概率（0–1），
  `oᵢ` 是实际是否发生（发生为 1，否则为 0）。越低越准，0 为完美，2 为最差。
- **校准分**：`calibration = 100 × (1 − Brier / 2)`，越高越好。
- **覆盖失效**：实际走向不在列出的情景里时，单独记为「情景覆盖失效」——
  漏掉一种可能比押错概率更严重，不按普通 Brier 美化。

## 三、审计口径

- 每份备忘录的事实与情景观察点必须带材料编号 `[n]`，编号对应末尾来源与原文链接。
- 硬数据表是唯一可用的市场数值来源；正文数字必须能与材料、触发阈值或硬数据表对上。
- 接地校验只标记 §2 已知事实与 §9 历史对照里的无出处数字，不改结构分，但保留记录供审计。
- 预测战绩页只展示可核对的记录；未到期的不猜「准不准」。
"""


CSS = """
:root{
  --paper:#f6f3ec; --paper-2:#efebe1; --ink:#1d1d1b; --ink-2:#4f4b44;
  --ink-3:#86806f; --rule:#e2dccf; --rule-2:#c9c2b4; --accent:#9b2c1f;
  --serif:"Source Han Serif SC","Noto Serif SC","Songti SC",STSong,SimSun,Georgia,serif;
  --sans:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans CJK SC",sans-serif;
  --mono:ui-monospace,"SF Mono",SFMono-Regular,Menlo,Consolas,monospace;
}
@media (prefers-color-scheme: dark){
  :root{
    --paper:#151513; --paper-2:#1d1d1a; --ink:#e8e4dc; --ink-2:#b3ada2;
    --ink-3:#7e786e; --rule:#2e2b26; --rule-2:#433f38; --accent:#d0705a;
  }
}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%; scroll-behavior:smooth}
body{
  margin:0; background:var(--paper); color:var(--ink);
  font:400 17px/1.9 var(--sans); letter-spacing:.012em;
  -webkit-font-smoothing:antialiased; text-rendering:optimizeLegibility;
}
::selection{background:var(--accent); color:var(--paper)}

.top{
  position:sticky; top:0; z-index:5;
  max-width:1120px; margin:0 auto; padding:20px 24px 14px;
  display:flex; align-items:center; justify-content:space-between; gap:18px;
  background:var(--paper); border-bottom:1px solid var(--rule);
}
.top .brand{
  display:flex; line-height:0; color:var(--ink); text-decoration:none;
}
.top .brand svg{display:block; height:30px; width:auto}
.top nav{display:flex; gap:13px; flex-wrap:wrap}
.top nav a{
  font-size:13.5px; color:var(--ink-3); text-decoration:none;
  transition:color .16s ease;
}
.top nav a:hover{color:var(--ink)}
.top nav a[aria-current]{color:var(--ink)}

.wrap{max-width:1120px; margin:0 auto; padding:0 24px 100px}

.kicker{font-size:12.5px; color:var(--ink-3); letter-spacing:.1em; margin:46px 0 12px}
h1.dateline{
  font-family:var(--serif); font-weight:400; font-feature-settings:"palt" 1;
  font-size:clamp(27px,4.4vw,36px); line-height:1.34; letter-spacing:.02em;
  margin:0 0 10px; color:var(--ink);
}
h1.dateline.q{font-size:clamp(24px,3.6vw,31px); line-height:1.5}
.under{font-size:13px; color:var(--ink-3); margin:0 0 8px}
.under span+span::before{content:" · "; color:var(--rule-2)}
.tagline{
  font-family:var(--serif); font-size:14.5px; letter-spacing:.22em;
  color:var(--ink-2); margin:16px 0 0; text-indent:0;
}.tagline-sub{font-size:.86em;letter-spacing:.16em;opacity:.72;margin-top:.35em}
.masthead{border-bottom:1.5px solid var(--ink); padding-bottom:26px; margin-bottom:4px}

.body{padding-top:30px}
.body h2{
  font-size:18.5px; line-height:1.55; font-weight:600; letter-spacing:.02em;
  margin:46px 0 12px; padding-top:20px; color:var(--ink);
  border-top:1px solid var(--rule);
}
.body h2:first-child{margin-top:0; padding-top:0; border-top:0}
.body h3{
  font-size:15.5px; font-weight:600; letter-spacing:.03em; color:var(--ink-2);
  margin:26px 0 6px;
}
.body p{margin:0 0 .6em; text-indent:2em; text-align:justify; text-justify:inter-ideograph}
.body p.lede{text-indent:0; font-size:16.5px; color:var(--ink-2); margin-bottom:1.1em}
.body ul,.body ol{margin:0 0 1.1em; padding-left:1.5em}
.body li{margin:0 0 .4em; text-align:left}
.body .src{font-size:.84em; color:var(--ink-3); letter-spacing:0}
.body li::marker{color:var(--ink-3); font-family:var(--mono); font-size:12.5px}
.body ul li::marker{content:"— "}
.body strong{font-weight:600; color:var(--ink)}
.body em{font-style:normal; border-bottom:1px dashed var(--rule-2)}
.body hr{border:0; height:1px; background:var(--rule); margin:40px 0}
.body a{
  color:inherit; text-decoration:none; border-bottom:1px solid var(--rule-2);
  transition:color .16s ease,border-color .16s ease; word-break:break-word;
}
.body a:hover{color:var(--accent); border-color:var(--accent)}
.body blockquote{
  margin:24px 0; padding:2px 0 2px 18px; border-left:2px solid var(--accent);
  color:var(--ink-2);
}
.body blockquote p{text-indent:0}
.body blockquote p:last-child{margin-bottom:0}
.body pre{
  margin:22px 0; padding:16px 18px; overflow:auto;
  background:var(--paper-2); border:1px solid var(--rule);
  font-family:var(--mono); font-size:13px; line-height:1.7;
}
.body code{font-family:var(--mono); font-size:.88em; background:var(--paper-2); padding:1px 4px}
.body pre code{background:none; padding:0}

/* 表格 */
.body table{
  width:100%; border-collapse:collapse; margin:24px 0;
  font-size:14px; line-height:1.72; font-variant-numeric:tabular-nums;
}
.body th{
  text-align:left; font-weight:600; font-size:12px; color:var(--ink-3);
  padding:0 14px 8px 0; border-bottom:1px solid var(--ink); white-space:nowrap;
}
.body td{padding:11px 14px 11px 0; border-bottom:1px solid var(--rule); vertical-align:top}
.body td:last-child,.body th:last-child{padding-right:0}

/* 概率列：数字 + 一条发丝量度线 */
.body td.pct-cell{font-family:var(--mono); font-size:14.5px; white-space:nowrap; min-width:66px}
.body td.pct-cell .pct-bar{display:block; height:2px; margin-top:8px; background:var(--rule); position:relative}
.body td.pct-cell .pct-bar::after{
  content:""; position:absolute; left:0; top:0; bottom:0;
  width:calc(var(--p) * 1%); background:var(--accent); opacity:.65;
}

/* 首段当导语：不缩进、略大、颜色更实 */
.body h2:first-child + p{
  text-indent:0; font-size:18px; line-height:1.85; color:var(--ink);
  margin-bottom:1.15em;
}

/* 索引列表 */
.index-list{list-style:none; margin:0; padding:0}
.index-list li{
  display:grid; grid-template-columns:96px minmax(0,1fr); gap:0 22px;
  padding:16px 0; border-bottom:1px solid var(--rule); margin:0;
}
.index-list .when{
  font-family:var(--mono); font-size:11.5px; color:var(--ink-3);
  padding-top:5px; font-variant-numeric:tabular-nums; letter-spacing:.04em;
}
.index-list .what{font-size:16.5px; line-height:1.6; margin:0; text-indent:0}
.index-list .what a{border-bottom-color:transparent}
.index-list .what a:hover{border-bottom-color:var(--accent)}
.index-list .note{
  margin:5px 0 0; font-size:13px; line-height:1.6; color:var(--ink-3); text-indent:0;
}
.index-list .note b{font-weight:400; color:var(--ink-2)}

.plain-list{list-style:none; margin:0; padding:0}
.plain-list li{padding:13px 0; border-bottom:1px solid var(--rule); margin:0; font-size:16px}
.plain-list a{color:var(--ink-2)}
.plain-list a:hover{color:var(--accent); border-color:var(--accent)}

.section-head{
  font-size:13px; color:var(--ink-3); letter-spacing:.08em;
  margin:56px 0 4px; padding-bottom:10px; border-bottom:1px solid var(--rule-2);
}

/* 告警 */
.alert-item{font-size:13px; color:var(--ink-3); margin:0 0 6px; text-indent:0}
.alert-item a{color:var(--ink-2)}

/* 首页战绩卡：显著但不喧宾夺主——边框 + 底色 + 可点整块 */
.track-card{
  margin:26px 0 34px; border:1px solid var(--rule-2); background:var(--paper-2);
}
.track-card a{
  display:block; padding:20px 22px; text-decoration:none; color:var(--ink);
}
.track-card a p{margin:0; text-indent:0; font-variant-numeric:tabular-nums}
.track-card:hover{border-color:var(--accent)}
.track-card:hover a p.kicker{color:var(--accent)}

/* 备忘录材料出处清单：比索引更紧凑，编号用等宽小字 */
.mat-list li{display:block; padding:7px 0; border-bottom:1px solid var(--rule);
 margin:0; font-size:13.5px; line-height:1.6; text-indent:0}
.mat-list .mat-n{font-family:var(--mono); font-size:12px; color:var(--ink-3);
 margin-right:6px; font-variant-numeric:tabular-nums}
.mat-list a{color:var(--ink-2); border-bottom-color:transparent}
.mat-list a:hover{color:var(--accent); border-bottom-color:var(--accent)}
/* 材料出处默认折叠：正文读完再展开查出处，不把材料清单顶到第 9 节前面截断正文 */
details.mat-details{margin:56px 0 0; border-top:1px solid var(--rule-2)}
details.mat-details>summary{font-family:var(--mono); font-size:11.5px; letter-spacing:.24em;
 color:var(--ink-3); text-transform:uppercase; padding:14px 0; cursor:pointer}
details.mat-details[open]>summary{border-bottom:1px solid var(--ink)}
.memo-nav{display:grid; grid-template-columns:1fr 1fr; gap:24px; margin:56px 0 0;
 padding-top:18px; border-top:1px solid var(--rule-2); font-size:13.5px; line-height:1.6}
.memo-nav a{display:block; color:var(--ink-2)}
.memo-nav .prev{text-align:left}.memo-nav .next{text-align:right}
.memo-nav .label{display:block; font-size:11.5px; letter-spacing:.18em; color:var(--ink-3); margin-bottom:4px}
@media (max-width:600px){.memo-nav{grid-template-columns:1fr}.memo-nav .next{text-align:left}}

.colophon{
  margin-top:80px; padding-top:18px; border-top:1px solid var(--rule);
  font-size:12.5px; color:var(--ink-3); display:flex; flex-wrap:wrap; gap:4px 16px;
}
.colophon span+span::before{content:"· "; color:var(--rule-2)}
.colophon .slogan{
  font-family:var(--serif); font-size:13.5px; letter-spacing:.16em; color:var(--ink-2);
}

@media (max-width:600px){
  body{font-size:16.5px; line-height:1.88}
  .top{padding:20px 20px 14px; flex-direction:column; align-items:flex-start; gap:10px}
  .top nav{gap:18px}
  .wrap{padding:0 20px 72px}
  .kicker{margin-top:34px}
  .body p{text-align:left}
  .body table{font-size:13px}
  .body th{white-space:normal}
  .body td,.body th{padding-right:10px}
  .index-list li{grid-template-columns:minmax(0,1fr); gap:3px}
  .index-list .when{padding-top:0}
}

@media (max-width:420px){
  .body table{font-size:12.5px}
  .body td,.body th{padding-right:8px}
  .body td.pct-cell{min-width:52px; font-size:13px}
}

@media print{
  :root{--paper:#fff; --ink:#000; --ink-2:#333; --ink-3:#666; --rule:#ccc; --rule-2:#999; --accent:#000}
  .top nav{display:none}
  .top{border-bottom:none; padding:0}
  .wrap{max-width:none; padding:0}
  .body h2{break-after:avoid}
  .body li,.body p{orphans:2; widows:2}
  a{text-decoration:none}
}
/* ---- 编辑式打磨 ---- */
.top{max-width:1120px; padding:22px 24px 16px; border-bottom:0;
  border-bottom:1px solid var(--rule); background:var(--paper);
  backdrop-filter:saturate(1.2) blur(8px)}
.top nav a{font-size:13px; letter-spacing:.06em; position:relative; padding:2px 0}
.top nav a[aria-current]::after{content:""; position:absolute; left:0; right:0; bottom:-17px;
  height:2px; background:var(--accent)}
.wrap{max-width:1120px}
.kicker{font-family:var(--mono); font-size:11.5px; letter-spacing:.24em; text-transform:uppercase; margin-top:56px}
h1.dateline{font-size:clamp(32px,5.4vw,48px); font-weight:600; letter-spacing:.01em; margin-bottom:14px}
.masthead{border-bottom:0; padding-bottom:30px; position:relative}
.masthead::after{content:""; position:absolute; left:0; right:0; bottom:0; height:5px;
  border-top:1.5px solid var(--ink); border-bottom:.5px solid var(--ink)}
.tagline{color:var(--ink-2); letter-spacing:.06em; font-weight:400; font-size:17px}
.body h2{font-family:var(--serif); font-size:23px; font-weight:600; letter-spacing:.04em;
  margin:64px 0 18px; padding-top:0; border-top:0; display:flex; align-items:center; gap:14px}
.body h2::after{content:""; flex:1; height:1px; background:var(--rule-2)}
.body h3{font-family:var(--mono); font-size:11.5px; font-weight:400; letter-spacing:.24em;
  text-transform:uppercase; color:var(--accent); margin:30px 0 8px}
.body ol{counter-reset:item; list-style:none; padding-left:0}
.body ol>li{counter-increment:item; position:relative; padding:12px 0 12px 44px;
  margin:0; border-bottom:1px solid var(--rule); line-height:1.8}
.body ol>li:last-child{border-bottom:0}
.body ol>li::before{content:counter(item,decimal-leading-zero); position:absolute; left:0; top:15px;
  font-family:var(--mono); font-size:12px; color:var(--accent); letter-spacing:.05em}
.body .src{font-size:12px; color:var(--ink-3); margin-left:4px}
.track-card{border:0; background:transparent;
  border-bottom:1px solid var(--rule-2); margin:8px 0 10px}
.track-card a{padding:22px 0}
.track-card a p:not(.kicker){font-family:var(--serif); font-size:20px}
.track-card a p.kicker{margin:0 0 8px}
.track-card a p:last-child{font-size:14px; color:var(--ink-3); font-family:var(--sans); margin-top:6px}
.section-head{font-family:var(--mono); text-transform:uppercase; font-size:11.5px;
  letter-spacing:.24em; color:var(--ink-3); margin-top:80px; border-bottom:1.5px solid var(--ink)}
.plain-list{display:grid; grid-template-columns:repeat(auto-fill,minmax(170px,1fr)); gap:0 24px}
.plain-list li{font-size:14.5px; padding:11px 0; font-variant-numeric:tabular-nums}
.index-list .what{font-family:var(--serif); font-size:18px; line-height:1.55}
/* 英文标题走拉丁衬线：CJK 衬线字体（Source Han/Noto Serif SC）会把撇号 ’ 和词间
   空格渲染成全角，英文标题看上去字距被拉散。 */
.index-list .what[lang="en"]{font-family:Georgia,"Times New Roman","Songti SC",serif; letter-spacing:.005em; text-align:left}
.index-list .note[lang="en"]{font-family:var(--sans); letter-spacing:0}
.index-list li{padding:20px 0}
.colophon{border-top:1.5px solid var(--ink); margin-top:96px}
@media (max-width:600px){
  .top nav a[aria-current]::after{bottom:-4px}
  .body ol>li{padding-left:34px}
  .body h2{font-size:20px; margin-top:48px}
}
.top nav a,.top nav a:visited{color:var(--ink-3)}
.top nav a[aria-current],.top nav a:hover{color:var(--ink)}
.tagline{font-family:var(--sans)!important; font-weight:400!important}
.body ol.index-list>li{padding:20px 0; counter-increment:none}
.body ol.index-list>li::before{content:none}
@media (max-width:600px){.top nav{flex-wrap:nowrap; overflow-x:auto; gap:16px; width:100%; scrollbar-width:none}.top nav a{white-space:nowrap}}.body .index-list{padding-left:0!important; margin-left:0!important}
.body .index-list>li{padding-left:0!important}
/* 顶栏 9 项（含 EN）在 760px 容器里单行放不下会折成两行：桌面收紧间距，
   中等窗口（≤768px）改为不换行、横向滚动，与移动端同一兜底。 */
@media (max-width:768px){
  .top nav{flex-wrap:nowrap; overflow-x:auto; gap:12px; scrollbar-width:none}
  .top nav a{white-space:nowrap}
  .top .brand svg{height:26px}
}
@media print{.masthead::after,.body h2::after{display:none}}

/* 宏观研究台：判断卡 + 概率条，纯 CSS，不依赖 JS */
.judge-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:18px;margin:18px 0 8px}
.judge-card{border:1px solid var(--rule-2);padding:16px 18px;margin:0}
.judge-card h3{font-family:var(--serif);font-size:16px;line-height:1.5;margin:0 0 6px}
.judge-card h3 a{color:var(--ink);text-decoration:none;border-bottom:1px solid transparent}
.judge-card h3 a:hover{border-bottom-color:var(--accent)}
.judge-card .when{font-size:12px;color:var(--ink-3);margin:0 0 10px}
.judge-card .card-lead{font-size:13px;color:var(--ink-2);margin:8px 0 0;line-height:1.5}
.sc-row{display:grid;grid-template-columns:minmax(0,1fr) 90px 44px;gap:8px;align-items:center;
 margin:5px 0;font-size:12px;color:var(--ink-2)}
.sc-bar{display:block;height:5px;background:var(--paper-2);border-radius:3px;overflow:hidden}
.sc-bar i{display:block;height:100%;background:var(--accent);opacity:.8}
.sc-p{text-align:right;font-variant-numeric:tabular-nums;color:var(--ink-3)}
.ev-sum{font-size:13px;color:var(--ink-3);line-height:1.55;margin:4px 0 0;text-indent:0}
/* 口径：三条并排读，不再是挤在一起的一整段 */
ul.caliber{list-style:none;margin:6px 0 0;padding:0}
ul.caliber li{position:relative;padding:9px 0 9px 0;border-bottom:1px solid var(--rule);
 margin:0;font-size:13.5px;line-height:1.75;text-indent:0}
ul.caliber li:last-child{border-bottom:0}
ul.caliber b{display:inline-block;min-width:3.2em;margin-right:.6em;color:var(--ink);
 font-family:var(--mono);font-size:12px;letter-spacing:.06em}
/* 报告正文条目行距放宽，避免密集段落糊成一片 */
.body ul li{margin:0 0 .55em; line-height:1.75}
.macro-table-wrap{max-width:100%;overflow-x:auto;-webkit-overflow-scrolling:touch;margin:16px 0}
.macro-table-wrap table{width:100%;min-width:900px;margin:0;font-size:13px;border-collapse:collapse}
.macro-table-wrap th{white-space:normal;min-width:90px;text-align:left;padding:10px 12px;
 border-bottom:2px solid var(--rule-2);font-weight:600;vertical-align:bottom}
.macro-table-wrap th small{display:block;margin-top:3px;color:var(--ink-3);font-weight:400;font-size:11px}
.macro-table-wrap td{font-variant-numeric:tabular-nums;padding:9px 12px;border-bottom:1px solid var(--rule)}
.macro-table-wrap td small{display:block;color:var(--ink-3);font-size:10.5px}
.macro-table-wrap tbody tr:hover{background:rgba(29,29,27,.04)}
.macro-num td{white-space:nowrap;text-align:right}
.macro-num td:last-child{text-align:center}
.macro-num tbody tr:nth-child(odd){background:rgba(29,29,27,.02)}
/* 表头对齐方式与数据一致，避免表头与列内容错位 */
.macro-num th{text-align:right}
.macro-num th:first-child{text-align:left}
.macro-num th:last-child{text-align:center}
.macro-coverage{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:0 18px;list-style:none;padding:0;margin:12px 0}
.macro-coverage li{padding:10px 0;border-bottom:1px solid var(--rule);font-size:14px}
.macro-coverage small{display:block;color:var(--ink-3);font-size:12px}
.macro-report-brief{border-left:2px solid var(--accent);padding:2px 0 2px 16px;margin:14px 0}
.macro-report-brief h2{margin:0 0 8px!important;font-size:17px!important}
.macro-report-links{display:flex;gap:14px;flex-wrap:wrap;font-size:13px;color:var(--ink-3)}
.macro-table-wrap tr.risk-high th,.macro-table-wrap tr.risk-high td{color:var(--accent)}
.macro-table-wrap tr.risk-high td:first-child{font-weight:600}
.macro-source-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:12px;margin:14px 0 18px}
.macro-source-card{min-width:0;border:1px solid var(--rule);border-radius:10px;padding:14px;background:var(--paper)}
.macro-source-card h3{font-family:var(--serif);font-size:15px;line-height:1.45;margin:0 0 7px}
.macro-source-card h3 a{color:var(--ink);text-decoration:none;border-bottom:1px solid var(--rule)}
.macro-source-card h3 small{font-family:var(--mono);font-size:10px;color:var(--ink-3);font-weight:400;overflow-wrap:anywhere}
.macro-source-def{font-size:12.5px;line-height:1.6;color:var(--ink-2);margin:0 0 11px}
.macro-source-meta{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px 12px;margin:0}
.macro-source-meta>div{min-width:0}
.macro-source-meta .wide{grid-column:1/-1}
.macro-source-meta dt{font-size:10.5px;color:var(--ink-3);margin:0 0 2px}
.macro-source-meta dd{font-size:12px;color:var(--ink);margin:0;overflow-wrap:anywhere}
.macro-source-badge{display:inline-block;border:1px solid var(--rule);border-radius:20px;padding:2px 7px;font-size:10.5px;color:var(--ink-2)}
.macro-source-badge.warn{border-color:var(--accent);color:var(--accent)}
.macro-source-status{font-size:11.5px;line-height:1.5;color:var(--ink-2);margin:10px 0 0}
.macro-source-status strong{color:var(--accent)}
.macro-source-links{display:flex;gap:12px;flex-wrap:wrap;font-size:11.5px;margin:10px 0 0}
.macro-source-links a{color:var(--ink-2)}
.macro-source-missing{font-size:11px;color:var(--ink-3);margin:6px 0 0}
.macro-refresh-note{border-left:2px solid var(--accent);padding:2px 0 2px 12px;margin:12px 0;color:var(--ink-2);font-size:12px;line-height:1.6}
"""
try:  # 判断账本层样式；模块缺失不影响旧页面
    import ledger_view as _lv
    CSS += _lv.CSS
except Exception:  # noqa: BLE001
    _lv = None


def inline(s):
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<a href="\2" rel="nofollow">\1</a>', s)
    s = re.sub(r"(?<![\"=>])(https?://[^\s<）)]+)", r'<a href="\1" rel="nofollow">\1</a>', s)
    # 句末出处（来源、日期）压小压淡，让正文先被读到
    s = SRC_RE.sub(lambda m: '<span class="src">（%s）</span>' % m.group(1), s)
    return s


def md2html(text, demote=False, preserve_alert_links=False):
    """极简 markdown -> html。demote=True 时 h2 降为 h3（告警页用）。"""
    saved_links = []
    if preserve_alert_links:
        # 只保留 clean_alert 自己生成的白名单 <a href title> 译文链接；
        # 其他原始 HTML 仍全部转义，避免把告警原文当标记执行。
        def _save_link(m):
            saved_links.append(m.group(0))
            return "\nALERTLINKTOKEN%d\n" % (len(saved_links) - 1)
        text = re.sub(r'<a href="https?://[^"\s]+" title="[^"]*">[^<]*</a>',
                      _save_link, text)
    text = html.escape(text)
    lines, pre, in_code, code = [], [], False, []
    for line in text.split("\n"):
        if line.strip().startswith("```"):
            if in_code:
                pre.append("<pre><code>" + "\n".join(code) + "</code></pre>")
                code, in_code = [], False
            else:
                in_code = True
            continue
        if in_code:
            code.append(line)
            continue
        lines.append(line)
    if in_code:
        pre.append("<pre><code>" + "\n".join(code) + "</code></pre>")

    body, buf, list_mode = [], [], None

    def flush():
        nonlocal buf
        if buf:
            if len(buf) > 1:
                body.append('<ul class="items">' + "".join("<li>%s</li>" % inline(b) for b in buf) + "</ul>")
            else:
                body.append("<p>" + inline(buf[0]) + "</p>")
            buf = []

    def close_list():
        nonlocal list_mode
        if list_mode:
            body.append("</%s>" % list_mode)
            list_mode = None

    i = 0
    while i < len(lines):
        s = lines[i].strip()

        if s.startswith("|") and i + 1 < len(lines) and \
                re.match(r"^\|[\s:|-]+\|$", lines[i + 1].strip()):
            flush()
            close_list()
            cells = [c.strip() for c in s.strip("|").split("|")]
            rows, j = [], i + 2
            while j < len(lines) and lines[j].strip().startswith("|"):
                rows.append([c.strip() for c in lines[j].strip().strip("|").split("|")])
                j += 1
            pct_col = next((k for k, c in enumerate(cells) if "概率" in c), None)
            tbl = ["<table><thead><tr>"]
            tbl += ["<th>%s</th>" % inline(c) for c in cells]
            tbl.append("</tr></thead><tbody>")
            for r in rows:
                tds = []
                for k, c in enumerate(r):
                    num = re.search(r"(\d{1,3})", c) if k == pct_col else None
                    if num:
                        tds.append('<td class="pct-cell">%s<span class="pct-bar" '
                                   'style="--p:%s"></span></td>' % (inline(c), num.group(1)))
                    else:
                        tds.append("<td>%s</td>" % inline(c))
                tbl.append("<tr>" + "".join(tds) + "</tr>")
            tbl.append("</tbody></table>")
            body.append("".join(tbl))
            i = j
            continue

        _sig = re.match(r"^(现象|为什么值得跟踪|下一步看什么可观测指标|下一步看什么)[：:]\s*(.*)$", s)
        if _sig:
            flush()
            close_list()
            rows = []
            while i < len(lines):
                mm = re.match(r"^(现象|为什么值得跟踪|下一步看什么可观测指标|下一步看什么)[：:]\s*(.*)$", lines[i].strip())
                if not mm:
                    break
                lab, val = mm.group(1), mm.group(2).strip()
                if lab.startswith("下一步"):
                    parts = [x.strip() for x in re.split(r"[；;]", val) if x.strip()]
                    if len(parts) > 1:
                        val_html = "<ul>" + "".join("<li>%s</li>" % inline(x) for x in parts) + "</ul>"
                    else:
                        val_html = "<p>%s</p>" % inline(val)
                    lab = "下一步看什么"
                else:
                    val_html = "<p>%s</p>" % inline(val)
                rows.append('<div class="sig-row"><div class="sig-label">%s</div><div class="sig-val">%s</div></div>' % (lab, val_html))
                i += 1
            body.append('<div class="signal">' + "".join(rows) + "</div>")
            continue

        if not s:
            flush()
            close_list()
            i += 1
            continue

        m = re.match(r"^(#{1,4})\s+(.*)$", s)
        if m:
            flush()
            close_list()
            level = len(m.group(1))
            if level == 1:
                i += 1
                continue
            if level == 2 and not demote:
                body.append("<h2>%s</h2>" % inline(m.group(2)))
            else:
                body.append("<h3>%s</h3>" % inline(m.group(2)))
            i += 1
            continue

        m = re.match(r"^[-*]\s+(.*)$", s)
        if m:
            flush()
            if list_mode != "ul":
                close_list()
                body.append("<ul>")
                list_mode = "ul"
            body.append("<li>%s</li>" % inline(m.group(1).strip()))
            i += 1
            continue

        m = re.match(r"^\d+[.)]\s+(.*)$", s)
        if m:
            flush()
            if list_mode != "ol":
                close_list()
                body.append("<ol>")
                list_mode = "ol"
            body.append("<li>%s</li>" % inline(m.group(1)))
            i += 1
            continue

        if s in ("---", "***", "___"):
            flush()
            close_list()
            body.append("<hr>")
            i += 1
            continue

        if s.startswith("&gt;"):
            flush()
            close_list()
            quote = [s[4:].strip()]
            j = i + 1
            while j < len(lines) and lines[j].strip().startswith("&gt;"):
                quote.append(lines[j].strip()[4:].strip())
                j += 1
            body.append("<blockquote><p>%s</p></blockquote>" % inline(" ".join(quote)))
            i = j
            continue

        buf.append(s)
        i += 1

    flush()
    close_list()
    rendered = "".join(pre + body)
    if preserve_alert_links:
        for i, link in enumerate(saved_links):
            rendered = rendered.replace("ALERTLINKTOKEN%d" % i, link)
    return rendered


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


def strip_lede(body):
    """去掉正文开头的 h1、紧随的加粗日期行和分隔线——刊头已经承担了这些信息。"""
    lines = body.split("\n")
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines) and lines[i].startswith("# "):
        i += 1
        while i < len(lines) and not lines[i].strip():
            i += 1
        if i < len(lines) and re.match(r"^\*\*.+\*\*$", lines[i].strip()):
            i += 1
            while i < len(lines) and not lines[i].strip():
                i += 1
        if i < len(lines) and lines[i].strip() in ("---", "***", "___"):
            i += 1
    return "\n".join(lines[i:])


OPS_LINE = re.compile(r"^(源状态|抓取状态|统计窗口|覆盖率)\s*[:：]")
FENCE_RE = re.compile(r"```[a-zA-Z]*\s*\n(.*?)```", re.S)
SRC_RE = re.compile(r"（([^（）]*(?:\d{4}-\d{2}-\d{2}|[A-Za-z]{2,})[^（）]*)）\s*$")


def strip_ops(text):
    """删掉生成流程留在正文里的运维行（源状态、抓取条数等），读者不需要。"""
    return "\n".join(l for l in text.split("\n") if not OPS_LINE.match(l.strip()))


def strip_data_blocks(text):
    """备忘录末尾常带一段 JSON（情景/触发条件的机读版），页面上已有正文化表达，不再重复展示。"""
    def drop(m):
        body = m.group(1).strip()
        return "\n" if body.startswith("{") or body.startswith("[") else m.group(0)
    return FENCE_RE.sub(drop, text)


def cn_date(day):
    try:
        d = datetime.strptime(day, "%Y-%m-%d")
        return "%d 年 %d 月 %d 日" % (d.year, d.month, d.day)
    except ValueError:
        return day


# canonical 用的站点源：只写域名；路径前缀 BASE 统一由 href() 拼，这里别再带 /geointel
SITE_ORIGIN = "https://greatbeing.github.io"


def href(path):
    return BASE + path


def _meta_text(s, limit=160):
    """meta 用纯文本：去 HTML 标签、反转义实体、压空白；超长截断到 limit 字（含末尾省略号）。"""
    s = html.unescape(re.sub(r"<[^>]*>", " ", str(s or "")))
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


def page(title, kicker, body, current="", under=None, big=True, tagline=False,
         description=None, urlpath=None, lang="zh-CN"):
    # SEO 基本面（评审 P1-5）：description / urlpath 都可选，老调用点不传照常出页。
    # <title> 加站名后缀（已含 geointel 不重复，大小写不敏感）；description 优先用参数，
    # 缺省时由 title 与 kicker 拼一句纯文本，保证不为空；canonical 只在给了 urlpath
    # （站内路径，同 href() 入参）时输出：宁缺毋滥，不猜页面路径。
    doc_title = title if "geointel" in title.lower() else "%s · geointel" % title
    auto_desc = "——".join(t for t in (_meta_text(title), _meta_text(kicker)) if t)
    desc = html.escape(_meta_text(description) or _meta_text(auto_desc) or "geointel")
    seo = ('<meta name="description" content="%s">'
           '<meta property="og:title" content="%s">'
           '<meta property="og:description" content="%s">'
           '<meta property="og:type" content="website">') % (desc, html.escape(doc_title), desc)
    if urlpath:
        # href() 已拼好 BASE，这里只补站点源，避免双前缀
        seo += '<link rel="canonical" href="%s">' % html.escape(SITE_ORIGIN + href(urlpath))
    now = datetime.now(timezone.utc)
    # 导航收为 6 项：简报仍是首页主体；告警、校准、知识库、方法论移到页脚，原地址照常生成
    nav_links = [("简报", "/index.html", "digest"),
                 ("区域宏观研究", "/macro.html", "macro"),
                 ("主线", "/pillars.html", "pillars"),
                 ("决策备忘录", "/decisions.html", "decisions"),
                 ("战绩", "/track-record.html", "track-record"),
                 ("检索", "/search.html", "search")]
    if current in ("alerts", "calibration"):
        current = "track-record"
    navs = []
    for label, path, key in nav_links:
        cur = ' aria-current="page"' if key == current else ""
        navs.append('<a href="%s"%s>%s</a>' % (href(path), cur, label))
    en_label = "EN" if lang != "en" else "中文"
    en_href = href("/en/") if lang != "en" else href("/index.html")
    navs.append('<a class="lang-switch" href="%s">%s</a>' % (en_href, en_label))
    under_html = ""
    if under:
        under_html = '<p class="under">%s</p>' % "".join(
            "<span>%s</span>" % html.escape(str(u)) for u in under)
    tagline_html = ""
    if tagline:
        tagline_html = '<p class="tagline">%s</p>' % html.escape(SLOGAN)
        if SLOGAN_SUB:
            tagline_html += '<p class="tagline tagline-sub">%s</p>' % html.escape(SLOGAN_SUB)

    return (
        '<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns=%27http://www.w3.org/2000/svg%27 viewBox=%270 0 64 64%27%3E%3Ccircle cx=%2730%27 cy=%2734%27 r=%2722%27 fill=%27none%27 stroke=%27%231d1d1b%27 stroke-width=%275%27/%3E%3Cpath d=%27M8 34H52%27 stroke=%27%231d1d1b%27 stroke-width=%275%27/%3E%3Crect x=%2740%27 y=%276%27 width=%2714%27 height=%2714%27 fill=%27%239b2c1f%27/%3E%3C/svg%3E">'
        "<title>{doc_title}</title>{seo}<style>main h2{{margin:1.6em 0 .55em;padding-bottom:.35em;border-bottom:1px solid var(--line,#e5e5e5)}}main h3{{margin:1.1em 0 .35em}}main p{{line-height:1.55;margin:.4em 0}}main li{{line-height:1.5;margin:.2em 0}}ul.items{{list-style:none;padding:0;margin:.4em 0}}ul.items>li{{padding:.15em .75em;border-left:2px solid var(--line,#e2e2e2);margin:.3em 0}}.src{{display:inline-block;font-size:.85em;opacity:.65;margin-left:.2em}}.signal{{border:1px solid var(--line,#ddd);border-left:3px solid var(--accent,#b5651d);border-radius:6px;padding:.5em .9em;margin:.7em 0}}.sig-row{{margin:.3em 0}}.sig-label{{font-size:.82em;font-weight:600;opacity:.7;margin-bottom:.05em}}.sig-val p{{margin:0}}.sig-val ul{{margin:.2em 0 0 1.2em;padding:0}}.sig-val li{{margin:.15em 0}}{css}</style></head><body>"
        '<div class="top"><a class="brand" href="{home}">{mark}</a>'
        "<nav>{nav}</nav></div>"
        '<div class="wrap"><header class="masthead">'
        '<p class="kicker">{kicker}</p>'
        '<h1 class="dateline{q}">{title}</h1>{under}{tagline}</header>'
        '<div class="body">{body}</div>'
        '<footer class="colophon"><span class="slogan">{slogan}</span>'
        "<span>只基于抓取材料</span>"
        '<span class="foot-links"><a href="{method}">方法论</a> · <a href="{alerts}">触发告警</a> · '
        '<a href="{calib}">概率校准</a> · <a href="{kbh}">知识库</a></span>'
        "<span>{updated} 更新</span></footer></div></body></html>"
    ).format(
        lang=html.escape(lang), title=html.escape(title), css=CSS, home=href("/index.html"), mark=WORDMARK,
        doc_title=html.escape(doc_title), seo=seo,
        method=href("/methodology.html"), alerts=href("/alerts.html"),
        calib=href("/calibration.html"), kbh=href("/kb.html"),
        nav="".join(navs), kicker=html.escape(kicker),
        q="" if big else " q", under=under_html, tagline=tagline_html, body=body,
        slogan=html.escape(SLOGAN),
        updated="%d 月 %d 日 %02d:%02d UTC" % (now.month, now.day, now.hour, now.minute),
    )


def read_dir(sub):
    d = os.path.join(OUT, sub)
    if not os.path.isdir(d):
        return []
    return sorted((os.path.join(d, f) for f in os.listdir(d) if f.endswith(".md")), reverse=True)


def write(rel, content):
    path = os.path.join(SITE, rel)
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
    path = path or os.path.join(HERE, "scores.jsonl")
    out = {}
    try:
        f = open(path, encoding="utf-8")
    except OSError:
        return {}
    with f:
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
    return out


def load_score_rows(path=None):
    """读 scores.jsonl 的整行（战绩页用：需要 outcome 与日期，不只结构分）。

    返回按 (memo_date, memo) 排序的行列表；坏行跳过。"""
    path = path or os.path.join(HERE, "scores.jsonl")
    rows = []
    try:
        f = open(path, encoding="utf-8")
    except OSError:
        return rows
    with f:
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
    rows.sort(key=lambda r: (r.get("memo_date") or "", r.get("memo") or ""), reverse=True)
    return rows


def _fmt_brier(v):
    return "%.3f" % v if isinstance(v, (int, float)) else "—"


def build_track_record(rows, question_map, unscored=0):
    """生成战绩页正文（render.build 调用；导航 key 为 track-record）。

    rows: load_score_rows 的结果；question_map: {memo stem: 首页问题文本}（无则用行里的 question）。
    unscored: 有页面但尚未进台账的备忘录份数。台账只收已评分的，
    这里必须把缺口说清，否则读者会以为 39 份文件凭空少了两份。
    累计 Brier 只对已复盘（outcome 非 None）的 memo 计算；预测 vs 结果
    逐条列出：主情景（最高概率）→ 实际走向 → 命中与否。
    """
    reviewed = [r for r in rows if r.get("outcome")]
    pending = [r for r in rows if not r.get("outcome")]
    briers = [r["outcome"]["brier"] for r in reviewed
              if isinstance(r["outcome"].get("brier"), (int, float))]
    n_hit = sum(1 for r in reviewed if r["outcome"].get("top_hit"))
    n_cover_fail = sum(1 for r in reviewed if r["outcome"].get("coverage_failure"))

    stats = []
    stats.append("已复盘 <strong>%d</strong> 份" % len(reviewed))
    stats.append("待复盘 <strong>%d</strong> 份" % len(pending))
    if briers:
        stats.append("累计 Brier <strong>%s</strong>（越低越好）" % _fmt_brier(sum(briers) / len(briers)))
    else:
        stats.append("累计 Brier <strong>—</strong>")
    if reviewed:
        stats.append("最高概率情景命中 <strong>%d/%d</strong>" % (n_hit, len(reviewed)))
        stats.append("覆盖失败 <strong>%d</strong> 次" % n_cover_fail)
    if unscored:
        stats.append("<strong>%d</strong> 份尚未入账（无结构分，不计入上数）" % unscored)
    parts = [
        '<p class="lede">每一条决策备忘录都要在复核日对答案：当时给的概率分布，'
        '和实际发生了什么。Brier 分累计越低，预测越准；没到期的先欠着，不猜。</p>',
        "<p>" + " · ".join(stats) + "</p>",
    ]
    if unscored:
        parts.append(
            '<p class="note" style="text-indent:0;color:var(--ink-3);font-size:13px">'
            "本页只列已入台账的备忘录；另有 %d 份已有页面但尚未入账，"
            "补评后会自动进入本表，计数以台账为准。</p>" % unscored)

    # 每条备忘录：预测 vs 结果
    parts.append("<h2>预测 vs 结果</h2>")
    if not rows:
        parts.append("<p>还没有备忘录进入战绩表。</p>")
    else:
        items = []
        for r in rows:
            o = r.get("outcome")
            name = r.get("memo") or ""
            q = question_map.get(name) or r.get("question") or name
            day = r.get("memo_date") or (name[:10] if re.match(r"^\d{4}-\d\d-\d\d", name) else "")
            scen = r.get("scenarios") or []
            if not scen:
                # 旧战绩行/部分数据库没有 scenarios：退回备忘录自己的 json 取情景，
                # 否则备注里只剩一个悬空的「· 」。
                memo_extra = load_json(os.path.join(OUT, "decisions", name + ".json"))
                scen = memo_extra.get("scenarios") or []
                if not isinstance(scen, list):
                    scen = []
            top = max(scen, key=lambda s: s.get("prob") or 0) if scen else None
            link = href("/decisions/" + name + ".html")
            if o is None:
                state = "待复盘（%s）" % (r.get("review_date") or "复核日待定")
                detail = top and ("预测主情景：%s %s%%" % (top.get("name"), top.get("prob"))) or ""
            else:
                state = "已复盘"
                hit = "命中" if o.get("top_hit") else "未命中"
                lines = ["预测主情景：%s" % (top.get("name") if top else "—")]
                lines.append("实际走向：%s" % (o.get("occurred") or "—"))
                lines.append("Brier %s" % _fmt_brier(o.get("brier")))
                detail = " · ".join(lines) + " · %s" % hit
            note = state if not detail else "%s · %s" % (state, detail)
            note = note.rstrip(" ·")  # 兜底：绝不以「· 」或「·」结尾
            items.append(
                '<li><div class="when">%s</div><div><p class="what"><a href="%s">%s</a></p>'
                '<p class="note">%s</p></div></li>'
                % (html.escape(day or "—"), link, html.escape(str(q)),
                   html.escape(note)))
        parts.append('<ul class="index-list">' + "".join(items) + "</ul>")

    parts.append(
        '<p class="note" style="text-indent:0;color:var(--ink-3);font-size:13px">'
        "Brier 分对多情景概率分布打分（0 完美，2 最差）；只在复核日登记了实际走向后计入。"
        "登记由人完成——系统不猜「发生了什么」。</p>")
    return "".join(parts)


LINK_LINE = re.compile(
    r"^-\s*(\d{4}-\d{2}-\d{2})\s+(.+?)\s*（([^）]*)）\s*(https?://\S+)\s*$")


def _display_title(title):
    """页面标题显示缓存中文译文；原文留在悬停属性，模型输入不受影响。"""
    try:
        import translate
        return translate.load_cache().get(title) or title
    except Exception:
        return title


def clean_alert(text, seen):
    """告警去噪：去掉统计窗口、触发 ID、命中计数；标题与来源展示中文。"""
    # 告警真值门：历史上 value 型触发因阈值字段被数量窗口误用（如 thr=3）
    # 生成过「观测值未达标却挂突破标题」的区块。渲染时按观测值 vs 标题数值复核：
    # 不满足比较关系（含年份误读为阈值）时整块下线，不让错误标题上页面。
    text = _drop_false_value_chunks(text)
    out, skip = [], False
    for line in text.split("\n"):
        s = line.strip()

        if s.startswith("## "):
            head = re.sub(r"^##\s*\[[^\]]+\]\s*", "", s).strip()
            skip = head in seen
            seen.add(head)
            if not skip:
                out.append("## " + head)
            continue
        if skip:
            continue

        if s.startswith("统计窗口"):
            continue
        if re.match(r"^-\s*命中\s*\d+\s*条", s):
            continue
        m = re.match(r"^-\s*关联决策：.*?（(\d{4}-\d\d-\d\d-[a-z0-9-]+)）", s)
        if m:
            out.append("- 相关备忘录：{{LINK:%s}}" % m.group(1))
            continue
        if re.match(r"^-\s*关联决策：", s):
            continue
        m = LINK_LINE.match(s)
        if m:
            # 来源列展示名而非内部 id（gn-fx-rates、nikkei-asia 这类不该上页面）
            original = m.group(2)
            try:
                import translate as _tr
                shown = _tr.load_cache().get(original) or original
            except Exception:
                shown = original
            # 统一走 markdown 链接：原始 <a> 会被告警链接保护逻辑拆成三个空列表项（R4）
            link_html = "[%s](%s)" % (shown.replace("[", "（").replace("]", "）"), m.group(4))
            out.append("- %s（%s，%s）" % (link_html, _source_name(m.group(3)), m.group(1)))
            continue
        m = re.match(r"^-\s*阈值：([^；\n]+)", s)
        if m:
            out.append("- 阈值：%s" % m.group(1).strip())
            continue
        out.append(line)

    text = "\n".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return _dedupe_alert_links(text)


# 告警真值门用：解析「观测值：<日期> <值>（<SERIES> >= <n>」这类老区块
_OBS_LINE_RE = re.compile(
    r"观测值[：:]\s*(\d{4}-\d\d-\d\d)\s+([0-9]+(?:\.[0-9]+)?)")
_OBS_CMP_RE = re.compile(r"（([A-Z0-9]+)\s*(>=|<=|>|<|==)\s*([0-9]+(?:\.[0-9]+)?)")
_VALUE_OPS = {">=": lambda v, t: v >= t, "<=": lambda v, t: v <= t,
              ">": lambda v, t: v > t, "<": lambda v, t: v < t,
              "==": lambda v, t: v == t}


def _drop_false_value_chunks(text):
    """下线「标题阈值与观测值不符」的 value 型告警块。

    判据：块内含「观测值：」且标题里能抽到声称阈值时，取首个观测值与块内
    比较符阈值比较；标题阈值与比较阈值不一致、或观测值未达标，任一成立整块丢弃。
    标题里没有可识别阈值（多为人工读数块）的块不在此列，原样保留。
    """
    if not text or "观测值" not in text:
        return text
    head, *chunks = re.split(r"(?m)^## ", text)
    kept = []
    for ch in chunks:
        body = "## " + ch
        if "观测值" not in body:
            kept.append(body)
            continue
        title = ch.splitlines()[0] if ch.splitlines() else ""
        # 去掉块首 [t1] 这类编号，避免把触发器编号当成阈值
        title = re.sub(r"^\s*\[[^\]]+\]\s*", "", title)
        claimed = set()
        for m in re.finditer(r"\d+(?:\.\d+)?", title):
            v = float(m.group(0))
            if 1900 <= v <= 2099 and float(v).is_integer():
                continue  # 年份不是阈值
            tail = title[m.end():m.end() + 4]
            if re.match(r"\s*(个|条|次|日|天|月|年|家|份)", tail):
                continue  # 计数类数字（连续 3 日、3 条）不是比较阈值
            claimed.add(v)
        obs_m = _OBS_LINE_RE.search(body)
        cmp_m = _OBS_CMP_RE.search(body)
        if claimed and obs_m and cmp_m:
            try:
                obs_v = float(obs_m.group(2))
                op, thr = cmp_m.group(2), float(cmp_m.group(3))
            except ValueError:
                kept.append(body)
                continue
            fn = _VALUE_OPS.get(op)
            if fn is None or thr not in claimed or not fn(obs_v, thr):
                continue  # 标题阈值与比较阈值不符，或观测值根本未达标：整块下线
        kept.append(body)
    return head + "".join(kept)


def _dedupe_alert_links(text):
    """同一告警块内的重复条目只留一条。

    历史告警里同题转载被记了多次（如同一条 PBoC 中间价新闻出现两遍），
    页面上看着像独立证据。判重用归一化后的标题（小写、去空白、去尾部
    「 - 出版方」）：同一标题即使 Google News 跳转链接不同，也只留第一条，
    免得读者把转载当成多份独立证据。
    """
    if not text:
        return text
    head, *chunks = re.split(r"(?m)^## ", text)
    out_chunks = []

    def _norm_title(t):
        t = _strip_publisher(t or "")
        return re.sub(r"\s+", " ", t).strip().lower().rstrip(" .-")

    # 清洗之后是 markdown 链接行：- [标题](链接)（来源，日期）
    md_link_re = re.compile(r"\[\s*(.+?)\s*\]\((https?://[^)\s]+)\)")
    for ch in chunks:
        seen_local, lines = set(), []
        for ln in ch.splitlines():
            s = ln.strip()
            key = None
            m = LINK_LINE.match(s)
            if m:
                key = _norm_title(m.group(2))
            else:
                m2 = md_link_re.search(s)
                if m2:
                    key = _norm_title(m2.group(1))
            if key:
                if key in seen_local:
                    continue
                seen_local.add(key)
            lines.append(ln)
        out_chunks.append("## " + "\n".join(lines))
    return head + "".join(out_chunks)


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


# ---- 10+3 宏观研究板块 ----
# 10+3 = 东盟十国 + 中国、日本、韩国（13 个成员）；中国香港作为单列经济体一并研究。
# 口径说明：AMRO 与东盟秘书处的会议文件、报告、讲话，是 10+3 宏观叙事的一手材料；
# 区域内的增长、物价、利率、外部账户变化是另一端。板块把两端放在一页上，再接上
# 自己已经写下的判断——读机构材料的人容易脱离当地事实，读新闻的人容易脱离框架。
INSTITUTION_CATEGORIES = ("amro", "asean3")
# 东盟秘书处一天十几条礼节性新闻（会见、访问、视频大赛），不是宏观研究材料。
# 只收命中研究/数据词的条目；AMRO 的产出本身是研究品，不过滤。
INSTITUTION_TERMS = (
    "report", "outlook", "survey", "assessment", "bulletin", "review",
    "study", "paper", "analysis", "statistics", "index", "data",
    "inflation", "growth", "gdp", "fiscal", "monetary", "budget", "debt",
    "economy", "economic", "financial", "trade", "investment", "forecast",
    "projection", "annual", "quarterly", "consultation", "connectivity",
)
# Google News 会返回空标题或页面标题（"Reserves Template - data.bnm.gov.my"）。
JUNK_TERMS = ("template", " - data.", "cookie", "subscribe", "newsletter",
              "privacy policy", "terms of use", "home -", "- data", "data - ",
              "index of", "site map", "404",
              # 网站栏目/索引页被 Google News 当成文章抓回：标题是页面名，不是新闻。
              # 每条都带固定短语或分隔符，尽量不误伤正常标题里的单词。
              "property details",   # 房产站栏目页，无新闻内容
              "annual report - ",   # 年报下载/索引页（"Annual Report - <机构>"）
              "quarterly - ",       # 季报索引页
              " - department of",   # 政府部门站内页（"... - Department of Statistics"）
              # 注意：monetary policy committee 的利率决定是正当政策新闻，不能当垃圾词。
              # 礼节性外事报道：命中宏观词纯属巧合（如代表团里有 Growth Lab）
              "received a delegation", "welcomed a delegation", "courtesy call",
              "courtesy visit", "paid a visit", "meets with", "meeting with",
              "award ceremony", "opening ceremony", "annual dinner")
# 国别官方源（央行 / 统计局 / 财政部）用 region 存国家代码，分组不靠标题里的国名，
# 否则「Bank of Thailand」这类标题会把条目落到 other。
COUNTRY_CODES = {
    "id": "Indonesia", "th": "Thailand", "my": "Malaysia", "sg": "Singapore",
    "ph": "Philippines", "vn": "Vietnam", "bn": "Brunei", "kh": "Cambodia",
    "la": "Laos", "mm": "Myanmar", "cn": "China", "hk": "Hong Kong",
    "jp": "Japan", "kr": "Korea",
}
COUNTRY_NAMES_ZH = {
    "bn": "文莱", "kh": "柬埔寨", "id": "印度尼西亚", "la": "老挝",
    "my": "马来西亚", "mm": "缅甸", "ph": "菲律宾", "sg": "新加坡",
    "th": "泰国", "vn": "越南", "cn": "中国内地", "hk": "中国香港",
    "jp": "日本", "kr": "韩国",
}
REGION_GROUP_TO_CODE = {
    "indonesia": "id", "thailand": "th", "malaysia": "my", "singapore": "sg",
    "philippines": "ph", "vietnam": "vn", "viet nam": "vn", "brunei": "bn",
    "cambodia": "kh", "laos": "la", "lao pdr": "la", "myanmar": "mm",
    "china": "cn", "mainland china": "cn", "china mainland": "cn",
    "hong kong": "hk", "hong kong sar": "hk", "hong kong, china": "hk",
    "hong kong sar, china": "hk", "japan": "jp", "korea": "kr",
}
# 区域信号只从财政/宏观/国际金融类信源里取，聚合类世界新闻不进板块。
AMRO_REGIONAL_CATEGORIES = ("official", "finance", "ifi", "macro_policy",
                             "policy", "trade")

# 区域侧：10+3（东盟十国 + 中国、日本、韩国）成员与区域机制，另含中国香港单列经济体。
REGION_TERMS = (
    "asean", "asean+3", "asean3", "cmim", "chiang mai", "aftn",
    "indonesia", "vietnam", "viet nam", "thailand", "philippines",
    "malaysia", "singapore", "cambodia", "laos", "lao pdr",
    "myanmar", "brunei", "hong kong sar, china", "hong kong, china",
    "hong kong", "hong kong sar", "japan", "korea", "mainland china", "china",
)
# 宏观侧：成员国名单独出现不足以说明是宏观新闻（体育、社会新闻也会出现），
# 必须再命中一个宏观变量词才进板块。变量覆盖增长、物价、货币、外部账户、劳动力。
# 宏观变量词分两档：核心词单独成立；弱词只对官方源（央行/统计局/财政部）成立。
# 不分档的话，「税收养了煤老板的私人飞机」这种报道靠一个 tax 就进板块了。
CORE_MACRO_TERMS = (
    "fiscal", "budget", "debt", "deficit", "spending", "subsidy",
    "growth", "gdp", "output", "recession", "stimulus", "productivity",
    "inflation", "cpi", "ppi", "deflation", "prices",
    "monetary", "interest rate", "policy rate", "central bank", "rate cut",
    "rate hike", "liquidity", "credit", "loan", "lending", "financing",
    "bond", "yield", "rating", "spread",
    "currency", "exchange rate", "capital flow", "reserves", "current account",
    "export", "import", "unemployment", "labour", "wage", "consumption",
    "retail sales", "industrial production", "manufacturing", "pmi",
)
WEAK_MACRO_TERMS = (
    "tax", "trade", "tariff", "surplus", "investment", "infrastructure",
    "housing", "property", "index", "indicator", "statistics", "outlook",
    "forecast", "estimates", "survey", "quarterly", "annual report",
    "fiscal year", "data",
)
# 判断侧：问题用中文写，所以匹配中文主题词，而不是成员国名。
DECISION_TERMS = (
    "东盟", "asean", "amro", "cmim", "财政", "主权", "债务", "外债",
    "汇率", "利率", "世界银行", "亚行", "亚投行", "国际金融组织", "多边开发银行",
)


# ---- G3：区域透镜配置驱动 ----
# 10+3 板块口径以 lenses/asean3.json 为准；文件缺失或损坏时退回上面的内置值，不让页面挂掉。
LENS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lenses")


def load_lens(lens_id):
    path = os.path.join(LENS_DIR, f"{lens_id}.json")
    try:
        with open(path, encoding="utf-8") as f:
            consts = json.load(f).get("constants") or {}
    except (OSError, ValueError):
        return {}
    return {k: (tuple(v) if isinstance(v, list) else v) for k, v in consts.items()}


ASEAN3_LENS = load_lens("asean3")
for _k, _v in ASEAN3_LENS.items():
    if _k in globals():
        globals()[_k] = _v


def _hit(text, terms):
    """词项命中：ASCII 词要求词边界（同 watch.hit），CJK 词仍用子串。

    裸子串会把 "BIS" 命中到 "Guinea-Bissau"、"data" 命中到 "database"；
    英文词尾允许可选复数 s（export control → export controls）。
    """
    t = (text or "").lower()
    for w in terms:
        wl = w.lower()
        if not wl:
            continue
        if all(ord(c) < 128 for c in wl):
            tail = r"s?" if not wl.endswith("s") else ""
            if re.search(r"(?<![a-z0-9])" + re.escape(wl) + tail + r"(?![a-z0-9])", t):
                return True
        elif wl in t:
            return True
    return False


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


def _region_group(it):
    """条目归属哪个经济体。国别官方源直接读 region 代码，其余按标题文本匹配。"""
    code = it.get("region") if isinstance(it, dict) else None
    if code in COUNTRY_CODES:
        return code
    blob = (it.get("title") or "") + " " + (it.get("summary") or "")
    t = blob.lower()
    for w in REGION_TERMS:
        if w in t:
            return w
    return "other"


def _country_code_for_item(it):
    """Map a selected signal to the 10+3 members plus separately listed Hong Kong economy."""
    group = _region_group(it)
    return group if group in COUNTRY_NAMES_ZH else REGION_GROUP_TO_CODE.get(group, "")


def _diversify(rows, per_group=2):
    """按成员轮转取数：单一经济体的新闻再多也只占 per_group 条。

    不这么做，中国/日本的宏观新闻会把区域一节刷满，板块标题里的
    「10+3」就名不副实了。
    """
    buckets, order = {}, []
    for it in rows:
        g = _region_group(it)
        if g not in buckets:
            buckets[g], _ = [], order.append(g)
        if len(buckets[g]) < per_group:
            buckets[g].append(it)
    out = []
    while any(buckets[g] for g in order):
        for g in order:
            if buckets[g]:
                out.append(buckets[g].pop(0))
    return out


def _acceptable(it):
    """标题质量门槛：空标题、纯机构名、模板页、订阅页不进板块。"""
    title = (it.get("title") or "").strip()
    if len(title) < 15 or title[0] in "-–—":
        return False
    low = title.lower()
    return not any(w in low for w in JUNK_TERMS)


try:
    from taxonomy import GLOBAL_ONLY_SOURCES as _GLOBAL_ONLY
except Exception:  # noqa: BLE001
    _GLOBAL_ONLY = frozenset()


def amro_material(items, decisions, published_limit=12, regional_limit=26,
                  decision_limit=8):
    """从条目与决策里挑出板块的三组材料。纯函数，便于单测。"""
    amro_items, asean_items, regional = [], [], []
    country_coverage = {code: {"count": 0, "latest": ""} for code in COUNTRY_NAMES_ZH}
    for it in items:
        if not _acceptable(it):
            continue
        if it.get("source") in _GLOBAL_ONLY:
            continue  # 全球主干信源不进 10+3 板块
        # 匹配用去掉出版方的标题：Google News 标题尾部的社名常含宏观词
        # （"Monetary Authority of Singapore"），会制造假命中；展示仍用原标题。
        blob = _strip_publisher(it.get("title") or "") + " " + (it.get("summary") or "")
        cat = it.get("category")
        if cat == "amro":
            amro_items.append(it)
        elif cat == "asean3":
            if _hit(blob, INSTITUTION_TERMS):
                asean_items.append(it)
        else:
            official = it.get("region") in COUNTRY_CODES
            in_region = official or _hit(blob, REGION_TERMS)
            # 官方源的摘要常是机构模板话术（含 monetary/statistics 等词），
            # 只看去掉出版方后缀的标题；非官方新闻仍用标题+摘要，保住召回率。
            macro_blob = _strip_publisher(it.get("title") or "") if official else blob
            macro = _hit(macro_blob, CORE_MACRO_TERMS) or (
                official and _hit(macro_blob, WEAK_MACRO_TERMS))
            if in_region and macro:
                regional.append(it)
                code = _country_code_for_item(it)
                if code:
                    country_coverage[code]["count"] += 1
                    published = it.get("published") or ""
                    if published > country_coverage[code]["latest"]:
                        country_coverage[code]["latest"] = published
    key = lambda i: i.get("published") or ""
    amro_items.sort(key=key, reverse=True)
    asean_items.sort(key=key, reverse=True)
    # AMRO 是研究机构，排前面；秘书处研究类条目补位，不让礼节新闻占满一屏。
    published = amro_items + asean_items
    # 先按日期排，保证轮转时每个经济体拿到的是最新两条。
    regional.sort(key=key, reverse=True)
    related = [d for d in decisions if _hit(d.get("question") or "", DECISION_TERMS)]
    regional = _diversify(regional, per_group=2)
    # 轮转决定「收哪些」（覆盖各经济体），日期决定「怎么读」：
    # 最终列表再按日期倒序，避免渲染后日期在 10-28 与 12-09 之间来回跳。
    regional.sort(key=key, reverse=True)
    shown = {
        "published": published[:published_limit],
        "regional": regional[:regional_limit],
        "decisions": related[:decision_limit],
    }
    # 计数用「本节实际列出多少条」，与括号里的数字对得上；材料池大小不上面。
    shown["counts"] = (len(shown["published"]), len(shown["regional"]),
                       len(shown["decisions"]))
    # 口径句里的上限直接用参数，不再手写第二份数字（手写数曾和实物对不上）。
    shown["published_limit"] = published_limit
    shown["regional_limit"] = regional_limit
    shown["decision_limit"] = decision_limit
    shown["country_coverage"] = country_coverage
    return shown


def _load_items(days=45, limit=1500):
    """读板块材料：机构分类直查 + 财政/宏观类信源的时间窗。

    不能只取全站最近 N 条：聚合源一天几百条，会把窗口挤满，AMRO 这类
    低频但重要的源就被截断在外（实测 38 条里只剩 6 条）。
    """
    try:
        import store
        if not os.path.exists(store.DB):
            return []
        inst = []
        for cat in INSTITUTION_CATEGORIES:
            inst.extend(store.by_category(cat, limit=120, days=120))
        return inst + store.window(days=days, limit=limit,
                                   categories=AMRO_REGIONAL_CATEGORIES)
    except Exception:
        return []


_SOURCE_ALIASES = None


def _source_aliases():
    """英文展示名 -> 中文展示名（含去掉尾部机构后缀的宽松匹配）。

    简报正文里的来源是生成时写下的英文名（Financial Times、Nikkei Asia），
    页面上要统一为中文名；映射只做等值匹配，绝不猜测。
    """
    global _SOURCE_ALIASES
    if _SOURCE_ALIASES is None:
        try:
            with open(os.path.join(HERE, "sources.json"), encoding="utf-8") as _f:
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
            with open(os.path.join(HERE, "sources.json"), encoding="utf-8") as _f:
                _SOURCE_NAMES = {s["id"]: s.get("name_zh") or s.get("name") or s["id"]
                                 for s in json.load(_f)["sources"]}
        except Exception:
            _SOURCE_NAMES = {}
    return _SOURCE_NAMES.get(sid or "", sid or "")


def _is_english(text):
    letters = [c for c in (text or "") if c.isalpha()]
    if not letters:
        return False
    return sum(1 for c in letters if c.isascii()) / len(letters) > 0.9


def _item_rows(rows, tr=None):
    """板块条目行。tr: {原题: 中文译文}（translate.py 的缓存映射）。

    有译文时显示中文、原题放进链接 title 属性（悬停可核对，翻译不吞原文）；
    没有译文（LLM 不可用或新标题未翻）保持英文原题，绝不断站。
    """
    tr = tr or {}
    out = []
    for it in rows:
        day = (it.get("published") or "")[:10]
        title = it.get("title") or ""
        zh = tr.get(title) or ""
        show = zh or title
        lang = ' lang="en"' if (_is_english(title) and not zh) else ""
        hover = (' title="%s"' % html.escape(title)) if zh else ""
        out.append(
            '<li><div class="when">%s</div><div><p class="what"%s>'
            '<a href="%s"%s>%s</a></p><p class="note"%s>%s</p></div></li>'
            % (html.escape(day or "—"), lang, html.escape(it.get("link") or "#"),
               hover, html.escape(show), lang,
               html.escape(_source_name(it.get("source")))))
    return "".join(out) or "<li>暂无</li>"


def _decision_rows(entries):
    out = []
    for e in entries:
        bits = []
        if e.get("conf"):
            bits.append("置信度 %s" % html.escape(e["conf"]))
        if e.get("score") is not None:
            bits.append("结构分 %s/100" % e["score"])
        if (e.get("extra") or {}).get("review_date"):
            bits.append("复盘 %s" % e["extra"]["review_date"])
        out.append(
            '<li><div class="when">%s</div><div><p class="what">'
            '<a href="%s">%s</a></p><p class="note">%s</p></div></li>'
            % (html.escape(e.get("day") or "—"), e["url"],
               html.escape(e.get("question") or ""), " · ".join(bits) or "—"))
    return "".join(out) or "<li>暂无</li>"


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


def _only_active_chunks(text, active):
    """按「## 标题」切块，只保留关联到在役问题的块。

    active 为 None 时原样返回（没有 questions.json 就不做过滤）。
    一个告警块若没有任何可识别的备忘录引用，视为无法归属，保留（宁可多留，
    不静默丢告警）。同时认得两种写法：clean_alert 生成的 {{LINK:...}}，
    以及原始 markdown 的「（YYYY-MM-DD-slug）」。
    """
    if active is None:
        return text
    link_re = re.compile(r"\{\{LINK:([a-z0-9-]+)\}\}|（(\d{4}-\d\d-\d\d-[a-z0-9-]+)）")
    head, *chunks = re.split(r"(?m)^## ", text)
    kept = []
    for ch in chunks:
        names = [a or b for a, b in link_re.findall(ch)]
        slugs = {re.sub(r"^\d{4}-\d\d-\d\d-", "", n) for n in names}
        if not slugs or (slugs & active):
            kept.append("## " + ch)
    return head + "".join(kept)


def _active_question_slugs():
    """questions.json 里的在役 slug 集合；读不到返回 None（表示不做过滤）。

    告警页用：退役演示题的旧告警文件仍留在 out/alerts 里当历史，
    但页面上只展示当前在役问题的告警，避免旧规则噪音占满版面。
    """
    try:
        with open(os.path.join(HERE, "questions.json"), encoding="utf-8") as _f:
            qs = json.load(_f)
    except Exception:
        return None
    if isinstance(qs, dict):
        qs = qs.get("questions") or []
    slugs = {str(q.get("slug") or "").strip() for q in qs if isinstance(q, dict)}
    slugs.discard("")
    return slugs or None


def _unscored_memos(out_dir, score_rows):
    """有备忘录页面但还没入 scores.jsonl 台账的份数（战绩页计数要对得上文件数）。"""
    try:
        names = {os.path.splitext(n)[0] for n in os.listdir(out_dir) if n.endswith(".md")}
    except OSError:
        return 0
    scored = {r.get("memo") for r in score_rows or []}
    return len(names - scored)


def _source_count():
    """信源数从 sources.json 现算，避免文案里的数字和配置脱节。"""
    try:
        with open(os.path.join(HERE, "sources.json"), encoding="utf-8") as _f:
            return len(json.load(_f)["sources"])
    except Exception:
        return 0


def _prob_bars(scenarios, tr=None):
    """情景概率分布条：纯 HTML/CSS，不引入 JS。"""
    out = []
    for sc in scenarios or []:
        name = str(sc.get("name") or "—")
        name = (tr or {}).get(name) or name
        prob = sc.get("prob")
        try:
            w = max(0, min(100, int(round(float(prob)))))
            shown = "%g" % float(prob)
        except (TypeError, ValueError):
            w, shown = 0, "—"
        out.append(
            '<div class="sc-row"><span class="sc-n">%s</span>'
            '<span class="sc-bar"><i style="width:%d%%"></i></span>'
            '<span class="sc-p">%s%%</span></div>'
            % (html.escape(name), w, html.escape(shown)))
    return "".join(out) or '<p class="note">未记录情景。</p>'


def _macro_judgement_cards(entries, active, tr=None):
    """在役宏观判断：每题一张卡，主情景 + 概率分布 + 复盘日。"""
    cards = []
    for e in entries:
        name = (e.get("name") or "").strip()
        slug = name.split("-", 3)[-1] if name else ""
        if active is not None and slug not in active:
            continue
        extra = e.get("extra") or {}
        scen = extra.get("scenarios") or []
        top = max(scen, key=lambda s: s.get("prob") or 0) if scen else None
        bits = []
        if e.get("day"):
            bits.append(html.escape(e["day"]))
        if e.get("conf"):
            bits.append("置信度 %s" % html.escape(e["conf"]))
        if extra.get("review_date"):
            bits.append("复盘 %s" % html.escape(str(extra["review_date"])))
        lead_name = (tr or {}).get(top.get("name")) or top.get("name") if top else None
        lead = ("主情景：%s %s%%" % (lead_name, top.get("prob"))) if top else "主情景：待记录"
        cards.append(
            '<article class="judge-card"><h3><a href="%s">%s</a></h3>'
            '<p class="when">%s</p>%s'
            '<p class="card-lead">%s</p></article>'
            % (e.get("url") or "#", html.escape(e.get("question") or name),
               " · ".join(bits), _prob_bars(scen, tr), html.escape(lead)))
    if not cards:
        return '<p class="note">当前没有在役的宏观判断。</p>'
    return '<div class="judge-grid">%s</div>' % "".join(cards)


def _macro_settlement(score_rows, question_map, tr=None, active=None):
    """决策结局：只统计在役题的最新版本，与「当前判断」口径一致。

    每道在役题可能有若干历史版本；结局只认最新版（若最新版已复盘），
    否则显示待对账。退役题的旧结局留在台账页，不混进研究台。
    """
    latest = {}
    for r in score_rows:
        q = r.get("question") or ""
        if not _hit(q, DECISION_TERMS):
            continue
        slug = r.get("slug") or re.sub(r"^\d{4}-\d\d-\d\d-", "", str(r.get("memo") or ""))
        if active is not None and slug not in active:
            continue
        # memo 名含日期，字典序大的就是最新版
        if slug not in latest or (r.get("memo") or "") > (latest[slug].get("memo") or ""):
            latest[slug] = r
    reviewed, pending = [], []
    for r in latest.values():
        if r.get("outcome"):
            reviewed.append(r)
        else:
            pending.append(r)
    briers = [r["outcome"]["brier"] for r in reviewed
              if isinstance(r["outcome"].get("brier"), (int, float))]
    stats = ["已对账 <strong>%d</strong> 份" % len(reviewed),
             "待对账 <strong>%d</strong> 份" % len(pending)]
    stats.append("累计 Brier <strong>%s</strong>" % (
        _fmt_brier(sum(briers) / len(briers)) if briers else "—"))
    parts = ['<p class="note">%s。结局由人在复核日登记，系统不猜「发生了什么」；'
             '未到期的先欠着。</p>' % " · ".join(stats)]
    if reviewed:
        items = []
        for r in reviewed:
            o = r["outcome"]
            scen = r.get("scenarios") or []
            top = max(scen, key=lambda s: s.get("prob") or 0) if scen else None
            items.append(
                '<li><div class="when">%s</div><div><p class="what">'
                '<a href="%s">%s</a></p><p class="note">预测 %s · 实际 %s · Brier %s · %s</p>'
                '</div></li>'
                % (html.escape(r.get("memo_date") or ""),
                   href("/decisions/%s.html" % (r.get("memo") or "")),
                   html.escape(question_map.get(r.get("memo")) or q or r.get("memo") or ""),
                   html.escape(str((tr or {}).get(top.get("name")) or top.get("name")) if top else "—"),
                   html.escape(str(o.get("occurred") or "—")),
                   _fmt_brier(o.get("brier")), "命中" if o.get("top_hit") else "未命中"))
        parts.append('<ul class="index-list">%s</ul>' % "".join(items))
    elif pending:
        due = sorted(r.get("review_date") or "" for r in pending if r.get("review_date"))
        soon = due[0] if due else "—"
        parts.append(
            '<p class="lede">首批宏观判断尚未到期。最近复核日 <strong>%s</strong>，'
            '届时逐条登记实际走向并计算 Brier；在此之前不写「预测准不准」。</p>' % html.escape(soon))
    return "".join(parts)


SCOPE_ZH_CANON = "10+3：东盟十国加中国、日本、韩国（13 个成员），另单列中国香港经济体"
_SCOPE_OLD_RE = re.compile(r"ASEAN\+3[：:][^·\n]*?14 个经济体[^·\n]*")


def _normalize_scope(text):
    """旧周报里写死的范围口径（ASEAN+3…14 个经济体）统一为 10+3 口径。

    历史报告正文保留原样，只把「范围」这一行归一，避免同站点两套说法。
    """
    return _SCOPE_OLD_RE.sub(SCOPE_ZH_CANON, text or "")


def _macro_risk_panel():
    """区域宏观风险信号：把汇率变动翻译成判定，不是又一张水平表。

    判定规则（明示、确定性）：
    - 1月变动 |Δ|>=2% 且方向一致：标记「波动」；
    - 3月变动 |Δ|>=4% 且为贬值方向：标记「压力」；
    - 3月变动 |Δ|>=6%：标记「贬值压力」。
    证据列引用当期报告的核心判断编号（[E#]），读的人能顺着查依据。
    """
    try:
        import market_collect
        latest = market_collect.regional_panel()
    except Exception:  # noqa: BLE001 — 数据缺失不阻断页面
        return ""
    if not latest or "区域汇率" in latest and "|" not in latest:
        return ""
    rows = []
    for line in latest.split("\n"):
        if not line.startswith("|") or "---" in line or "货币" in line:
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 6:
            continue
        name, val, day, w1, m1, m3 = cells[:6]

        def pct(x):
            try:
                return float(x.replace("%", "").replace("+", ""))
            except ValueError:
                return None
        m1v, m3v = pct(m1), pct(m3)
        signals, meanings = [], []
        if m1v is not None and abs(m1v) >= 2:
            signals.append("波动")
            meanings.append("1 个月变动超 2%")
        # regional_panel 的变动是 USD/X：正值=美元升值=本币贬值（对本国是压力）
        if m3v is not None and m3v >= 4:
            signals.append("本币压力")
            meanings.append("3 个月对美元贬值超 4%")
        elif m3v is not None and m3v >= 6:
            signals.append("贬值压力")
            meanings.append("3 个月对美元贬值超 6%")
        rows.append((name, val, day, w1, m1, m3, signals, meanings))
    if not rows:
        return ""
    out = ['<div class="macro-table-wrap" role="region" aria-label="区域宏观风险信号" tabindex="0">',
           '<table><thead><tr><th>经济体</th><th>最新</th><th>1周</th><th>1月</th>'
           '<th>3月</th><th>信号</th><th>含义</th></tr></thead><tbody>']
    for name, val, day, w1, m1, m3, signals, meanings in rows:
        sig = " ".join(signals) if signals else "—"
        mean = "；".join(meanings) if meanings else "变动在阈值内"
        cls = ' class="risk-high"' if signals else ""
        out.append("<tr%s><th scope=\"row\">%s</th><td>%s</td><td>%s</td><td>%s</td>"
                   "<td>%s</td><td>%s</td><td>%s</td></tr>"
                   % (cls, html.escape(name), html.escape(val), html.escape(w1),
                      html.escape(m1), html.escape(m3), html.escape(sig),
                      html.escape(mean)))
    out.append("</tbody></table></div>")
    out.append('<p class="note">信号由确定性阈值判定（1月 |Δ|≥2%、3月贬值 ≥4% 记压力、'
               '≥6% 记贬值压力），不是主观判断；依据见当期报告核心判断的证据编号。'
               '区域汇率数据截至各序列最新观测日。</p>')
    return "".join(out)


def _macro_fx_panel():
    """10+3 区域汇率：六种区域货币对美元的最新值与前 1 周/1 月/3 月变动。

    区域监测里最该有的高频数据；原先只在每日简报里，宏观页反而看不到。
    数据缺失或过期时由采集层标注，绝不编数。
    """
    try:
        import market_collect
        md = market_collect.regional_panel()
    except Exception:  # noqa: BLE001 — 面板缺失不阻断页面，也不留空标题
        return ""
    if not md or md.strip() in ("区域汇率暂无更新。", ""):
        return ""  # 无数据就整节不出现，不留一个空标题
    return md2html(md)


def _macro_market_panel():
    """硬数据面板：复用简报同款仪表条，过期数据由采集层标注，不编数字。"""
    try:
        import market_collect
        md = market_collect.dashboard_strip()
    except Exception:  # noqa: BLE001 — 数据缺失不阻断研究台
        return '<p class="note">市场数据暂无更新。</p>'
    if "暂无更新" in md:
        return '<p class="note">市场数据暂无更新。</p>'
    return md2html(md, demote=True)


def _macro_indicator_panel(path=None):
    """10+3 年度指标：紧凑口径表 + 数据表（不再逐指标铺卡片）。"""
    path = path or os.path.join(OUT, "macro", "indicators.json")
    snapshot = load_json(path) or {}
    countries = snapshot.get("countries") or {}
    definitions = snapshot.get("indicators") or {}
    try:
        import macro_collect
        default_definitions = macro_collect.INDICATORS
    except ImportError:
        default_definitions = {}

    keys = ("gdp_growth", "inflation", "current_account", "reserves_months",
            "unemployment", "government_debt")
    labels = {
        "gdp_growth": "实际 GDP 增速", "inflation": "CPI 通胀",
        "current_account": "经常账户余额", "reserves_months": "储备覆盖进口",
        "unemployment": "失业率", "government_debt": "中央政府债务",
    }
    order = ("BN", "KH", "ID", "LA", "MY", "MM", "PH", "SG", "TH", "VN",
             "CN", "HK", "JP", "KR")
    economy_total = len(order)

    def valid_observations(row):
        valid = []
        if not isinstance(row, dict):
            return valid
        for obs in row.get("observations") or []:
            if not isinstance(obs, dict):
                continue
            try:
                year, value = int(obs.get("year")), float(obs.get("value"))
            except (TypeError, ValueError):
                continue
            if 1900 <= year <= 2200 and math.isfinite(value):
                valid.append((year, value))
        return valid

    def display_time(value):
        if not value:
            return "未知"
        text = str(value)
        if text.endswith("Z"):
            return text[:-1].replace("T", " ") + " UTC"
        return text.replace("T", " ")

    # --- 口径表：指标 / 定义 / 单位 / 覆盖 / 最新年份 ---
    spec_rows = []
    headers = ['<th scope="col">经济体</th>']
    for key in keys:
        spec = dict(default_definitions.get(key) or {})
        saved = definitions.get(key) or {}
        if isinstance(saved, dict):
            spec.update(saved)
        label = spec.get("label") or labels[key]
        unit = spec.get("unit") or ""
        definition = (spec.get("definition_zh") or spec.get("definition")
                      or "指标定义暂缺。")
        covered, years = [], []
        for code in order:
            row = ((countries.get(code) or {}).get("indicators") or {}).get(key) or {}
            valid = valid_observations(row)
            if valid:
                covered.append(code)
                years.append(max(y for y, _ in valid))
        year_text = "—"
        if years:
            lo, hi = min(years), max(years)
            year_text = str(lo) if lo == hi else "%d–%d" % (lo, hi)
        spec_rows.append(
            "<tr><th scope=\"row\">%s</th><td>%s</td><td>%s</td>"
            "<td>%d/%d</td><td>%s</td></tr>"
            % (html.escape(label), html.escape(definition), html.escape(unit or "—"),
               len(covered), economy_total, html.escape(year_text)))
        # 表头单行：只放指标名，单位已在上方口径表，避免两行表头
        headers.append('<th scope="col">%s</th>' % html.escape(label))
    headers.append('<th scope="col">主观测年</th>')

    caliber_table = (
        '<div class="macro-table-wrap" role="region" aria-label="指标口径表" tabindex="0">'
        '<table><thead><tr><th scope="col">指标</th><th scope="col">定义</th>'
        '<th scope="col">单位</th><th scope="col">覆盖</th>'
        '<th scope="col">最新观测年</th></tr></thead><tbody>%s</tbody></table></div>'
        % "".join(spec_rows))

    # --- 数据表：经济体 × 指标（年份只在偏离主观测年时标出，避免整列重复 2025）---
    body_rows = []
    for code in order:
        country = countries.get(code) or {}
        name = country.get("name") or COUNTRY_NAMES_ZH.get(code.lower(), code)
        # 主观测年 = 该经济体各指标最新观测年的众数
        tally = {}
        for key in keys:
            row = (country.get("indicators") or {}).get(key) or {}
            valid = valid_observations(row)
            if valid:
                y = max(v[0] for v in valid)
                tally[y] = tally.get(y, 0) + 1
        modal_year = max(tally, key=lambda y: tally[y]) if tally else None
        cells = ['<th scope="row">%s</th>' % html.escape(name)]
        for key in keys:
            row = (country.get("indicators") or {}).get(key) or {}
            valid = valid_observations(row)
            if not valid:
                cells.append('<td><span>—</span></td>')
                continue
            year, value = max(valid, key=lambda pair: pair[0])
            digits = row.get("digits", 1)
            try:
                value_text = ("%%.%df" % max(0, min(4, int(digits)))) % value
            except (TypeError, ValueError):
                value_text = "%.1f" % value
            stale = row.get("status") == "stale"
            # 只有偏离主观测年或沿用旧值时才显示年份，其余格保持干净
            mark = ""
            if stale or (modal_year is not None and year != modal_year):
                mark = '<small>%d%s</small>' % (year, "†" if stale else "")
            cells.append('<td><span>%s</span>%s</td>' % (html.escape(value_text), mark))
        cells.append('<td><span>%s</span></td>'
                     % (html.escape(str(modal_year)) if modal_year else "—"))
        body_rows.append("<tr>%s</tr>" % "".join(cells))

    refresh = snapshot.get("refresh") or {}
    source = snapshot.get("source") or {}
    status_map = {"ok": "完整", "partial": "部分更新", "failed": "更新失败"}
    status = status_map.get(refresh.get("status"), "状态未知")
    checked = display_time(refresh.get("attempted_at") or source.get("retrieved_at"))

    return (
        caliber_table
        + '<div class="macro-table-wrap macro-num" role="region" aria-label="10+3 年度宏观指标表" tabindex="0">'
        '<table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>'
        % ("".join(headers), "".join(body_rows))
        + '<p class="note">每格只显示数值，观测年统一标在行尾「主观测年」；只有偏离该年的'
        '指标才在格内标出年份（如旧数据），† 表示本轮抓取失败、沿用上次成功值。年度序列不是实时数据，'
        '各经济体最新年份不同，不能当作同年横截面比较。— 表示当前无可用观测，不代表零；中央政府债务指标覆盖有限。'
        '数据源 World Bank Indicators API，最近一轮抓取 %s（%s），'
        '指标代码与原始接口见 <a href="%s">方法论</a>。</p>'
        % (html.escape(checked), html.escape(status), href("/methodology.html"))
    )

def _macro_country_coverage_panel(material):
    coverage = (material or {}).get("country_coverage") or {}
    order = ("BN", "KH", "ID", "LA", "MY", "MM", "PH", "SG", "TH", "VN", "CN", "HK", "JP", "KR")
    rows = []
    for code in order:
        key = code.lower()
        entry = coverage.get(key) or {}
        count = int(entry.get("count") or 0)
        latest = entry.get("latest") or "—"
        rows.append('<li>%s<strong>%d</strong><small>近 45 日宏观信号 · 最近 %s</small></li>'
                    % (html.escape(COUNTRY_NAMES_ZH.get(key, code)), count, html.escape(latest)))
    return ('<ul class="macro-coverage">%s</ul>' % "".join(rows) +
            '<p class="note">按公开情报标题/摘要的宏观词规则统计，不代表该国风险评级或监测完整度；'
            '未命中表示当前筛选窗口内没有可识别条目。</p>')


def _macro_weekly_panel():
    """Render latest weekly report excerpt, archive index and dated static report pages."""
    source_dir = os.path.join(OUT, "macro-weekly")
    try:
        files = [os.path.join(source_dir, name) for name in os.listdir(source_dir)
                 if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.md", name)]
    except OSError:
        files = []
    files.sort(reverse=True)
    archive_rows = []
    latest_raw = ""
    latest_path = None
    for path in files:
        day = os.path.basename(path)[:-3]
        try:
            with open(path, encoding="utf-8") as f:
                raw = f.read()
        except OSError:
            continue
        if latest_path is None:
            latest_raw = raw
            latest_path = path
        report_html = md2html(_normalize_scope(raw))
        report_path = "/macro-weekly/%s.html" % day
        report_body = ('<p class="note"><a href="%s">返回宏观研究</a> · '
                       '<a href="%s">报告归档</a></p>%s'
                       % (href("/macro.html"), href("/macro-weekly/index.html"), report_html))
        write("macro-weekly/%s.html" % day,
              page("10+3 周度宏观研究报告", "周报 · %s" % day, report_body,
                   "macro", big=False, urlpath=report_path))
        archive_rows.append('<li><a href="%s">%s</a></li>' % (href(report_path), html.escape(day)))

    archive_body = ('<p class="lede">覆盖 10+3 的 13 个成员（东盟十国加中国、日本、韩国），并单列中国香港经济体的监测数据。按周归档的 10+3 宏观监测研究报告，每期均含证据编号、'
                    '传导机制、风险情景与下周监测清单；自动化研究材料不代表 AMRO 官方观点。</p>'
                    '<ul class="plain-list">%s</ul>' % ("".join(archive_rows) or "<li>暂无周报。</li>"))
    write("macro-weekly/index.html",
          page("10+3 宏观研究报告归档", "周度研究 · 报告索引", archive_body,
               "macro", big=False, urlpath="/macro-weekly/index.html"))
    if not latest_raw:
        return ('<p class="note">周报尚未生成。云端周度任务启用后，报告将在此更新；'
                '归档入口：<a href="%s">周报列表</a>。</p>' % href("/macro-weekly/index.html"))

    # 研究台读两节：核心判断（结论）+ 传导机制（链条），全文进单期页面。
    # 事实段不摘——它与下方「硬数据与年度指标」表是同一批数据，避免读两遍。
    latest_day = os.path.basename(latest_path)[:-3]
    blocks = re.split(r"(?m)^## ", latest_raw)
    head = blocks[0] if blocks else ""
    picked = []
    for blk in blocks[1:]:
        title = blk.splitlines()[0].strip() if blk.splitlines() else ""
        if title.startswith("本周核心判断") or title.startswith("传导机制与宏观含义"):
            picked.append("## " + blk)
    excerpt = head + "".join(picked) if picked else latest_raw
    report_html = md2html(_normalize_scope(excerpt))
    links = ('<p class="macro-report-links">'
             '<a href="%s">阅读 %s 全文（含传导机制、情景与证据索引）→</a>'
             '<a href="%s">全部报告</a></p>'
             % (href("/macro-weekly/%s.html" % latest_day), html.escape(latest_day),
                href("/macro-weekly/index.html")))
    return '<div class="macro-report-brief">%s</div>%s' % (report_html, links)


def _evidence_rows(rows, tr, limit=10):
    """支撑情报：标题（中文）+ 来源 + 日期 + 中文摘要；英文摘要不显示，保持页面语言一致。"""
    out = []
    for it in (rows or [])[:limit]:
        title = it.get("title") or ""
        shown = tr.get(title) or title
        hover = (' title="%s"' % html.escape(title)) if shown != title else ""
        summary = re.sub(r"\s+", " ", (it.get("summary") or "")).strip()
        letters = [c for c in summary if c.isalpha()]
        if letters and sum(1 for c in letters if "\u4e00" <= c <= "\u9fff") / len(letters) < 0.5:
            summary = ""  # 英文摘要不进中文页面，标题已有译文
        summary = summary[:120] + ("…" if len(summary) > 120 else "")
        out.append(
            '<li><div class="when">%s</div><div><p class="what"><a href="%s"%s>%s</a></p>'
            '%s<p class="note">%s</p></div></li>'
            % (html.escape((it.get("published") or "")[:10] or "—"),
               html.escape(it.get("link") or "#"), hover, html.escape(shown),
               ('<p class="ev-sum">%s</p>' % html.escape(summary)) if summary else "",
               html.escape(_source_name(it.get("source")))))
    return "".join(out) or '<li>暂无材料。</li>'


def build_amro(decision_entries):
    mat = amro_material(_load_items(), decision_entries)
    n_src = _source_count()
    # 页面只呈现报告与数据：判断留痕在「决策备忘录」页，证据索引在每期报告末尾，
    # 这里不再搬运链接清单，也不为此多跑一次翻译。
    body = (
        '<p class="lede">这里直接发布 10+3 宏观研究报告：面向东盟十国加中国、日本、韩国，'
        '另单列中国香港经济体，承担区域宏观与金融稳定监测职能。报告基于公开情报与'
        '结构化指标构建带编号的证据包，逐段标注证据、区分事实与推断、给出传导机制与'
        '可证伪条件；下方是区域汇率与年度宏观指标底表。</p>'

        '<div class="section-head">10+3 宏观研究报告</div>'
        + _macro_weekly_panel()
        + (('<div class="section-head">区域汇率</div>' + _macro_fx_panel())
           if _macro_fx_panel() else '') +
        (('<div class="section-head">宏观风险信号</div>' + _macro_risk_panel())
           if _macro_risk_panel() else '') +

        '<div class="section-head">硬数据与年度指标</div>'
        + _macro_market_panel()
        + _macro_indicator_panel() +

        '<div class="section-head">口径</div>'
        '<ul class="caliber">'
        '<li><b>证据</b>报告逐段标注编号（E# 情报 / D# 结构化数据）；无出处不写数，'
        '材料不足写「材料不足」，引用校验不通过则拒绝发布。</li>'
        '<li><b>数据</b>年度指标来自 World Bank，标注观测年份，各经济体最新年份不同、'
        '不可当同年横截面；区域汇率来自公开行情接口，过期标注日期。</li>'
        '<li><b>范围</b>10+3 十三个成员（东盟十国加中国、日本、韩国），'
        '另单列中国香港经济体；本期证据包取自上述经济体的官方源、AMRO、东盟秘书处等 %d 个公开信源。</li>'
        '</ul>'
        % n_src
    )
    write("macro.html", page("10+3 宏观研究", "研究报告 · 判断 · 数据 · 情报", body, "macro",
                             urlpath="/macro.html"))
    stale = os.path.join(SITE, "amro.html")
    if os.path.exists(stale):
        os.remove(stale)
    return mat


def build_en_index():
    """英文门面页（/en/）。此前只存在于 artifacts/云机本地，换机后 404；
    这里生成一个稳定的英文入口，链接到各中文主页面与评分规则。"""
    body = (
        '<p class="lede">geointel is a global macro intelligence pipeline. '
        "It reads public sources and hard data, writes probabilistic judgments, "
        "and settles them on the record at their review dates.</p>"

        "<h2>What it does</h2>"
        "<p>Every decision memo answers one question with explicit scenarios, "
        "probabilities, falsifiable triggers and a review date. Facts carry numbered "
        "citations back to source material; unsupported numbers are flagged instead of "
        "being filled in. When the review date arrives, the actual outcome is recorded "
        "and scored with the Brier rule.</p>"

        "<h2>Where to look</h2>"
        '<ul class="plain-list">'
        '<li><a href="%s">Daily brief</a> — the latest digest and archive.</li>'
        '<li><a href="%s">Decision memos</a> — scenarios, probabilities and triggers.</li>'
        '<li><a href="%s">Track record</a> — settled forecasts and Brier scores.</li>'
        '<li><a href="%s">10+3 macro research</a> — ASEAN plus China, Japan and Korea.</li>'
        '<li><a href="%s">Methodology</a> — how judgments are made and audited.</li>'
        '<li><a href="%s">Scoring rubric</a> — structural and outcome scoring rules.</li>'
        "</ul>"
        % (href("/index.html"), href("/decisions.html"), href("/track-record.html"),
           href("/macro.html"), href("/methodology.html"), href("/scoring-rubric.md"))
    )
    write(os.path.join("en", "index.html"),
          page("geointel — global macro judgment ledger",
               "Open sources · probabilistic judgments · settlement on the record",
               body, "digest", big=False, lang="en", urlpath="/en/"))
    return 1


def build_scoring_rubric():
    """生成 docs/scoring-rubric.md（评分规则单一来源，随每次建站重写）。"""
    write("scoring-rubric.md", SCORING_RUBRIC)
    return 1


def build():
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

    digest_entries = []
    for path in digests:
        day = os.path.splitext(os.path.basename(path))[0]
        _meta, body = frontmatter(path)
        write(os.path.join("digest", day + ".html"),
              page(cn_date(day), "每日简报",
                   _localize_citations(_kbl(md2html(strip_ops(strip_lede(body))))), "digest"))
        digest_entries.append((day, _meta))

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
    rows = []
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
        rows.append(
            '<li><div class="when">%s</div><div><p class="what"><a href="%s">%s</a></p>'
            '<p class="note">%s</p></div></li>'
            % (html.escape(e["day"] or "—"), e["url"], html.escape(e["question"]),
               " · ".join(note) or "—"))
    total_memos = len(decisions)
    latest_n = len(decision_entries)
    write("decisions.html",
          page("决策备忘录", "情景 · 概率 · 行动建议",
               '<p class="lede">每个条目只回答一个问题：边界、已知事实、关键不确定性、'
               '情景与概率、选项评估、建议动作与触发条件、反面证据、复盘日期。'
               '本页按日期倒序列出全部 %d 版判断（%d 个问题），最新一版不带「旧版」标记；'
               '完整台账与到期对账见<a href="%s">预测战绩</a>。</p>'
               '<ul class="index-list">' % (total_memos, latest_n, href("/track-record.html")) + ("".join(rows) or "<li>暂无</li>") + "</ul>",
               "decisions"))

    # 告警：同一触发条件只保留最近一次，条目改为可点标题，并跨链到对应备忘录
    qmap = all_questions
    seen = set()
    alert_chunks = []
    active = _active_question_slugs()
    for path in alerts[:12]:
        day = os.path.splitext(os.path.basename(path))[0]
        with open(path, encoding="utf-8") as _f:
            text = clean_alert(_f.read(), seen)
        if "## " not in text:
            continue
        # 只展示在役问题（questions.json 里的 slug）的告警：退役演示题的旧告警留在
        # out/alerts 里作为历史，但不再占用告警页——它们用的是早已废弃的扁平关键词规则。
        # 按「## 标题」逐块判定：同一天的文件里往往混着在役题和退役题的触发。
        text = _only_active_chunks(text, active)
        if not text.strip():
            continue
        body = md2html(text, demote=True, preserve_alert_links=True)
        body = re.sub(
            r"\{\{LINK:([a-z0-9-]+)\}\}",
            lambda m: '<a href="%s">%s</a>' % (
                href("/decisions/" + m.group(1) + ".html"),
                html.escape(qmap.get(m.group(1), "相关备忘录"))),
            body)
        alert_chunks.append("<h2>%s</h2>%s" % (cn_date(day), body))
    write("alerts.html",
          page("触发告警", "决策备忘录里的触发条件命中记录",
               "".join(alert_chunks) or '<p class="lede">暂时没有触发。</p>', "alerts"))

    # 战绩页：累计 Brier + 已复盘/待复盘 + 每条备忘录预测 vs 结果
    score_rows = load_score_rows()
    unscored_n = _unscored_memos(os.path.join(OUT, "decisions"), score_rows)
    track_body = build_track_record(score_rows, all_questions, unscored=unscored_n)
    if _lv:
        try:
            _s = _lv.summary(_lv_rows)
            track_body = (
                _lv.home_strip(_lv_rows, "#forecasts")
                + '<h2 id="forecasts">子预测台账</h2>'
                '<p class="lede">每份备忘录附 3–5 条绑定市场序列的二元命题（7 / 30 / 90 天）。'
                '到期由系统按行情自动结算并计 Brier，不经人手；这是最快、最硬的对账。</p>'
                + _lv.forecast_table(_lv_rows, href("/decisions/"),
                                     empty="首批子预测随下一份备忘录生成，7 天后开始结算。")
                + "<h2>子预测校准</h2>" + _lv.calibration_table(_lv_rows)
                + '<h2>情景对账</h2>' + track_body)
        except Exception:  # noqa: BLE001
            pass
    write("track-record.html",
          page("预测战绩", "复盘 · Brier · 预测 vs 结果", track_body,
               "track-record", big=False, urlpath="/track-record.html"))

    # 概率校准页：正文由 review.py 现算，保证永远和 scores.jsonl 同步，
    # 并共用本页当前的 8 项导航；review 不可用或出错时不阻断建站。
    try:
        import review
        cal_body = review.build_page_content()
    except Exception:
        cal_body = None
    if cal_body:
        write("calibration.html",
              page("概率校准", "复盘 · Brier 分 · 命中率", cal_body,
                   "calibration", big=False))

    # 方法论页：静态正文，每次建站重写（内容见 build_methodology）
    write("methodology.html",
          page("方法论", "判断留痕 · 到期对账 · 可核查", build_methodology(), "methodology", big=False,
               urlpath="/methodology.html"))

    # 关键入口：英文门面与评分规则由建站逻辑生成，不依赖 artifacts 分支的历史文件。
    build_en_index()
    build_scoring_rubric()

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
    # 空库保护下 kb.py 不会写 kb.html；全新环境首次建站时补一个空态入口，
    # 否则页脚 /kb.html 会 404，发布闸门也会因缺关键入口而拒绝发布。
    if not os.path.exists(os.path.join(SITE, "kb.html")):
        write("kb.html", page("知识库", "术语 · 主题框架 · 机构 · 指标",
                              '<p class="lede">知识库还没有词条。</p>', "kb", big=False))
    import search_index
    _nav = "".join('<a href="%s">%s</a>' % (href(pp), ll) for ll, pp in
                   (("简报", "/index.html"), ("区域宏观研究", "/macro.html"),
                    ("主线", "/pillars.html"),
                    ("决策备忘录", "/decisions.html"),
                    ("战绩", "/track-record.html"),
                    ("检索", "/search.html")))
    _nav += '<a class="lang-switch" href="%s">EN</a>' % href("/en/")
    search_index.write_search(SITE, search_entries, CSS, href("/index.html"), WORDMARK, _nav)

    # 首页：最新简报 + 档案
    if digests:
        day = digest_entries[0][0]
        _meta, body = frontmatter(digests[0])
        body_html = _localize_citations(_kbl(md2html(strip_ops(strip_lede(body)))))
        # 显著入口：战绩卡（在最新简报正文之前）
        reviewed_n = sum(1 for r in score_rows if r.get("outcome"))
        pending_n = len(score_rows) - reviewed_n
        briers = [r["outcome"]["brier"] for r in score_rows
                  if r.get("outcome") and isinstance(r["outcome"].get("brier"), (int, float))]
        mean_brier = _fmt_brier(sum(briers) / len(briers)) if briers else "—"
        track_card = (
            '<div class="track-card"><a href="%s">'
            '<p class="kicker" style="margin:0 0 6px">预测战绩</p>'
            "<p>已复盘 %d 份 · 待复盘 %d 份 · 累计 Brier %s</p>"
            '<p class="note" style="margin:6px 0 0;color:var(--ink-3);text-indent:0">'
            "每条备忘录都在复核日对答案，预测准不准，看这一页。</p></a></div>"
            % (href("/track-record.html"), reviewed_n, pending_n, mean_brier))
        if _lv:
            try:
                track_card = _lv.home_strip(_lv_rows, href("/track-record.html")) + track_card
            except Exception:  # noqa: BLE001
                pass
        body_html = track_card + pillar_card + body_html
        archive = []
        for d, _m in digest_entries[1:31]:
            archive.append('<li><a href="%s">%s</a></li>'
                           % (href("/digest/" + d + ".html"), cn_date(d)))
        if archive:
            body_html += ('<div class="section-head">历史简报</div>'
                          '<ul class="plain-list">' + "".join(archive) + "</ul>")
        write("index.html", page(cn_date(day), "每日简报", body_html, "digest",
                                 tagline=True))
    else:
        write("index.html", page("全球情报简报", "每日简报",
                                 '<p class="lede">暂无简报。</p>', "digest"))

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

    return {"digests": len(digests), "decisions": len(decisions), "alerts": len(alerts),
            "track_records": len(score_rows)}


if __name__ == "__main__":
    print(build())
