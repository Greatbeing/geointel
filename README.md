<p align="center">
  <a href="https://greatbeing.github.io/geointel/"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/assets/banner-dark.png"><img src=".github/assets/banner-light.png" alt="geointel — 全球宏观 · 判断账本 · 到期对账" width="100%"></picture></a>
</p>

<p align="center">
  <a href="https://greatbeing.github.io/geointel/"><b>在线阅读</b></a>
  &nbsp;·&nbsp;
  <a href="https://greatbeing.github.io/geointel/pillars.html">全球主线</a>
  &nbsp;·&nbsp;
  <a href="https://greatbeing.github.io/geointel/macro.html">区域宏观研究</a>
  &nbsp;·&nbsp;
  <a href="https://greatbeing.github.io/geointel/track-record.html">预测战绩</a>
  &nbsp;·&nbsp;
  <a href="https://greatbeing.github.io/geointel/search.html">检索</a>
  &nbsp;·&nbsp;
  <a href="https://greatbeing.github.io/geointel/feed.xml">Atom 订阅</a>
</p>

<p align="center">
  <a href="https://github.com/Greatbeing/geointel/actions/workflows/test.yml"><img src="https://img.shields.io/github/actions/workflow/status/Greatbeing/geointel/test.yml?style=flat-square&label=tests&color=1d1d1b&labelColor=f6f3ec" alt="tests"></a>
  <img src="https://img.shields.io/badge/dependencies-none-1d1d1b?style=flat-square&labelColor=f6f3ec" alt="no dependencies">
  <img src="https://img.shields.io/badge/stdlib-python%20%2B%20sqlite-1d1d1b?style=flat-square&labelColor=f6f3ec" alt="stdlib">
</p>

<br>

> 多数情报工具止于「发生了什么」。geointel 用框架先把它读懂，再多走三步：**写下推导，给出概率，并在到期那天认账。**

<br>

<picture><source media="(prefers-color-scheme: dark)" srcset=".github/assets/loop-dark.png"><img src=".github/assets/loop-light.png" alt="采集 → 简报 → 研究 → 判断 → 对账"></picture>

<br>

