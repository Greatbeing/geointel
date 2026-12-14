"""站点静态资产：品牌常量、评分规则与内联 CSS。"""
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
