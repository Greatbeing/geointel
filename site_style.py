"""site_style.py — 全站样式表（纯字符串常量）。

为什么单独成模块：本仓库把所有 CSS 内联进每个页面，这是有意的设计
（零额外请求、子目录部署不用处理相对路径、CSP 只需 style-src 'unsafe-inline'）。
但 CSS 里满地是 { }，混进 .format() 模板会逼着每处写成 {{ }}，可读性会崩；
所以它必须是独立常量，作为参数传给模板。
"""
import log

CSS = """
:root{
  --paper:#f6f3ec; --paper-2:#efebe1; --ink:#1d1d1b; --ink-2:#4f4b44;
  --ink-3:#86806f; --rule:#e2dccf; --rule-2:#c9c2b4; --accent:#9b2c1f;
  --c1:#2f6b5e; --c2:#a8761a; --c3:#2e4f73; --c4:#7a3c5e; --c5:#6e7a3a; --c6:#b3a88f;
  --e1:#2f6b5e; --e2:#a8761a; --e3:#2e4f73; --e4:#8a3c6e; --e5:#6e7a3a;
  --e6:#9b2c1f; --e7:#c26a2a; --e8:#1f7f8a; --e9:#5a4a9a; --e10:#b03a4a;
  --e11:#5b6b7a; --e12:#3b3f8f; --e13:#3f7a3a; --e14:#7a5c3e;
  --serif:"Source Han Serif SC","Noto Serif SC","Songti SC",STSong,SimSun,Georgia,serif;
  --sans:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans CJK SC",sans-serif;
  --mono:ui-monospace,"SF Mono",SFMono-Regular,Menlo,Consolas,monospace;
}
@media (prefers-color-scheme: dark){
  :root{
    --paper:#151513; --paper-2:#1d1d1a; --ink:#e8e4dc; --ink-2:#b3ada2;
    --ink-3:#7e786e; --rule:#2e2b26; --rule-2:#433f38; --accent:#d0705a;
    --c1:#6fb09c; --c2:#d2a24a; --c3:#86a8d4; --c4:#c187ae; --c5:#a9b56f; --c6:#8a8172;
    --e1:#6fb09c; --e2:#d2a24a; --e3:#86a8d4; --e4:#c187ae; --e5:#a9b56f;
    --e6:#e0806a; --e7:#e0945c; --e8:#62b4c0; --e9:#9b8fd0; --e10:#dd8090;
    --e11:#93a4b3; --e12:#8f95d6; --e13:#8dbb78; --e14:#b39a7e;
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
/* ==== 区域宏观研究页 v3（2026-12-22 信息架构重排 + 图表） ==== */
/* 设计取向：克制的权威感。层级靠字号/留白/发丝线建立，不用阴影、渐变、色块。
   首屏一图定调，长文移出本页。 */

details.dec-archive{margin:26px 0 0;border-top:1px solid var(--rule);padding-top:14px}
details.dec-archive summary{cursor:pointer;font-family:var(--mono);font-size:12px;
 color:var(--ink-2);letter-spacing:.03em;padding:4px 0}
details.dec-archive summary:hover{color:var(--accent)}
details.dec-archive .index-list{margin-top:10px}
.am-lede{border-top:2px solid var(--ink);padding:22px 0 20px;margin:26px 0 6px}
.am-kicker{font-family:var(--mono);font-size:10.5px;letter-spacing:.22em;
 text-transform:uppercase;color:var(--accent);margin:0 0 14px;text-indent:0}
.body .am-thesis{font-family:var(--serif);font-size:clamp(30px,4.2vw,44px);
 font-weight:600;line-height:1.32;letter-spacing:.002em;margin:0 0 14px;
 border:0;padding:0;display:block;max-width:20em;text-wrap:balance}
.am-deck{font-family:var(--serif);font-size:clamp(15px,1.55vw,17px);line-height:1.72;
 color:var(--ink-2);margin:0 0 22px;text-indent:0;max-width:none;letter-spacing:.004em;
 text-wrap:balance}
.am-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));
 gap:0;border-top:1px solid var(--rule-2);border-bottom:1px solid var(--rule-2);margin:0 0 16px}
.am-kpi{padding:14px 18px 14px 0;border-right:1px solid var(--rule);min-width:0}
.am-kpi:last-child{border-right:0}
.am-kpi b{display:block;font-family:var(--mono);font-size:26px;font-weight:400;
 letter-spacing:-.02em;line-height:1.2;font-variant-numeric:tabular-nums}
.am-kpi span{display:block;font-size:12.5px;color:var(--ink-2);margin-top:4px}
.am-kpi small{display:block;font-size:11px;color:var(--ink-3);margin-top:2px;
 font-family:var(--mono);letter-spacing:.02em}
.am-meta{font-family:var(--mono);font-size:11.5px;color:var(--ink-3);margin:0;
 text-indent:0;letter-spacing:.02em}
.am-meta a{color:var(--ink-2);border-bottom-color:var(--rule-2)}

/* 小节头：一条线 + 左右两端标签 */
.am-sec-h{display:flex;justify-content:space-between;align-items:baseline;
 border-bottom:1.5px solid var(--ink);padding-bottom:7px;margin:52px 0 4px;
 font-family:var(--mono);font-size:11px;letter-spacing:.2em;text-transform:uppercase}
.am-sec-h>span:first-child{color:var(--ink)}
.am-sec-r{color:var(--ink-3);letter-spacing:.08em;text-transform:none;font-size:11px}

/* 图 */
.fig{margin:30px 0 10px;padding:0}
.fig-cap{margin:0 0 12px;text-indent:0;display:block}
.fig-n{display:block;font-family:var(--mono);font-size:10.5px;letter-spacing:.2em;
 text-transform:uppercase;color:var(--accent);margin-bottom:5px}
.fig-t{display:block;font-family:var(--serif);font-size:18px;line-height:1.5;
 color:var(--ink);font-weight:600}
.fig-s{display:block;font-size:12.5px;color:var(--ink-3);margin-top:3px;
 font-family:var(--mono);letter-spacing:.01em}
.fig-src,.fig-note{font-size:11.5px;color:var(--ink-3);margin:6px 0 0;text-indent:0;
 line-height:1.6;font-family:var(--sans)}
.fig-note{margin-top:2px}
.fig-legend{display:flex;flex-wrap:wrap;gap:6px 14px;margin:8px 0 0;padding:0;list-style:none;font-size:11.5px;color:var(--ink-2)}
.fig-legend li{display:inline-flex;align-items:center;gap:5px;margin:0}
.fig-legend i{display:inline-block;width:9px;height:9px;border-radius:2px}
svg.chart{display:block;width:100%;height:auto;overflow:visible}
.ch-bar{fill:var(--ink);opacity:.72}
.ch-bar.hl{fill:var(--accent);opacity:.9}
.ch-label{font-family:var(--sans);font-size:11.5px;fill:var(--ink)}
.ch-sub{font-family:var(--mono);font-size:9.5px;fill:var(--ink-3)}
.ch-val{font-family:var(--mono);font-size:11px;fill:var(--ink-2);
 font-variant-numeric:tabular-nums}
.ch-tick{font-family:var(--mono);font-size:9.5px;fill:var(--ink-3)}
.ch-axis{font-family:var(--sans);font-size:11px;fill:var(--ink-3)}

/* 深读卡：靠线分隔，不用卡片阴影 */
.am-cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));
 gap:0 32px;margin:14px 0 4px}
.am-card{display:block;padding:16px 0 18px;border-bottom:1px solid var(--rule);
 text-decoration:none;border-left:0;color:var(--ink)}
.am-card:hover{color:var(--ink)}
.am-card-k{display:block;font-family:var(--mono);font-size:10.5px;letter-spacing:.18em;
 text-transform:uppercase;color:var(--accent);margin-bottom:6px}
.am-card-t{display:block;font-family:var(--serif);font-size:19px;line-height:1.45;
 font-weight:600;margin-bottom:6px}
.am-card:hover .am-card-t{color:var(--accent)}
.am-card-d{display:block;font-size:13.5px;line-height:1.7;color:var(--ink-2)}
.am-card-go{display:block;font-family:var(--mono);font-size:11px;letter-spacing:.08em;
 color:var(--ink-3);margin-top:10px}
.am-card:hover .am-card-go{color:var(--accent)}

.am-fx table{margin-top:12px}
.am-notes{margin-top:8px}
.am-notes ul.caliber{margin-top:12px}

@media (max-width:640px){
  .body .am-thesis{font-size:23px;line-height:1.55}
  .am-kpis{grid-template-columns:repeat(3,minmax(0,1fr))}
  .am-kpi{padding:12px 8px 12px 0}
  .am-kpi b{font-size:19px}
  .am-kpi small{font-size:10.5px}
  .fig-t{font-size:16px}
}

/* ==== 10+3 宏观页 v2（2026-12-19 去重重构）：判断卡 / 传导链 / 关键读数 / 合并汇率表 ==== */
.mh-hero{border-top:2px solid var(--ink);padding:16px 0 2px;margin:22px 0 4px}
.mh-hero-top{display:flex;justify-content:space-between;align-items:baseline;gap:12px;flex-wrap:wrap}
.body .mh-hero-top h2{margin:0!important;padding:0!important;border:0!important;font-size:26px!important;display:inline-flex}
.mh-range{font-family:var(--mono);font-size:12px;color:var(--ink-3);white-space:nowrap}
.mh-judge{list-style:none;margin:10px 0 0;padding:0}
.mh-judge li{display:grid;grid-template-columns:46px minmax(0,1fr);gap:16px;align-items:start;padding:14px 0;border-bottom:1px solid var(--rule);margin:0}
.mh-judge li:last-child{border-bottom:0}
.mh-b{display:block;margin-top:5px;padding:2px 0;border:1px solid var(--rule-2);font-size:11px;font-weight:600;letter-spacing:.08em;text-align:center;color:var(--ink-2);line-height:1.5;font-family:var(--sans)}
.mh-b.mh-infer{border-color:var(--accent);color:var(--accent)}
.mh-judge p{margin:0;text-indent:0;font-family:var(--serif);font-size:17.5px;line-height:1.82}
.mh-cite{font-family:var(--mono);font-size:11px;color:var(--ink-3);white-space:nowrap}
.mh-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:0;margin:18px 0 4px;border-top:1px solid var(--rule-2);border-bottom:1px solid var(--rule-2)}
.mh-kpi{padding:12px 16px 12px 0;border-right:1px solid var(--rule);min-width:0}
.mh-kpi:last-child{border-right:0}
.mh-kpi b{display:block;font-family:var(--mono);font-size:24px;font-weight:400;letter-spacing:-.02em;font-variant-numeric:tabular-nums;line-height:1.3}
.mh-kpi b small{font-size:13px;color:var(--ink-3)}
.mh-kpi span{display:block;font-size:12px;color:var(--ink-3);line-height:1.5}
.mh-chains{margin:6px 0 0}
.mh-chain{border:1px solid var(--rule-2);padding:14px 16px;margin:12px 0}
.mh-chain-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:0}
.mh-step{padding:0 14px 0 0;margin-right:14px;border-right:1px solid var(--rule);min-width:0}
.mh-step:last-child{border-right:0;margin-right:0;padding-right:0}
.mh-k{display:block;font-family:var(--mono);font-size:10.5px;letter-spacing:.14em;color:var(--accent);margin-bottom:4px}
.mh-v{display:block;font-size:13px;line-height:1.65;color:var(--ink)}
.mh-chain-note{margin:10px 0 0!important;padding-top:8px;border-top:1px dotted var(--rule);font-size:12px!important;line-height:1.65;color:var(--ink-3)!important;text-indent:0!important}
.mh-fx-sum{margin:10px 0 0;text-indent:0;font-size:13px;color:var(--ink-2)}
.mh-fx-pointer{margin:22px 0 0!important;text-indent:0!important;font-size:13px;color:var(--ink-3)}
.mh-details{margin:8px 0 0;border-top:1px solid var(--rule)}
.mh-details>summary{cursor:pointer;font-family:var(--mono);font-size:12px;letter-spacing:.06em;color:var(--ink-2);padding:12px 0}
.mh-details[open]>summary{color:var(--ink);border-bottom:1px solid var(--rule-2)}
.macro-table-wrap table.mh-fx td:last-child,.macro-table-wrap table.mh-fx th:last-child{text-align:left;white-space:nowrap}
.mh-journal .mh-jlede code{font-family:var(--mono);font-size:12px}
.ql-report{margin:34px 0 10px}
.ql-band{display:flex;justify-content:space-between;align-items:baseline;border-top:2px solid var(--ink);border-bottom:1px solid var(--rule-2);padding:7px 0;margin:0 0 22px;font-family:var(--mono);font-size:11px;letter-spacing:.18em;text-transform:uppercase;color:var(--ink-2)}
.ql-band-r{color:var(--accent)}
.ql-cover{border-bottom:1px solid var(--rule-2);padding-bottom:22px;margin-bottom:6px}
.ql-kicker{font-family:var(--mono);font-size:10.5px;letter-spacing:.22em;text-transform:uppercase;color:var(--accent);margin:0 0 10px;text-indent:0}
.body .ql-title{font-family:var(--serif);font-size:40px;line-height:1.18;letter-spacing:-.01em;margin:0 0 10px;border:0;padding:0;display:block}
.ql-sub{font-family:var(--serif);font-size:16px;color:var(--ink-2);margin:0 0 20px;text-indent:0;line-height:1.6}
.ql-meta{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:0;margin:0 0 22px;border-top:1px solid var(--rule);border-bottom:1px solid var(--rule)}
.ql-meta-row{padding:9px 14px 9px 0;border-right:1px solid var(--rule);min-width:0}
.ql-meta-row:last-child{border-right:0}
.ql-meta dt{font-family:var(--mono);font-size:10px;letter-spacing:.14em;text-transform:uppercase;color:var(--ink-3);margin:0 0 3px}
.ql-meta dd{margin:0;font-size:13px;line-height:1.55;color:var(--ink)}
.ql-toc{margin:0}
.ql-toc-h{font-family:var(--mono);font-size:10.5px;letter-spacing:.2em;text-transform:uppercase;color:var(--ink-3);margin:0 0 8px;text-indent:0}
.ql-toc ol{list-style:none;margin:0;padding:0;columns:2;column-gap:36px;counter-reset:none}
.ql-toc li{break-inside:avoid;margin:0 0 6px;padding:0 0 0 26px;border:0;font-size:13.5px;
line-height:1.6;counter-increment:none;position:relative}
/* 目录用自己的连续编号，不能继承 .body ol>li 的 counter（否则全部显示 01） */
.ql-toc li::before{content:counter(ql-toc-num,decimal-leading-zero);counter-increment:ql-toc-num;
position:absolute;left:0;top:2px;font-family:var(--mono);font-size:10.5px;color:var(--ink-3);letter-spacing:.06em}
.ql-toc ol{counter-reset:ql-toc-num}
.ql-toc-l3{padding-left:40px!important}
.ql-toc-l3::before{content:none!important;counter-increment:none}
.ql-toc a{color:var(--ink);border-bottom:0}
.ql-toc a:hover{color:var(--accent)}
.ql-toc-l3{padding-left:16px!important;font-size:12.5px!important}
.ql-toc-l3 a{color:var(--ink-2)}
.ql-report .body h2,.ql-report h2{scroll-margin-top:18px}
.ql-report h2{margin-top:42px}
.ql-report h3{scroll-margin-top:18px}
.ql-report p{font-size:16.5px;line-height:1.92}
.ql-report table{font-size:13px}
.ql-report .ql-foot{margin-top:26px;padding-top:12px;border-top:1px solid var(--rule)}
@media(max-width:760px){.body .ql-title{font-size:29px}.ql-toc ol{columns:1}.ql-meta{grid-template-columns:1fr}.ql-meta-row{border-right:0;border-bottom:1px solid var(--rule)}}
.mh-journal{margin:26px 0 4px}
.mh-jlede{text-indent:0;font-size:14px;line-height:1.75;color:var(--ink-2);margin:8px 0 4px}
.mh-jsum{font-family:var(--mono);font-size:12px;color:var(--ink-2);margin:4px 0 0;text-indent:0}
.mh-jsum b{font-weight:600;color:var(--ink)}
.body table.mh-jou{font-size:12.5px;min-width:840px}
.body .mh-jou td,.body .mh-jou th{padding-right:12px}
.mh-jou td.mj-id{font-family:var(--mono);font-size:11px;white-space:nowrap;color:var(--ink-3)}
.mh-jou td.mj-claim{font-family:var(--serif);font-size:14px;min-width:200px}
.mh-jou td.mj-spec{font-family:var(--mono);font-size:12px;white-space:nowrap}
.mh-jou td.num{font-family:var(--mono);font-variant-numeric:tabular-nums;white-space:nowrap}
.mh-jwarn{margin:8px 0 0;padding:8px 10px;border-left:2px solid var(--accent);font-size:12.5px;line-height:1.7;color:var(--ink-2);text-indent:0;background:rgba(0,0,0,.02)}
.mj-tag{display:inline-block;font-family:var(--mono);font-size:11px;letter-spacing:.06em;padding:0 6px;border:1px solid var(--rule-2);color:var(--ink-2)}
.mj-tag.mj-hit{border-color:#2f6b3a;color:#2f6b3a}
.mj-tag.mj-miss{border-color:var(--accent);color:var(--accent)}
.mj-tag.mj-wait{border-style:dashed;color:var(--ink-3)}
.mh-thesis-line{margin:10px 0 2px;text-indent:0;font-family:var(--serif);font-size:20px;line-height:1.72;color:var(--ink)}
.mh-score-wrap,.mh-scenario-wrap{max-width:100%;overflow-x:auto;-webkit-overflow-scrolling:touch;margin:4px 0 6px}
.body .mh-score-wrap table{min-width:740px;margin:10px 0 2px;font-size:13px}
.body .mh-score-wrap td,.body .mh-score-wrap th{padding-right:12px}
.body .mh-score-wrap th:nth-child(3),.body .mh-score-wrap td:nth-child(3),.body .mh-score-wrap th:nth-child(4),.body .mh-score-wrap td:nth-child(4){white-space:nowrap}
.body .mh-score-wrap td:nth-child(1){font-family:var(--mono);white-space:nowrap;color:var(--accent)}
.body .mh-scenario-wrap td:nth-child(1){font-weight:600;white-space:nowrap}
.body .mh-scenario-wrap table{min-width:640px;margin:10px 0 2px;font-size:13px}
.mh-judge li{row-gap:6px}
@media(max-width:760px){.mh-chain-grid{grid-template-columns:1fr;gap:10px}.mh-step{border-right:0;border-bottom:1px solid var(--rule);padding:0 0 8px;margin:0}.mh-step:last-child{border-bottom:0}}

/* ==== 2026-12-27 版面修正 ==== */
/* .body p 的 text-indent:2em / text-align:justify（特异性 0-1-1）会盖掉组件
   自己写的 text-indent:0（单类 0-1-0）。结果首屏 kicker / 副标题 / 元信息、
   图注 Source/Note、台账导语都被缩进 2em；副标题还两端对齐 → 字距被拉开。
   这里用更高的特异性统一关掉（只列非正文组件段落，正文 p 仍是首行缩进）。 */
.body p.am-kicker,.body p.am-deck,.body p.am-meta,.body p.mh-jlede,
.body p.mh-jsum,.body p.mh-fx-sum,.body p.note,.body p.fig-src,.body p.fig-note,
.body p.en-call,.body p.en-sub,.body p.en-src{
  text-indent:0; text-align:left}
/* 窄屏图表：SVG 是 viewBox 等比缩放，缩到 335px 宽时 11.5px 的字只剩 ~5.6px。
   给图一个横向滚动容器，最小宽度 560px，字回到可读大小。 */
.fig-plot{overflow-x:visible}
@media (max-width:640px){
  .fig-plot{overflow-x:auto; -webkit-overflow-scrolling:touch}
  .fig-plot svg.chart{min-width:560px}
}

/* ==== English edition (en_site.py) ==== */
/* English typography: the Chinese editorial default (first-line indent 2em + justify)
   reads badly in English and made some paragraphs indented while components were not.
   English paragraphs are flush left, left-aligned, with a readable measure; tables and
   figures keep the full column width. */
html[lang="en"] .body p{text-indent:0; text-align:left}
html[lang="en"] .body > p{margin:0 0 .95em}
html[lang="en"] .body > p:not(.en-call):not(.en-src),
html[lang="en"] .body blockquote p,
html[lang="en"] .body > ul, html[lang="en"] .body > ol,
html[lang="en"] .ql-report p, html[lang="en"] .ql-report ul, html[lang="en"] .ql-report ol{
  max-width:48em}
html[lang="en"] .ql-report .ql-toc ol, html[lang="en"] .ql-report p.ql-kicker,
html[lang="en"] .ql-report p.ql-sub, html[lang="en"] .ql-report p.ql-toc-h,
html[lang="en"] .ql-report p.fig-src, html[lang="en"] .ql-report p.fig-note,
html[lang="en"] .body p.fig-src, html[lang="en"] .body p.fig-note{max-width:none}
html[lang="en"] .body p.lede{font-size:18px; line-height:1.7}
html[lang="en"] .body ul li::marker{content:"\2022  "; font-size:11px}
html[lang="en"] .body h2, html[lang="en"] .body h3{letter-spacing:.01em}
html[lang="en"] .fig-legend{font-size:10.5px; gap:5px 11px}
html[lang="en"] .fig-legend li{gap:4px}
html[lang="en"] .fig-legend i{width:8px; height:8px}
.en-call{font-family:var(--serif);font-size:27px;line-height:1.4;font-weight:600;
  letter-spacing:.002em;margin:8px 0 8px;max-width:none}
/* 英文标题比中文长：按长度分档字号，保证桌面端像中文站一样一行放下。 */
.en-call.lg{font-size:34px}
.en-call.md{font-size:30px}
.en-call.sm{font-size:25px}
.en-call.xs{font-size:21px}
.en-call.xxs{font-size:18px}
.en-sub{font-size:15px;line-height:1.8;color:var(--ink-2);margin:0 0 18px;max-width:none}
.en-src{font-family:var(--mono);font-size:11px;letter-spacing:.14em;text-transform:uppercase;
  color:var(--accent);margin:20px 0 4px;text-indent:0}
.body table.en-table{font-size:13px}
.en-table td.en-num{font-family:var(--mono);font-size:12px;white-space:nowrap;
  font-variant-numeric:tabular-nums}
.en-table td.en-id{font-family:var(--mono);font-size:11px;white-space:nowrap;color:var(--ink-3)}
.en-table td.en-spec{font-family:var(--mono);font-size:11.5px;white-space:nowrap}
.en-table td.en-due,.en-table td.en-status{white-space:nowrap}
/* English report tables (weekly / quarterly markdown → HTML): wrapped in a scroll
   container, column classes added by en_site._wrap_en_tables so short columns never
   break mid-token ("1 month" / "@2027-01-28" / "[M13][M3]"). */
.en-md-wrap{max-width:100%; overflow-x:auto; -webkit-overflow-scrolling:touch; margin:22px 0}
.body .en-md-wrap table.en-md-table{min-width:940px; font-size:12.5px; margin:0; line-height:1.6}
.body table.en-md-table th{padding:0 12px 8px 0}
.body table.en-md-table td{padding:9px 12px 9px 0}
.body table.en-md-table td:last-child,.body table.en-md-table th:last-child{padding-right:0}
.body table.en-md-table td.en-nw{white-space:nowrap}
/* English quarterly cover / highlights card */
.en-qcard{border-top:2px solid var(--ink); border-bottom:1px solid var(--rule-2);
  padding:18px 0 6px; margin:34px 0 8px}
.en-qcard .ql-band{margin-bottom:16px}
.en-qcard-h{font-family:var(--serif); font-size:26px; line-height:1.3; font-weight:600;
  margin:0 0 6px}
.en-qcard .en-sub{margin-bottom:14px}
.en-qcard ul{margin:10px 0 12px}
@media (max-width:640px){.en-call,.en-call.lg,.en-call.md,.en-call.sm,.en-call.xs,.en-call.xxs{font-size:23px;line-height:1.45}
  .en-qcard-h{font-size:21px}}
"""

# 判断账本层（可选模块）：缺失时保留基础样式，相关板块自动降级不渲染。
try:
    import ledger_view as _lv

    CSS += _lv.CSS
except Exception as exc:  # noqa: BLE001
    log.debug("site_style.ledger_view_unavailable", error=str(exc)[:200])