> 更新可通过 [Atom feed](https://greatbeing.github.io/geointel/feed.xml) 订阅（60 条最新简报+备忘录）；
> 站点的 [sitemap](https://greatbeing.github.io/geointel/sitemap.xml) 列出全部页面。

### 五条原则

**只说材料里有的。** 每个结论附原文链接与抓取时间；材料不够，就写「材料不足」，不让模型补。

**先框架，后判断。** 每条主线有一张分析框架卡片（`frameworks/pillars.json`）：理论、关键变量、传导机制、领先指标。备忘录先做框架诊断，再写市场已定价什么、我们和市场哪里不一样，最后才给判断——洞察就是那个分歧。

**给概率，不给形容词。** 「可能」「或将」不算判断。备忘录写情景概率（由关键变量的取值区间推导）、触发条件、证伪条件和复盘日期；每份还附 3–5 条绑定市场序列的子预测（7 / 30 / 90 天）。

**到期认账。** 子预测由系统按行情自动结算并计 Brier，偏差再回流到下一份备忘录的提示词；情景走向在复盘日登记。猜对猜错都留在战绩页上。

**宁缺毋滥的告警。** 主体、动作、对象须在同一篇材料里同时成立；可再请 LLM 逐条复核，出错时降级而不沉默。

<br>

### 全球宏观主线（8 条）

`questions.json` 共 15 题，每题标一条主线，每天轮转更新一题。每份备忘录的推导结构固定为：**框架诊断 → 市场定价与分歧 → 传导链 → 关键不确定性 → 情景（概率由变量区间推出）→ 选项与触发条件 → 证伪条件**，并即时评结构分与分析分（后者评推导质量：框架、分歧、传导链依据、驱动变量、概率推导、较上期变化）。

| 主线 | 框架要点 | 关键序列 |
|---|---|---|
| 货币政策 | 泰勒规则偏离、央行反应函数、市场隐含路径 | `DFF` `ECBDFR` `DGS2` |
| 利率与曲线 | 期限溢价分解、曲线形态与周期 | `DGS10` `US210` `TP10`（背景）`DFII10` |
| 美元与外汇 | 实际利差、美元微笑、国际收支 | `DTWEXBGS` `USDCNY` `EURUSD` `USDJPY` |
| 增长与通胀 | 产出缺口、菲利普斯曲线、通胀预期是否脱锚 | `CPILFESL` `PCEPILFE` `UNRATE` `T10YIE` |
| 商品与能源 | 供需平衡、库存与期限结构、地缘风险溢价 | `BRENT` `WTI` `HHGAS` `COPPER`（背景） |
| 信用与金融条件 | 信贷周期、金融条件指数、金融加速器 | `USHY` `VIX` |
| 财政与主权 | 主权债务可持续性：债务动态 Δd≈(r−g)·d−pb、LIC DSF、MAC SRDSF、外部脆弱性 | `DFII10` `DGS10` `DTWEXBGS` + World Bank 年度指标 |
| 贸易与地缘 | 关税转嫁与贸易转移、供应链重构 | `USDCNY` `BRENT` |

中国是主干经济体（美、欧、日、中并列），同时也是下面区域透镜的成员。财政与主权主线看的是主权债务可持续性，不是融资执行细节。

**子预测（自动结算）**：每份备忘录的 `forecasts` 是绑定日频序列的二元命题（如「2027-01-12 前后 10 年美债 ≥ 4.50%，概率 35%」）。`market_collect.py` 每日取数后由 `forecast.py` 按结算日当天或之前最近一条观测自动判定，写入 `forecasts.jsonl`；战绩页展示台账、分档校准与距阈值最近的读数。月频/周频序列只作背景，不用于结算——拿不到数据就记「无法结算」，不猜。

<br>

### 区域透镜：10+3 宏观研究（13 个经济体）

全球主干之上的一个区域透镜，口径在 `lenses/asean3.json`。`macro.html` 把三样东西放在一页上：机构产出、区域宏观信号、已写下的判断。

- **机构发布**：AMRO 站点四个 RSS（最新、新闻稿、讲话、10+3 标签）全收；东盟秘书处只收命中研究/数据词的条目——它一天十几条礼节性会见，不收进来会把这一节刷屏。
- **区域宏观信号**：覆盖 10+3 的 13 个成员——文莱、柬埔寨、印尼、老挝、马来西亚、缅甸、菲律宾、新加坡、泰国、越南，加上中国、日本、韩国；中国香港作为单列经济体一并研究、不占成员名额、数据不与内地合并。每个成员/经济体接央行 / 统计局 / 财政部等官方发布（Google News `site:` 查询），region 存代码，分组不靠标题里的名字。
- **两档宏观词**：核心词（增长、物价、货币、外部账户、劳动力）单独成立；弱词（税收、贸易、投资、指数、调查）只对官方源成立——不分档的话「税收养了煤老板的私人飞机」这种报道靠一个 tax 就进板块了。
- **取数与去噪**：按经济体轮替，单一国家最多两条；空标题、纯机构名、模板页、订阅页有独立门槛；全球主干新增信源不进本板块。
- **相关判断**：问题命中财政与宏观主题词的备忘录，带置信度与复盘日期。
- **结构化指标**：每日从 World Bank Indicators API 更新实际 GDP 增速、CPI、经常账户占 GDP、外储进口覆盖月数、ILO 模型失业率、中央政府债务占 GDP；页面逐格标观测年，接口失败则保留旧值并标“旧”，不插值、不补零。
- **国别覆盖**：显示近 45 日筛选到的各国宏观信号数与最近日期；这是公开情报的覆盖提示，不是风险评级或监测完整度。
- **周度研究**：云端每周把近 7 日情报和年度指标编成 E#/D# 证据包，运用开放经济宏观、外部脆弱性、财政空间、货币政策权衡和区域溢出框架，产出“核心判断—事实与分化—传导机制—风险与证伪—下周监测”报告，并在 Pages 建档。

设计借鉴 AMRO 公布的国别监测、区域/金融/财政监测和专题研究结构；这是独立的自动化研究辅助工具，不代表 AMRO，也不等同于其完整职能。结构化数据为年度频率，各国最新年份可能不同；债务指标覆盖并不完整，缺失不代表零或低风险。口径写在页面末尾，不写在代码注释里。

<br>

### 每日简报（保留）

首页仍是每日地缘情报简报：核心利率/汇率、今日要点、分区动态、值得跟踪的信号。顶部有一条判断账本摘要（本周到期子预测、离阈值最近的读数、已结算战绩）。

**两页分工（2026-12-19 去重重构）**：首页只做「今天发生了什么」——每日简报 + 全球利率/汇率仪表条；
「区域宏观研究」只做「10+3 研究」——本周核心判断 → 传导机制 → 关键读数 → 区域汇率与风险信号 → 年度指标 → 口径。
10+3 区域汇率只在宏观页出现一次（首页只留一句指向链接），宏观页内部也不再重复「核心利率 / 汇率」。
宏观页的周报摘录做成结构化呈现：核心判断是带「事实 / 推断」徽标的卡片，传导机制拆成 冲击 → 变量 → 影响 → 可观察后果 四段链，
区域汇率与风险信号合成一张表（信号是最后一列），年度指标默认折叠。

<br>

### 开始

```bash
./run-collect.sh                     # 采集，并评估触发条件
./run-digest.sh                      # 今日简报
./run-decide.sh "未来 90 天美联储是否再加息：DFF 相对泰勒规则与 2 年期隐含路径的偏离" --horizon 90 --slug fed-path
python3 -m render                    # 生成 docs/ 静态站
python3 macro_collect.py             # 更新 10+3 年度指标快照
python3 macro_weekly_report.py       # 生成当周带来源索引的宏观周报
python3 forecast.py --settle         # 结算到期子预测并看校准摘要
GEOINTEL_LLM_OFFLINE=1 python3 -m unittest discover -s tests   # 离线跑测试，禁止真实 LLM 调用
```

只需要 Python 标准库与 SQLite FTS5。LLM 走本机 magpie 网关 `127.0.0.1:3425`。
（测试默认也是离线的：tests/test_00_offline_default.py 在 import 期 setdefault 该变量。）

问题带 `pillar` 字段决定用哪张框架卡片；手动单题不带主线时按旧 prompt 生成，老行为不变。

### 分支与发布

`main` 有两层保护。

**一、ruleset `protect-main`（GitHub 侧）**：禁止删除分支、禁止强推（force-push）、
要求线性历史（不许合并提交）。**bypass 列表为空——对仓库管理员同样生效**
（经典分支保护若勾掉「不限制管理员」，管理员就绕过全部规则，等于没保护）。

**二、推送点检查闸门（推送前）**：推 `main` 之前先过 `prepush_check.sh`——
ruff、mypy、单元测试，与 CI 同版本同参数。本机与云机都已装齐（云机实测 3 秒，
本机约 15 秒）。三项**按可用性分级**：测试必过；ruff/mypy 有就跑、没装就明示
跳过——新机器上漏装工具不该把自动推送卡死。

云机一次性准备（版本必须与 CI 一致，见 `.github/workflows/test.yml`）：

```bash
python3 -m pip install --user --break-system-packages "ruff==0.15.11" "mypy==2.4.1"
```

（Ubuntu 的 PEP 668 会拒绝普通 `--user` 安装；`--break-system-packages` 配 `--user`
只写 `~/.local`，不碰系统包。）

为什么 CI 门槛不放在 GitHub 的 required status checks：`main` 上 **100/204 条提交
由云机身份 `geointel@local` 创建**，云机是一等开发机。required checks 与
「必须走 PR」会当场掐断它的自动推送；给云机加 bypass 又等于对同一个 admin 身份
失效（云机用的就是仓库 owner 的凭据）。两条路都不通，所以门槛落在**推送点**。

- **云机**：`publish.sh` 推 `main` 前调 `./prepush_check.sh`；失败则不推、`rc=1`
  记进 health。生成物在前面的步骤已同步，所以**站点照常更新，只挡代码推送**。
- **本机**：`git config core.hooksPath hooks` 启用 `hooks/pre-push`，
  **只在推 `main` 时**触发；推 `artifacts` 或标签不拦（可再生生成物，
  卡它等于让站点停更）。
- **紧急跳过**：`PREPUSH_SKIP=1 git push`（会打印「此推送未经测试验证」留痕）。
- **生成物不进 `main`**：`docs/`、`out/` 由 `publish.sh` 同步到 `artifacts` 分支，
  GitHub Pages 从 `artifacts:/docs` 发布。`artifacts` 不做非快进保护（云机对它
  用 rebase 后快进推送）。

<br>

<details>
<summary><b>组件</b></summary>
<br>

| | |
|---|---|
| `taxonomy.py` | 主线（8）与透镜口径：由 category/region/信源推导 pillar 与 lenses，不迁移老数据 |
| `frameworks/pillars.json` · `frameworks.py` | 每条主线的框架卡片（理论/变量/传导/领先指标/历史可比/误区），按 pillar 注入 prompt |
| `collect.py` | 并发抓取、容错解析、URL 去重；429/5xx 退避重试；结束时汇总失败源 |
| `store.py` | SQLite + FTS5；中文问题经 `LEXICON` 映射为英文检索词；补位材料标 `matched=False` |
| `market_collect.py` | 市场硬数据（FRED · ECB · Frankfurter，免 key）：政策利率、美债、汇率、油气、信用利差、VIX、盈亏平衡通胀、TIPS 实际利率、期限溢价（背景）、失业率（背景） |
| `forecast.py` | 子预测自动结算（Brier 台账 `forecasts.jsonl`）与校准反馈回流 |
| `analysis_score.py` | 分析分：评推导质量（框架诊断/市场分歧/传导链依据/驱动变量/概率推导/较上期变化） |
| `ledger_view.py` · `pillars_view.py` | 判断账本页面层：首页账本条、备忘录推导卡与子预测表、战绩页子预测台账与校准；主线页按内容归类 |
| `macro_collect.py` | World Bank 年度宏观指标采集；失败保留上次有效值并标记旧值 |
| `macro_weekly_report.py` | E#/D# 证据约束的 10+3 周报生成、引用校验与归档 |
| `digest.py` | 每日简报 |
| `decide.py` | 决策备忘录（框架推导结构），落盘即评结构分与分析分 |
| `watch.py` | 触发条件：关键词组、排除词、LLM 复核、推送去重 |
| `score.py` · `review.py` | 结构分、情景 Brier 与校准 |
| `render/` | 离线可读的静态站（common / digest / decisions / track_record / macro 子模块），单文件 CSS，无外链；导航 6 项，其余页面在页脚 |
| `llm.py` | 网关客户端：预算翻倍重试，失败换模型；本机网关挂了可回退备用 OpenAI 兼容端点 |

</details>

<details>
<summary><b>触发条件写法</b></summary>
<br>

```json
{
  "id": "t2", "type": "count", "threshold": 2,
  "keyword_groups": [
    ["netherlands", "japan", "south korea"],
    ["adopts", "aligned with us", "implements"],
    ["export control", "export restrictions"]
  ],
  "exclude_keywords": ["education", "exam"]
}
```

组内任一，组间全部。`exclude_keywords` 命中即排除。ASCII 词按词边界匹配、兼容复数；中日韩词按子串。
旧式 `keywords` 仍兼容。`value` 型触发器绑定 `series` 时按市场数据自动判定，否则列入「需人工读数」。

子预测（`forecasts`）与触发条件同理：只能用硬数据表里的日频序列，结算日为生成日 + 期限（7/30/90 天三档）。

</details>

<details>
<summary><b>配置与运行</b></summary>
<br>

| 环境变量 | 作用 |
|---|---|
| `GEOINTEL_WATCH_LLM_VERIFY=1` | 开启告警 LLM 语义复核（同 `--llm-verify`），默认关闭 |
| `GEOINTEL_ALERT_WEBHOOK` | 飞书机器人；只推新激活的触发器，失败下轮重试 |
| `GEOINTEL_LLM_BASE_URL` | 备用 OpenAI 兼容端点（如 `https://api.deepseek.com`）；主网关失败时自动回退 |
| `GEOINTEL_LLM_API_KEY` | 备用端点的 key；不设则不带 Authorization |
| `GEOINTEL_LLM_MODEL` | 备用端点的模型名（如 `deepseek-flash`）；与上两项都设才启用回退，三者都不设行为与旧版一致 |
| `GEOINTEL_ARTIFACTS_DIR` | 生成物 artifacts 克隆目录；默认仓库同级 `geointel-artifacts`，不存在时首次发布自动 clone |
| `GEOINTEL_DB` | 情报库路径；默认仓库内 `data/intel.db` |

推荐的备用端点示例（DeepSeek，厂商无关实现，换别家只需改这三个值）：

```bash
export GEOINTEL_LLM_BASE_URL="https://api.deepseek.com"
export GEOINTEL_LLM_MODEL="deepseek-flash"
export GEOINTEL_LLM_API_KEY="<your-deepseek-api-key>"   # 去 DeepSeek 平台申请，不要把真实 key 写进任何文件或提交记录
```

| timer | 周期 | |
|---|---|---|
| `geointel-collect` | 每 2 小时 | 采集 · 评估 · 发布 |
| `geointel-digest` | 00:20 UTC | 每日简报 |
| `geointel-watch` | 00:45 UTC | 评估兜底 |
| `geointel-decide` | 01:00 UTC | 轮转生成一份备忘录（10 题约 10 天一轮） |
| `geointel-market` | 00:10 UTC | 更新市场硬数据并结算到期子预测 |
| `geointel-macro-daily` | 00:15 UTC | 更新 10+3 年度指标、渲染并发布宏观页 |
| `geointel-macro-weekly` | 每周日 03:00 UTC | 生成带证据链的区域宏观报告并更新归档 |

运行于云机，systemd user timer 驱动；空闲挂起后由 `Persistent=true` 补跑。上述 timer 需要运行 `install-geointel.sh` 后才会安装启用；仓库中的配置不代表远端已经部署。

生成物（`docs/`、`out/`、`scores.jsonl`、`forecasts.jsonl`、`questions.json.state.json`）不进 `main`（已在 `.gitignore` 中排除，本地保留）：`publish.sh` 把它们同步到同级目录的 `geointel-artifacts` 克隆并推到 `artifacts` 分支，GitHub Pages 从 `artifacts:/docs` 发布。artifacts 目录可用环境变量 `GEOINTEL_ARTIFACTS_DIR` 覆盖，不存在时首次发布会自动 clone。

</details>

<details>
<summary><b>版式</b></summary>
<br>

站点是给人读的报告，不是仪表盘：运维数字不上页面；出处压成灰色小字；概率渲染为数字加一条发丝线，50% 就是半条。单栏报告版式，衬线标题，导航 6 项，深色与打印样式齐备。

**中文站与英文站的分工**（2026-12-31 定）：中文站是「账本」——每日简报、决策备忘录、告警、校准、知识库、检索，全量、日更，给持续追更的人看；英文站是「作品」——Home、10+3 Macro（英文周报 + 旗舰季报）、Track record、Methodology 四页，周更 + 季更，英文原生写作，给第一次来的人五分钟内看懂「这是什么、判断准不准、方法是什么」。英文站不翻译每日简报/告警/知识库/检索；两边的战绩与校准同源同数，页脚互链。

</details>

<br>

<p align="center"><b>判断留痕，到期对账。</b><br><sub>先框架，后判断。</sub></p>

<p align="center"><sub>横幅中的概率与分数为示意。真实记录见 <a href="https://greatbeing.github.io/geointel/track-record.html">预测战绩</a>。</sub></p>
