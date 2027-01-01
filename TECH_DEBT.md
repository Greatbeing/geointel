# 技术债清单（v1 现状）

> 这份清单是 PR #68（`feat/v2-rewrite`）里 `docs/REVIEW.md` 的 v1 评审结论，
> **经我在当前 main 上重新实测后**整理的待办。凡是与旧评审不一致的数字，以本文件为准。
>
> 实测基线（2026-12-15，main `0f0df978`；文件行数于 2026-12-31 render 拆包后复测更新）：
>
> | 项 | 数值 | 测法 |
> |---|---|---|
> | 根目录 `.py` | 54 个 / 17,667 行（另有 `render/` 包 7 文件 3,355 行） | `glob *.py` |
> | 最大单文件 | `render/macro.py` 1,773 行（`render/__init__.py` 411 行，`_build_locked` 65 行纯调度；拆包后顶层函数 102 个，原 87 个） | 行数统计 |
> | 第二大 | `en_site.py` 1,444 / `watch.py` 697 / `decide.py` 679 / `store.py` 666 | 行数统计 |
> | `sys.path.insert` | 9 处 | grep |
> | 静默 `except: pass` | **1 处**（`log.py`，日志模块自身；有测试守卫） | grep |
> | `print()` / `log.*()` 调用 | 114 / 20 | grep |
> | `run-*.sh` / systemd unit | 7 / 14 | 文件计数 |
> | 单元测试 | 1095 个 | `unittest discover`（2027-01-01 复测） |
> | 行覆盖率 | **78.2%**（门禁 70%） | `coverage report`（2027-01-01 复测） |
> | mypy（宽松模式） | **0 错误 / 116 文件** | `mypy .` |
>
> 已在本轮修复：ruff 增加 SIM115（未关闭句柄）、CI 覆盖率门禁、mypy 硬闸门、
> `out/` 不再吞掉测试 fixture。

---

## 2026-12-19 宏观页与首页去重重构

**用户反馈**：区域宏观研究页「内容冗余，重点不突出」；首页与宏观页都有 10+3 区域汇率，高度同质化。

### 评审（实测，不是印象）

| 内容 | 首页 | 宏观页 |
|---|---|---|
| 核心利率 / 汇率 | 1 | 1（`_macro_market_panel` → `dashboard_strip`） |
| 10+3 区域汇率 | 1 | **3**（区域汇率表 + 宏观风险信号表 + 硬数据里的 10+3 区域汇率） |
| 宏观风险信号 | — | 1（同 6 行数字 + 信号列，本期全「—」） |

- 宏观页数字 `18420` 出现 3 次；`区域汇率` 字样 5 次。
- 宏观页开头：长 lede + 4 段「冲击→变量→…」长句挤在一起，无层级。
- 顺带发现 `_macro_risk_panel` 的 `elif m3v >= 6` 永远不可达（`>=4` 先命中）——
  「贬值压力」标签从来出不来。已修。
- `_macro_country_coverage_panel` / `_macro_judgement_cards` / `_macro_settlement` /
  `_evidence_rows` 是早前改版留下的死函数（无调用点，保留未删，有测试引用）。

### 新信息架构：两页各管一件事

- **首页 = 今天发生了什么**：每日简报（今日要点 / 区域动态 / 技术与产业 / 金融与政策 /
  值得跟踪的信号）+ 核心利率/汇率仪表条。
- **宏观页 = 10+3 研究**：本周核心判断 → 传导机制 → 关键读数 → 区域汇率与风险信号 →
  年度指标 → 口径。

区域汇率只在宏观页出现一次；核心利率/汇率只在首页；首页留一句指向链接。

### 改动

1. `market_collect.regional_rows()`：结构化行（value_text / stale / chg），
   `regional_panel()` 复用；`dashboard_strip()` 不再追加 10+3 区域汇率。
2. `render.strip_regional_panel()`：剥掉旧简报 md 里残留的那段（39 份历史
   简报不必重写）；首页与简报页都生效，末尾加一句「→ 区域宏观研究」。
3. `_macro_fx_panel()` 重写：区域汇率 + 风险信号合成**一张表**（信号为最后一列），
   无触发只写「本期 N 个货币均未触发阈值信号」；阈值常量与脚注同源。
4. `_macro_weekly_panel()` 摘录结构化：核心判断 → 带「事实 / 推断」徽标的卡片；
   传导机制 → 冲击 → 变量 → 影响 → 可观察后果 四段链；解析失败自动退回旧渲染。
5. 新增 `_macro_kpi_strip()`：3 个月最大变动 / 触发信号数 / GDP 覆盖。
6. `build_amro()` 去掉 `_macro_market_panel` 与 `_macro_risk_panel`（函数已删）；
   年度指标包进 `<details>` 默认折叠；加 `#fx` 锚点。
7. site_style 新增 `mh-*` 样式（判断卡、四段链、KPI、折叠）。

### 验证

- 本地用服务器真实 `out/` + `market_series` 渲染；Chrome 截图（1280 与 390 宽）。
- 18420：宏观页 3 → **1**；首页 1 → **0**（只剩一句链接）。
- 宏观页文本 4228 → **3412** 字；h2 从 2 个 → 5 个（结构可扫）。
- 测试 688 → **707**（新增 tests/test_macro_redesign.py 19 条；重写 test_risk_panel），
  覆盖率 78.2% → **78.8%**，mypy 119 文件 0 错，ruff 干净，CI 绿。

### 仍待办

- 首页「核心利率 / 汇率」仍是 3 行 markdown 列表（未做成仪表卡）。
- 首页 今日要点/区域动态 仍是 LLM 自由文本，条目间没有去重（同一事件
  可同时出现在「今日要点」「区域动态」「值得跟踪的信号」——本次未动）。
- `collect` timer 在 2026-12-19 出现 16h 未跑（journal 有 `Reloading...`，疑为
  user systemd 被重载后 OnUnitActiveSec 重排）；07:32 UTC 恢复。

---
## 2026-12-16 全面评审

**一句话**：工程已经交付，证据还在路上。管线、测试、发布与备份都已成熟，
但核心承诺「用 Brier 分检验自己的判断」目前只有 **1 个已复盘样本**、**0 条已结算子预测**。

### 六维（评审者判断，依据见右）

| 维度 | 评级 | 关键数 |
|---|---|---|
| 使命与定位 | A | 一句话讲清价值，全站一致 |
| 方法论 | A− | 48/48 概率合计 100；缺预注册/基准 → 今日补 BSS |
| 内容质量 | B | 结构分均值 92.6；接地率 46.6%、132 个无出处数字；23/48 缺「最晚决策点」 |
| 数据基础 | B | 45,602 条 / 85 源 / 24h +2,385；但 74% 备忘记材料来自 Google News 查询源 |
| 工程 | A | 688 测试 / 78.2% 覆盖 / mypy 0 错 / 零依赖 |
| 运维 | B+ | 备份/健康/发布校验齐；备份同盘；3 个油价序列上游停更 |
| 产品触达 | B− | 今日前 feed/sitemap/robots 全部 404 → 今日已补 |

### 关键事实

- 已复盘 1/48（2026-11-11 chips-export-control，brier 0.155，BSS +30.3%，n=1）;
  已结算子预测 0/30；首条子预测 12-17 到期，首个复核日 2027-01-09（24 天后）。
- 30 条子预测来自 6 份备忘（12-13 起才启用）。
- 分析分 n=6，均值 91.2；结构分 min 68 / max 100。
- 25 份带 materials 的备忘 1000 个材料位、去重 428 标题（占库 0.9%）；
  gn-* 占 74%，前二 43%。重复率 1.4%（11-01 起）。
- 触发体检：212 个 · 2 error（numeric-as-count 1、too-short-keyword 1，均为新备忘）。
- 油价 3 序列停在 12-08：直接查 FRED 原始 CSV 同样到 12-08 → 上游滞后，不是采集问题。
- 信源 74/75 正常，csis 失败。
- LLM 7 天 70 次 129,411 tokens 0 失败，平均 16.3s。

### 本轮已交付

1. `feeds.py` + render 钩子：Atom（60 条）· sitemap（423 URL）· robots；每页
   `<link rel="alternate">`。线上 200 验证。README 加订阅入口。
2. `score.uniform_brier(n)` / `brier_skill_score(brier, n)`：校准页显示
   「相对均匀猜测 Brier Skill Score +30.3%」；n<10 时显示样本不足警示。
3. 688 测试、78.2% 覆盖率、mypy 118 文件、CI 绿。

### 后续

P0：12-17 首条子预测结算；2027-01-09 首次复盘演练。
P1：接地率（46.6%）与来源集中度（74% gn-*）。
P2：23/48 缺最晚决策点（提示词对齐）；日期解析口径；render._build_locked 396 行；
store.search 降级标记；备份移异盘。

---
## 2026-12-15 系统研究 #68 的采纳记录

把 #68 当**设计文档**读了一遍（core / collectors / render / release / cli / pipeline /
analysis / api / observability 九个域），逐条判断哪些能搬。原则：**搬能力，不搬结构**；
每一条都先在本仓库实测，不照抄结论。

### 已采纳

| 采纳内容 | 来源 | 实测收益 |
|---|---|---|
| `trigger_lint.py`（195 行纯函数） | `analysis/trigger_lint.py` | 生产 202 个触发器里 **31 个 error**（28 个数值判据被标成 count、2 个过短词、1 个无词），全部是静默失效 |
| `jsonio.dump_json` 原子写 | `core/utils.py::dump_json` | 12 处 JSON 写入改 tmp+replace+fsync，序列化失败不碰旧文件 |
| `extract_json` 尾逗号容错 | `core/utils.py::extract_json` | 模型常写 `{"a":1,}`，现在能救回；非法输入仍返回 None |
| 发布前校验 + 代码分支不用 `-X ours` | `release/publish.py` | 生产实测 411 页 / 315 词条页通过校验；代码冲突不再静默丢改动 |
| `CircuitBreaker` 数据类 / `record_llm_call` / schema 迁移 | `llm/client.py`、`core/store.py` | 上一批已采纳 |

### 实测后**决定不采纳**（附证据）

| 报告建议 | 实测结论 |
|---|---|
| 修「日期解析失败 → 旧闻顶到最前」 | 生产 43,217 条里 `published == fetched` 占 2.3%，**全部来自 `nikkei-asia`**。抓原 feed 发现它是 RSS 1.0，条目只有 `title`/`link`，**根本没有日期字段**。所以 `published = fetched` 是合理回落（采集间隔 2 小时，误差有界），不是 bug。 |
| 修 `check_links` 只扫根目录 | v1 的 `bench.site_state` 用 `os.walk` 递归，**本来就扫子目录**（400 页 0 死链是真的）。报告那条说的是 v2 的实现。 |
| ETag / 条件请求 | 实测 4 个源里 3 个返回 ETag 或 Last-Modified，`nikkei-asia` 两个都没有。收益只是省带宽（`INSERT OR IGNORE` 本来就不会重复入库），不是能力缺口。**降级为待办**。 |
| 增量渲染 manifest | 报告自己实测出「页脚构建时刻进哈希 → 跨分钟重建等于全量」，且只省 I/O 不省 CPU。v1 当前渲染 400 页在秒级，**收益不足**。 |
| `metrics.py` Prometheus 导出 | v1 是 systemd timer 每次起新进程，进程内计数器**永远只有 1 个样本**，导出没有意义。 |
| `Settings` frozen dataclass 全量替换 | 会把 `GEOINTEL_LLM_CIRCUIT_FAILS`(2) 与 v2 的 `..._CIRCUIT_FAILURES`(5) 混成一套，故障时每轮多打 3 次超时。**改名即静默改行为**，不做。 |
| `models.py` / `Store` 类 / asyncio 采集 / 向量检索 | 平铺结构下引入是纯增加复杂度；v1 的 `connect()` 每次新建连接在多线程下天然安全。 |

### 上一轮列的待办：三项已做，一项否决

1. **`verify_translation` 数字校验** ✅ 已做（含按量级比对、汉字数字还原、被拒记空串）
2. **CSP** ✅ 已做（按页面内联脚本 sha256 现算，浏览器实测检索页与 KaTeX 公式页）
3. **内部链接单一真相** ✅ 做了实质部分（`href()` 本就是前缀的单一真相，
   真正的重复是导航列表写了两遍，已收成 `NAV_ITEMS`）
4. ETag 条件请求 ❌ 否决：实测 4 个源里 1 个连 Last-Modified 都没有，
   且 `INSERT OR IGNORE` 本来就不会重复入库——只省带宽，不是能力缺口。

---

## 2026-12-15 告警域体检（#68 在这一域比 v1 弱）

**结论先说**：告警/触发器这一域 **#68 没有可采纳项**。它的 `watch` 是

    items = store.recent(days=3, limit=500)
    alerts = scan_triggers(memos, items)
    for a in alerts: log.warning("trigger_hit", ...)

算完打日志——**不落库、无跨轮去重状态、value 触发器不自己求值**
（数值判据交给 `forecast.settle` 另一条链路）。v1 这边有
`notification_state`（新进活跃才推送）、`eval_value_trigger`（含 no-data/stale/manual
四态）、`verify_hits` 的 LLM 复核且失败降级为规则口径。**v1 领先，不需要搬。**

### 已修：方向词只配了一半（真实静默失效）

`infer_series` 靠方向词决定 `>=` / `<=`。实测两个表**不对称**：
`DOWN_WORDS` 有「跌破」，`UP_WORDS` 却没有「升破」。于是
「美元/日元升破 165.0」判不出方向 → 函数原样返回 → 永远停在「需人工读数」，
页面上看不出任何错。

114 条数值判据触发器的描述统计：`≥` 36 次、**「升破」19 次（第二高频，缺失）**、
`跌破` 13、`突破` 11、`站上` 6、`回落` 3（缺失）、裸 `>` / `<` 各 2（缺失）。

补齐后 7 个方向用例全部正确绑定。守卫测试断言「破字族必须两向都有词」。

### 已修：28 条「数值判据却标成 count」的触发器

`fix_numeric_triggers.py`（默认 dry-run，`--apply` 先整目录备份）。

**第一版是错的，已回滚**——它只翻 `type`，一上线就产出 4 条假告警：

    美元/日元升破 165.0        → 观测值 161.33（USDJPY >= 3）  ← 3 是文章条数
    10年期美债突破 5.00%       → 观测值 4.88（DGS10 >= 3）
    联邦基金利率上限 4.0% 以下  → 4.14 >= 4 → 触发             ← 方向反了

根因：**count 型的 `threshold` 是文章条数，价位只写在描述文字里**。直接翻转类型，
`eval_value_trigger` 就拿行情值去比条数阈值。这条教训值得记住：
「把判定方式从 A 改成 B」时，B 所需的输入可能根本不在数据里。

重做后三步缺一不可：① 从描述解析价位（`bp`/`日`/`条` 不是价位，`2s10s` 里的数字
不是价位）② 方向与序列（备忘录显式字段优先）③ **转换后立刻 fired 或 stale 一律不转**
（历史触发器不该在迁移当天就报警——要么价位解析错、要么条件早已成立，都该人看一眼）。

结果：27 条改动，7 条自动绑定（USDJPY≥165 / USDCNY≤6.6 / DFF≤3.64 / DTWEXBGS≤120 /
DGS10≥5 等），19 条转人工读数，1 条保留 count（数值是事件规模），1 条被守卫拦下。
活跃集 value 触发器 18 → 27，有序列 18 → 23，`fired` 仍是 3（无新假告警），
存档 `trigger_lint` **31 error → 1 error**。

**剩下 1 条需要人决定**：`2026-12-12-ifi-rates-fx-90d:t1`
「美联储降息 25bp，基准利率下限 ≥ 4.14%」——当前 DFF 正好 4.14，条件已成立，
作为前瞻触发器没有意义。是改成别的价位、还是标注退役，属判断而非机械修复。

### 记录：告警推送是关着的

`run-watch.sh` 调 `watch.py` 时**没有传 `--send`**，服务器也没配
`GEOINTEL_ALERT_WEBHOOK`。所以实时推送这条路是关的，告警只落在
`out/alerts/<日期>.md` 并渲染到 `alerts.html`——读者要主动去看站点。
这是**配置缺口不是代码 bug**（`--send` 无 webhook 时会返回 rc=2 提示），
要开推送只需配一个 webhook 并在脚本里加 `--send`。

---
## 2026-12-15 到期复盘：提醒与建议

**先纠正一个前提**：提醒与建议**不是从零做的**——`review_draft.py` 早就存在，
`run-digest.sh` 每天调 `--ahead 3 --send`，周报里也有 due/upcoming 列表。
真正的问题是它**从未在真实到期数据上跑出过一份草稿**，而且**建议没有出现在站面上**。

### 缺的三块（已补）

1. **站面没有入口**。草稿只落在 `out/reviews/*.md`（给人看的 markdown），
   站面要显示就得解析 markdown。现在同目录写 sidecar JSON（建议情景、置信度、
   理由、已解析成可点开条目的引用材料、窗口覆盖），战绩页据此渲染
   「到期待复盘」区块，首页加「待复盘 N 份」提醒卡。
   **这条最关键**：这台部署没配 webhook，飞书推送那条路是关的，
   提醒不落在站面上就等于不存在。

2. **失败无人知**。`run-digest.sh` 里 `review_draft.py` 的退出码没人管。
   现在记进 health（实测：记 rc=1 后 `health.py check` 立刻报
   「任务 review 最近一次失败（退出码 1）」）。

3. **「证据不足」与「数据还没到」混在一起**。第一次演练我用
   `--date 2027-02-01`，材料只到 2026-12-15，模型一律答 unclear——那是**正确**
   回答（窗口没覆盖），但人看到 unclear 会以为「没有证据支持任何情景」。
   现在 `window_coverage()` 算材料最新一天与复核日的差距，窗口不完整时
   草稿顶部与站面都显式警示。

### 验证

- 真实备忘 + 真实 LLM 草稿的站面集成检查：6 项断言全过
  （建议标签、确认命令、3 条引用链接、情景概率、窗口警示、「不计分」声明）
- 生产当前状态：战绩页显示「当前没有已过复核日的备忘录；最近一份将在
  2027 年 1 月 9 日 到期」，首页不出现提醒卡（没有到期项，行为正确）
- 记分卡新增「待复盘已有自动建议 0 / 46」

**功能首次真正生效是 2027-01-09**（最早复核日），由每日 digest 任务自动生成草稿。
在那之前它只能靠单元测试与集成检查保证正确——这是日程决定的，不是实现问题。

---

## 2026-12-15 顺带修掉：行情新鲜度的 5 条常态假警报

生产 `health.py check` 长期挂着 5 条 PROBLEM：`DE10Y` / `JP10Y` / `COPPER`
停更 53 个工作日、`UNRATE` 32 个、`TP10` 7 个。

全都不是故障：前四个是**月频序列**（`freq=M`），FRED 月频数据本就滞后约两个月；
`TP10` 是**周频**（`freq=W`）。而 `check_market` 对所有序列一律用日频的
5 个工作日上限，只给 3 个序列硬编码了例外。

假警报会淹没真警报——那比没有警报更糟。改成按声明频率给上限
（`M→70`、`W→15`、日频→5，显式 override 与频率默认取较大者）。
修后 `health: ok`，5 条全部转为「已恢复」。

---
## 2026-12-15 审计后的执行优化（第 2 轮）

### 先纠正我自己的错判

上一轮我说「Brier 除以情景数 n 有问题」——**这是错的**。复算后
`(1/n)Σ(pᵢ-oᵢ)²` 是标准的多分类 Brier（n=2 退化为二分类 `(p-o)²`，
量程 [0,1]，均匀分布期望 `(1-1/n)/n` 与理论逐位吻合）。brier 公式不动。

真正的 bug 在**校准分换算**：`100*(1-brier/2)` 里的 `/2` 来自二分类上界 2，
套到已归一化的 brier 上，下限卡死在 50 分：

| 情形 | brier | 修前校准分 | 修后 |
|---|---|---|---|
| 二分类完全押错 | 1.000 | **50.0** | 0.0 |
| 5 情景均匀分布（无信息） | 0.160 | **92.0** | 84.0 |
| 主情景 45% 命中 | 0.155 | 92.2 | 84.5 |

「校准 92 分」既可能是几乎全错也可能是近乎完美——数字失去解释力。
改为 `100*(1-brier)`，并让 `review.py` **从 brier 现算**而不是读台账里存下的
旧口径字段，于是**历史数据零迁移**、站上立刻一致。

### 已修（全部实测）

| 项 | 证据 / 验证 |
|---|---|
| 校准分下限卡在 50 | 修后二分类押错 = 0 分；线上 `平均校准度` 92.2 → **84.5** |
| `macro_collect` / `market_collect` 无界 `read()` | 加 8MB 上限（上游被劫持返回 GB 级响应会打爆进程） |
| `publish.sh` 整块 `cp -a out` | **实测已泄露**：`out/translations.json.bak-*`（93KB，我自己建的备份）进了公开 artifacts 分支。改白名单复制 + 白名单外大声报出；已从 artifacts 清除 |
| `run-collect.sh` 的 watch 失败不留痕 | 改 tee + `PIPESTATUS`，补 `health.py record watch` |
| `run-decide.sh` 单题分支无 health | 补齐，与 `--questions` 分支一致 |
| `logs/*.out` 无限增长 | 云机无 logrotate；每次发布把 >2MB 的日志截到 2MB。必须 `cat >` 同 inode（`mv` 会让正在写的进程继续写旧 inode） |
| `data/` 与 `out/decisions` 零备份 | 新增 `backup.py` + 挂到每日采集：62MB 库 → **21.2MB gzip，2 秒**；解压后 43,797 条 items / 1,153 条行情；幂等 |

### 备份的诚实边界

默认 `GEOINTEL_BACKUP_DIR=data/backups` **与仓库同盘**，只能防误删/损坏，
**防不了盘坏**——运行时明确打印这句提示，不假装安全。要防盘坏需指向另一块盘
或外部存储。当前库快照保留 7 份、状态包 14 份（约 150MB + 7MB）。

### 仍未做（按价值排序）

1. **7 处日期解析口径**（`score._parse_date` / `forecast._date` /
   `ledger_view._d` / `decide._parse_memo_date` / `render.cn_date` /
   `weekly_summary._parse_date` / `macro_weekly_report._parse_published`）。
   有的按 UTC、有的按本地时区，日界附近会差一天。风险高于前两项，动之前
   要先写清「哪个函数该用哪个时区」。
2. ~~**`render._build_locked()` 396 行**，I/O 与计算混在一处（已拆出 4 个纯底座，这是第二层）。~~
   ✅ 2026-12-31 已随 render 拆包解决（`_build_locked` 现为 65 行纯调度，见下方 P0）。
3. `store.search` 的 `except sqlite3.OperationalError: got = []` 已改记日志，
   但语义仍是「降级为兜底材料」——更好的做法是带 `degraded` 标记落进 memo。

### 已关闭

- ~~`store.py` 11 个函数无 `try/finally`~~ ✅ 2026-12-15 全部包裹，
  `tests/test_store_conn.py` 用 AST 断言 + 真实异常路径验证连接被关闭。
- ~~URL 规范化两份实现~~ ✅ 2026-12-15 收敛到 `urlnorm.py`，
  差异（空 path）做成显式参数，`tests/test_urlnorm.py` 把两份旧实现逐字冻结做差分；
  生产库 5000 条抽样重算 `sha1(canonical(link))` **全部一致**，条目 id 未变。
  顺带纠正一处误判：`urlsplit` 本身就小写 scheme，原先以为的「scheme 大小写差异」
  是假的，那个参数已删。

---
## P0 — 可维护性：`render.py` 是上帝文件（**已拆包**，2026-12-31）

**原状**：2,240 行，内含 CSS 字符串、Markdown 解析器、12 个页面构建器、
透镜过滤、引用本地化、告警清洗。改任何一页都要通读全文件。

**2026-12-15 已做**：抽出 4 个纯底座（依赖方向单向、无环）——
`site_paths.py` 15 行（BASE/href）、`site_style.py` 372 行（CSS）、
`md.py` 197 行（markdown）、`site_shell.py` 129 行（品牌/导航/page）。
`render.py` 2,554 → **1,912 行**（2026-12-15）；**2026-12-30 复测：3,085 行、87 个顶层函数，
`build()` 3 行壳 + `_build_locked` 396 行（最大函数）**。

**等价性验证（2026-12-15）**：重构前拍 323 个产物文件的快照，重构后重渲染逐字节比对——
9 个页面不同，定位后确认只有页脚构建时刻（`02:38` vs `02:40 UTC`）；
归一化时间戳后 **323 文件 0 差异**。

**2026-12-31 拆包（步骤 1–8，提交 `3882eaa57`..`c58ab47f2`）**：
`render.py` → `render/` 包，共 7 文件 3,355 行——

| 文件 | 行数 | 内容 |
|---|---|---|
| `render/__init__.py` | 411 | 门面：再导出全部原 `render.xxx` API；`HERE/OUT/SITE`、`_lv`/`_score`、建站锁、`build()` + `_build_locked`（65 行，按页依次调度的编排壳） |
| `render/common.py` | 277 | 共享工具：路径/写文件/JSON、评分行、引用本地化、方法学页 |
| `render/track_record.py` | 286 | 战绩页、校准页 |
| `render/macro.py` | 1,773 | 宏观研究页（10+3 区域、汇率、指标、周报/季报、图表） |
| `render/digest.py` | 371 | 简报/告警清洗与页面、首页 |
| `render/decisions.py` | 218 | 决策备忘页与材料节 |
| `render/__main__.py` | 19 | 包 CLI 入口（`python3 -m render`） |

- **兼容性**：拆前 `render.*` 顶层名字 148 个（`dir(render)` 实测），保留 141 个；另 7 个不再泄露：`date/html/json/math/sys` 等 stdlib 偶然导入与 `_k/_v` 循环变量，仓库内无引用。`HERE/OUT/SITE/_lv/_score` 仍定义在 `__init__.py`，子模块经 `common.pkg()` 惰性取包属性，`mock.patch.object(render, "SITE" / "OUT" / ...)` 照常生效。
- **依赖无环**：`common`（叶）← `track_record` / `macro`；`common`+`macro` ← `digest`；`common`+`digest` ← `decisions`；`__init__` 汇总再导出。无导入期循环。`md.py` 留在根目录（共享叶子，不反向 import render；`render.md2html is md.md2html`）。
- **等价性 / 验证**：每步全量测试（最终 **1,017 tests OK / 8 skipped**，拆前基线 1,016）、`ruff check` 0、`mypy .` 154 文件 0 错误；覆盖率 **74.9%**（拆前 74.8%，门禁 70%）；依赖方向与 API 面用 AST 对比原 `render/__init__.py`。
- **入口变化**：`python3 render.py` → `python3 -m render`（`run-*.sh`、README、`publish.sh` 提示同步）。

**剩余**：`render/macro.py` 1,773 行仍是最大单文件（原宏观段整体迁入，未再细分）；
`_build_locked()` 已瘦身为 65 行纯调度。后续若再拆 `macro.py`（图表/周报/季报），
仍需重跑逐字节 diff。

**经验**：2026-12-15 曾判断「不建议改成 `render/` 包 + `__init__` 再导出——
`#68` 自己就因此产生了 `__init__ ↔ builder` 的语义环」——这次用惰性 `common.pkg()`
取包属性避开了导入期环，`__init__` 不在导入时反向依赖 builder；monkeypatch
兼容性靠「状态留在 `__init__`、子模块运行期读包属性」保证。

---

## P0 — 无包结构、无统一入口

**证据**：31 个 `.py` 平铺在仓库根；9 处 `sys.path.insert`；无 `pyproject.toml`、
无 `__init__.py` 契约。7 个 `run-*.sh` + 14 个 systemd unit 手工拼装——
加一个新任务要同时改 shell、service、timer、安装脚本四处。

**影响**：新人上手成本高；重命名一个模块要全局搜 `sys.path.insert`。

**建议**：先做最小化——`pyproject.toml` 声明包 + `geointel` 单命令入口
（`geointel run collect|digest|decide|watch|render`），shell 脚本退化为薄封装。

**2026-12-15 已做其中真正有价值的一小块**：退出码变成契约。
`render.py` 原来 `print(build())` 永远 exit 0，而死链只有 `bench.py` 看得见；
现在 `check_links()` 是 render 与 bench 共用的唯一实现，有死链 → exit 3，
三个调度脚本接 `health.py record render`（宏观两个脚本 rc=3 不中止发布，
只记 health——死链是要修的质量问题，不是拒绝发布刚生成报告的理由）。

**仍不做**：包结构 + `pyproject.toml` + `console_scripts`。它会打破本仓库
「零安装、git pull 即跑」的现状，且要改 7 个 systemd unit 的 `ExecStart`；
而 CI 与 578 个测试已经用 `python3 xxx.py` 跑通。收益不抵代价。
不必一次改成 53 个模块。

---

## P1 — 可观测性：`print` 未迁移（已建日志层，迁移进行中）

**已做**：新增 `log.py`（零依赖、`run_id`、plain/JSON、**只写 stderr**），
当前 20 处调用点接入；9 处静默 `except: pass` 全部改为分级日志。

**剩余**：114 处 `print()` 仍在。注意这里不能无脑替换——CLI 的 stdout 是
「命令结果」而不是日志（`collect.py` 的失败汇总块、`deliver.py` 的 memo 正文
都被调用方与测试按格式解析）。所以迁移是逐点判断：**结果输出留 stdout，
进度/诊断走 `log`**。

**建议**：按脚本分批迁移，先做 `collect`/`digest`/`decide`/`watch` 四个高频任务；
每批都要有测试证明 stdout 结果格式未变。

---

## P1 — LLM 调用：熔断、预算、成本追踪均已完成

**已做**（`llm.py`）：
- 熔断：复用 PR #68 `llm/client.py` 的 `CircuitBreaker` 数据类（时钟改为可注入），
  连续失败 `CIRCUIT_FAILS`（默认 2）次后冷却 `CIRCUIT_COOLDOWN`（默认 300s），
  半开放行一次；错误信息带 `retry_after`。
- 总预算：一次 `chat()` 跨所有候选模型最多 `TOTAL_BUDGET`（默认 600s）——
  原来最坏是 5 模型 × 2 次 × 420s = 4200s。
- 有效超时收敛到「剩余预算」，避免最后一次请求超支。
- 模型间抖动退避；每个失败点带 `model/budget/timeout/elapsed/error` 结构化日志。
- **token 记账**：复用 PR #68 的 `_ledger` 思路，成功与失败都写 `llm_calls`
  （provider/model/prompt_tokens/completion_tokens/latency/ok/error）。
  查询：`python3 llm.py --days 7`，或看 `bench.py` 记分卡的「LLM」两行。
- 每日 token 预算闸门 `GEOINTEL_LLM_DAILY_TOKENS`（0=不限）。
- 全部可用 `GEOINTEL_LLM_*` 环境变量调整，默认值零配置可用。

- **结构化输出修复重试**：复用 PR #68 `complete_json` 的回灌思路，
  `llm.chat_json(check=...)` 把校验原因作为追加消息让模型只改 JSON，
  最多 2 次；失败才抛 `StructuredOutputError`。`decide.py` 原来「从头重问 +
  预算 32k→64k」的做法已删除——既贵又没告诉模型错在哪。
  附带：`extract_json_block` 用括号深度扫描取代贪婪正则（输出含多个对象时
  旧正则会整体解析失败）。
- **死信队列**：修复重试用尽时写 `dead_letters`（原始输出 + 原因留证），
  `python3 llm.py --days N` 会显示条数。表不再空转。

- **知识库批处理**：`kb_enrich.py` / `kb_plain.py` 已接 `chat_json`。
  原来 JSON 解析失败就丢弃该词条（一次完整调用白花且无线索），现在校验原因
  回灌让模型改一次；仍不行才跳过（词条可重跑，失败语义不变）。
  顺带把这两个原本零测试覆盖的模块补上 14 条用例——覆盖率 74.6% → 76.4%。

**顺带加固**：`GEOINTEL_LLM_OFFLINE=1` 时 `_post` 直接报错，CI 已开启。
此前有 3 个测试实际在真连网关（本机有网关所以侥幸过），一旦网关不可用
会按「5 模型 × 420s」挂到 70 分钟；现在一秒内失败并指出位置。

---

## ~~P1 — 数据库无迁移机制~~ ✅ 已关闭

**已做**：复用 PR #68 `core/store.py` 的机制——`PRAGMA user_version` 记版本号，
`SCHEMA_VERSION = 2`，`connect()` 每次读版本、落后就补建 `SCHEMA_V2`
（`llm_calls` / `source_watermarks` / `dead_letters`）。全部 `CREATE ... IF NOT EXISTS`，
幂等、可重复执行，老库原地升级不丢数据。

**验证**：`tests/test_llm_ledger.py::MigrationTest` 两条——新库升到 v2；
真实 v1 老库（`user_version=0`）升级后原有 `items` 行仍在。

---

## P1 — 采集无增量、无条件请求

**证据**：`ETag` 0 处；`market_collect.py` 每次拉 35 天全量；`render/` 每次全量重建。

**影响**：信源从 30 增到 300 时采集时间线性爆炸；CI 里渲染是分钟级。

**已有基础**：`SCHEMA_V2` 已经建好 `source_watermarks`（`etag` / `last_fetched` /
`consecutive_failures`），只差采集端读写它——下一批做，不用再动 schema。

**建议**：行情源加 ETag/`If-Modified-Since`；渲染做「输入指纹 → 只重建变化的页面」。

---

## P2 — 前端无安全响应头

**证据**：`Content-Security-Policy` 0 处，`javascript:` 链接拦截 0 处。

**澄清**：旧评审曾说 v1 的 `md2html` 转义不完整存在 XSS，**这条是错的**——
`md2html` 先 `html.escape` 全文再回填受控标签，`<script>`/`onerror=` 都被中和。
真正缺的是 CSP 和 `javascript:` 协议拦截。

**建议**：页面 `<head>` 加 `<meta http-equiv="Content-Security-Policy">`；
Markdown 链接只放行 `http/https/mailto`。

---

## P2 — 无 API、无导出、无订阅

**证据**：只有静态站。无 REST/GraphQL，无 RSS/Atom 输出，无 CSV/JSON 导出。

**影响**：对 AMRO 这类机构场景，「让别人的系统能取数」是加分项。

**建议**：静态站也能给数据——生成 `api/v1/*.json`（items/memos/forecasts/kb）
到 `docs/`，GitHub Pages 直接可读，零运维成本。这比起一个 FastAPI 服务更适合本项目。

---

## P2 — 缺少「v1↔v2 差分」这类回归工具

**背景**：PR #68 的 `tools/diff_v1_v2.py` 我实跑过，对当前 main
（比它分支基点新 51 个提交）仍然 **62 项等价 + 4 项改进 + 0 回归**。
这是很扎实的验证手段。

**建议**：把这种「同输入 → 逐字段对比输出」的差分思路搬进 v1，
用于 render 拆分时的行为钉死。不必搬整个 v2。

---

## 本轮已关闭

- ✅ ruff 增加 `SIM115`：`open()` 必须用 `with`（Linux 的 GC 会把未关闭句柄
  变成 `-W error::ResourceWarning` 下的测试失败）
- ✅ 修掉 9 处未关闭文件（`render.py` 2 处 + 测试 7 处）
- ✅ CI 增加覆盖率门禁 70%（实测 74%）
- ✅ CI 增加 mypy 硬闸门（宽松模式，实测 0 错误）
- ✅ `.gitignore` 的 `out/` 不再吞掉 `tests/fixtures/sitegen/out/`
- ✅ `test_page_scope.py` 补上 `out/decisions` 缺失时的跳过保护
- ✅ **P1 可观测性**：新增 `log.py`（零依赖、run_id、plain/JSON、写 stderr 不污染
  CLI stdout），静默 `except: pass` 全部改为分级日志——`decide.py` 的轮转状态
  写失败升为 `error`（静默失败会导致重复/漏发），`market_collect.py` 的汇率解析
  失败升为 `warn`（该币种会静默消失），其余为预期降级，记 `debug`。

  **一次自我纠错**：第一次声称「静默 except 已归零」是错的——当时的扫描模式
  `except[^:]*:\s*$` 漏掉了行尾带 `# noqa` 注释的写法，实际还剩 6 处
  （`decide` 分析分、`kb` 参考层、`render` 战绩页 2 处、`translate` 缓存写）。
  已全部补上，并加了 `tests/test_no_silent_except.py` 守卫：除 `log.py` 外
  出现 `except ...: pass` 直接测试失败。**扫描模式比问题窄**这类错误，
  靠人工复查会反复发生，所以固化成测试。
- ✅ **P1 LLM 熔断**：连续失败 N 次熔断 + 冷却后半开放行；单次 `chat()` 跨模型
  总预算 600s（原最坏 5 模型 × 420s = 4200s）；单次请求超时收敛到剩余预算；
  模型间加抖动退避。全部可用环境变量调整（`GEOINTEL_LLM_*`）。

## 2026-12-22：周度宏观报告升级为「可结算的研究」

用户判定原周报「不算真正的研究报告」，要求超越 AMRO REO / IMF REO 这类旗舰报告。
实测差距与处置：

| 旗舰报告有 | 旧周报 | 处置 |
|---|---|---|
| 市场定价层（利率/汇率/风险溢价） | 零——证据包只有新闻标题 + 世行年度指标 | 新增 `macro_market.py`，29 条 M# 证据（利率 bp、汇率 %、月频同比），并确定性生成《本周市场快照》表 |
| 可被证伪的中心判断 | 无，只有新闻复述 | 记分卡 J1..J4：判断 / 概率 / 期限 / 证伪阈值 / 结算命题 / 证据 |
| 情景概率 | 明确写「不凭空给概率」 | 三情景概率表（合计 100%） |
| 证伪条件与监测映射 | 有标题无编号 | 每条监测清单标注对应 J 编号 |
| 判断可复盘 | 无 | `macro_journal.py`：解析 → 自动结算 → Brier → 校准回流 |

**新增的可观测性**：判断卡信息量体检（`macro_journal.verdict`）。实测第一版记分卡
4 条命题**在当前读数下全部已成立**、比较方向全是 `>=`——等于只押「现状延续」，
几乎不含新信息。已把该体检做成：页面标注（`mh-jwarn`）+ 下一期 prompt 反馈
（要求至少一条押「变化」、阈值设在当前读数之外、方向不能全同）。
重新生成后：方向 3 条 `<=` / 1 条 `>=`，阈值全部外置（DTWEXBGS 125.9→126.5、
USDJPY 161.7→160.0、USDCNY 6.70→6.75），2/4 当前成立。

**事件型结算（2026-12-22 补）**：`macro_events.py` 让政策动作判断也能结算
（`event:BOJ_HIKE@2027-01-20`），覆盖 BOJ/Fed/PBOC/ECB 加息降息、美国核心 CPI、
中国 GDP、中美关税、台海等 10 类事件。四轮真实数据迭代，每轮都修掉一类错判：

| 迭代 | 发现的问题（真实新闻实测） | 处置 |
|---|---|---|
| 1 | 关键词共现：`Fed`+`cuts` 命中「Fed rate cuts in 2027 may be under-priced」（评论）、「Fed expected to raise」（预期）、「Trump demands rate cut」（诉求） | 加 `is_assertion()` 排除预期/诉求/评论语气（中英双语词表） |
| 2 | `Fed` 子串命中 `Federal`/`Fed's` | ASCII 关键词加词边界（含撇号） |
| 3 | 窗口 `limit=1500` 只覆盖最近 3 天，12-18 的加息新闻被整段截掉，事件被误判「未发生」 | 上限提到 60000，`store.between` 截断时 `log.warn` 留痕 |
| 4 | `PBOC lowers USD/CNY reference rate`（汇率中间价）被当成降息 | pattern 收紧到 policy rate/LPR/RRR |
| 5 | 判断写「不降息」、命题写 `event:FED_CUT`——命题成立时判断反而被证伪，**反向计分** | `polarity_issues()` 极性校验，接进质检重试 + 页面告警 |

最终结论：**关键词/正则方案在政策事件上只能做到「严格句式直接断言」这一档**，
覆盖不到的返回 `unresolvable` 而不是猜。宁可少结算，也不给错的战绩。

**仍未解决的限制**（诚实记录）：
- 事件结算依赖标题句式，措辞不典型（如「BOJ lifts benchmark to 1.5%」）会漏判为
  「未发生」——这是假阴性，比假阳性安全，但会低估命中率。要根治需上 LLM 判定或
  结构化事件源（央行日历 + 决议原文），成本与延迟都会上升。
- 周报的年度指标（D#）来自 World Bank，最新观测年 2025、部分 2019，
  与周内判断存在时间尺度错配；已在「数据口径与限制」逐条声明，但未消除。
- 样本量：J 判断 2027-01-20 才首批到期，Brier 校准至少要 3 期（约 3 周）才有意义。

## 2026-12-22（续）：季度深度研究报告

用户判定周报「周期太短、深度有限」，要求撰写季度深度研究。关键认识：**这不是把周报
写长，而是换问题**——周报答「这周发生了什么、什么会让判断错」，季报答「这个区域的
周期走到哪、结构性约束在哪、政策空间还有多少」。

`quarterly_report.py` 产出 8 章、62,429 字（周报约 3 万字），证据包 194 条
（E# 90 / D# 75 / M# 29），实测全部被正文引用。差异：

| 维度 | 周报 | 季报 |
|---|---|---|
| 时间尺度 | 7 天窗口 | 季度；市场取季度均值/季末/季内变动 |
| 年度数据用法 | 只作背景 | 近五年序列，看趋势与转折 |
| 结构 | 6 节 | 8 章：执行摘要/周期定位/逐经济体/专题/风险矩阵/季度判断/政策建议/方法论 |
| 判断 | J1..J4，1 个月 | Q1..Q5，1–2 个季度（含事件型命题） |

**生成过程中修掉的四个真错**（每个都是「看起来在跑、其实结果是错的」）：

1. **越界编号**：证据包 2 万字、编号到 M29，模型编出 M45。→ 证据包末尾显式列出
   可用区间（「E1 到 E90…没有更大的编号」），比开头说一句「只用提供的编号」有效。
2. **裸编号被当成没引用**：15,676 字的合格报告把引用全写成 `D32；`（无方括号），
   被判「没有任何证据引用」整份丢弃。→ `normalize_citations()` 归一化后再校验；
   判定标准是「有没有引用、引用对不对」，不是「方括号规不规范」。
3. **事件名不存在**：模型用了 `event:FED_HOLD`，目录里没有。→ 补 FED_HOLD / PBOC_HOLD。
4. **导航死链**：导航加了「季度研究 → /quarterly.html」但页面没生成，503 死链
   503 处。→ 生成独立页 + 加测试钉住「导航里的 URL 必须有对应页面」；
   `out/quarterly` 漏在 publish 白名单外，一并补上。

**仍未解决**：
- 季报生成耗时 10–15 分钟（长文 + 3 次质检重试），不适合放进高频 timer；
  当前手动触发，若要自动化需单独的 systemd timer + 更长的 TimeoutStartSec。
- 季度 GDP 等真正的高频季度数据没有接入（世行只有年度），「区域 2026Q4 GDP」仍是
  证据空白——报告里已如实写「证据不足」，但要填上需接 IMF IFS / 各国统计局。

## 2026-12-22（再改）：季报改为 AREO 旗舰格式，并入区域宏观研究页

用户两次纠正：(1) 季报属于区域宏观研究的内容，不该单独建导航页；(2) 应按专业报告
格式与适合阅读的方式呈现。我去核对了 AMRO《AREO 2025》第 1 章的实际结构再改。

**格式差距（此前是「论文式 8 节」，不是「旗舰报告式」）**：

| AREO 实际结构 | 我此前 | 现在 |
|---|---|---|
| Highlights：章首 5–6 条圆点要点，结论先行 | 无 | ✅ 6 条，带数字与引用 |
| I./II./III. 罗马数字 + 描述性副标题 | 「执行摘要」这类功能名 | ✅ 「I. 区域经济形势：外部条件收紧下的分层放缓」 |
| Figure N.M 带编号/副标题/单位/Source/Note | 无图表体系 | 表格为主（见下方限制） |
| Appendix：逐经济体 × 指标 × 年份 | 无 | ✅ 14 经济体 × 4 指标 × 4 年，无观测记 — |
| Box 专题框 | 「专题分析」章节 | ✅ IV. 专题章（暂未做成独立 Box 样式） |

**并入而非独立**：删掉「季度研究」导航项与 `/quarterly.html` 入口页；季报正文直接
嵌入 `/macro.html` 的 `#quarterly` 段，带封面（刊头/期次/元信息/目录）与可跳转锚点。
`/quarterly/<date>.html` 仍生成，仅作打印与分享用，不再作为导航入口。

**这一轮修掉的三个渲染 bug**（都是「看着对、其实错」）：
1. 目录编号全部显示 `01` —— `.ql-toc li` 继承了 `.body ol>li` 的 `counter-increment`，
   没有自己的计数器。改用独立 `ql-toc-num` counter。
2. 独立页标题与元信息重复渲染两次 —— `page()` 已渲染 masthead，正文 H1 与头部引用块
   又出现一遍。加 `_strip_report_head()`。
3. 本地验证时把旧版 8 节报告当新版 —— 本地 `out/` 与云机不同步，差点误判格式已生效。

**仍未解决**：
- 没有真正的图表（Figure）。AREO 的正文是「图为主、文字解读」，我做的是「表格 + 文字」。
  要做需要生成 SVG 折线/柱状图（无外部依赖手写 SVG），工作量不小，价值也最高。
- Box 专题框未做成独立的视觉块，目前是 IV 章。
- 季度 GDP 等高频季度数据仍未接入（世行只有年度）。

## 2026-12-22（重设计）：宏观页信息架构 + 手写 SVG 图表 + 季报文章化

用户判定：宏观页太乱、不清晰，周报和季报占用了主版面；要求「高级审美和视觉享受」，
季报要成为「有分析、有观点、有论证、有洞察、有绝对价值的文章，图文并茂」。

### 根因：不是排版，是没有取舍
宏观页 124,913 字符、18 个二级标题，周报全文与季报全文同时铺在同一页。
读者看不到「哪个是本期要点」。改的是信息架构，不是 CSS。

### 做了什么
1. **信息架构**（render.py）：定调（论点+三数）→ 判断台账（含生命线图）→ 图证 →
   深读入口 → 汇率 → 口径。周报/季报正文移到各自独立页，本页只留摘要卡与链接。
   124,913 → 58,601 字符；18 → 2 个 H2。
2. **charts.py**（新）：手写内联 SVG，零依赖零外部请求（CSP 是 default-src none）。
   hbar 横向条形 / lollipop 点线（正负分布）/ scatter 散点（双维脆弱性）/
   judgment_life 判断生命线（阈值线+当前点+概率条同框，本页标志性图形）。
   每图带编号/副标题/单位/Source/Note，对齐 AREO 的 Figure 规范。
3. **品味简报**（design/macro-page-brief.md）：按 Aesthetics-OS 门槛一写——目的、
   受众、参考（AREO/WEO/BIS）、喜欢的机制、拒绝的机制、审美命题、标志性动作、非目标。
4. **季报文章化**（quarterly_report.py 提示词重写）：从「八章结构化罗列」改成
   「围绕一个可被反驳的核心判断展开的文章」。四条硬标准：一个论点不是一串观察 /
   论证要能被打断 / 洞察来自反差 / 具体压倒抽象。章节标题写成有观点的短句。
5. **图表标记** `[[FIG:growth|inflation|buffer|judgment]]`：正文中按需插入，
   程序渲染为真实 SVG 图；与宏观页共用 _figure_library()。

### 这一轮修掉的 bug（都是「看着对、其实错」）
- 直接插 SVG 会被 md2html 的 html.escape 转义成文本 → 改占位符
- 占位符列表传了副本（list(keep)）导致永不还原 → 就地写入
- FIG_MARK_RE 的 `\s*` 吃掉标记前后空行，占位符与相邻段落合并且被
  「连续多行 → <ul class="items">」规则吞成 <li>，图上多了个「–」→ 用 [ \t]*
- 本地产出与线上不同步，两次 publish 跑在 render 之前，线上还是旧页 → 重发
- CI 无 out/macro/indicators.json，图表库为空导致两个测试失败 → mock 注入

### 仍未解决
- 没有折线图/时间序列图（只有条形/点线/散点/判断线）。要画趋势需要历史序列
  多点对齐，charts.py 还没有 line()。
- 季报正文是模型写的长文，图的位置由模型决定（标记），不是排好的版式。
- 审美验收：技术通过（渲染无溢出/无重叠/三页 200），审美仍属「暂定」，
  需用户确认方向。

## 2026-12-22（晚）：图表配色 + 全面审计

### 图表色彩
此前四张图只有墨色 + 一个 accent。新增 `--c1..--c6` 六个变量（浅/深色各一套），
按语义着色，并在图下加图例：
- 增长：青 ≥6 / 蓝 4–6 / 赭 2–4 / 橄榄 0–2 / 红 负
- 通胀：红 ≥5 / 赭 2–5 / 青 0–2 / 蓝 <0（通缩）
- 散点：红 双弱 / 赭 一维弱 / 青 双强
- 判断生命线：阈值红、当前读数蓝

### 审计（audit_site.py，只读，云机 docs/）
503 页 · 21.44 MB · 死链 0 · 孤立页 0 · 旧文案 0。

修掉的真问题：
1. 宏观页 KPI 还写「8 章 · 逐经济体」——季报改文章后已不是 8 章 → 「季度 · 逐经济体」
2. 首页「历史简报」只列 digest_entries[1:31]：第 31 条以后 + 今日共 13 个孤立页 → 列全部，标题改「简报归档」
3. 检索页缺 meta description → 补
4. 老周报无加粗标题时回退 `joined[:28]` 硬切词（「金融条件被 / 动收紧」）→ 按标点切分句
5. 审计脚本两个误报：href 扫描没剥 <script>（检索页 JS 的 '+esc(e.u)+' 被当死链）；
   `.replace("index.html","")` 把 t-macro-gini-index.html 截成脏键误报 kb 孤立页

审计发现、未修（记录）：
- `docs/en/index.html` 是旧版英文落地页（4.9KB，非 render 生成，无 meta description）——EN 开关指向它
- trigger_lint 2 个错误（旧决策备忘）：`2026-12-12-ifi-rates-fx-90d` t1 type=count 却含数值判据；
  `2026-12-16-tariffs-trade-geopolitics-90d` t1 关键词 `US` 太短
- grounding: 8 份备忘 cited_ratio 47.3%，unsourced 193 处
- llm 7 天 272 次调用 14 次失败（auto/free 4、group/daily 2、group/steady 2、nemotron 2、deepseek 4）
- closure: 52 条判断，reviewed 1，pending 51，下次到期 2027-01-09
- decisions 同题多期页 <title> 相同（如 3 个日期共用「未来 90 天美联储加息…」）——SEO 小问题

## 2026-12-24：能力百倍方案执行（L5/L1a/L4/L2/L1b/L3 + bench capability 面板）

调研见上一条；本节记实施。

### L5 正确性护栏
- `macro_events.resolve`：数值阈值事件（numeric）不再走 LLM 兜底 —— 实测 2.4% 被 LLM 判成「≥3.0% 已发生」，导致云机 unittest 挂 1 个。
- `bench.tests_state`：跑测试时强制 `GEOINTEL_LLM_OFFLINE=1`。云机没这个变量时测试真实调 10 次 LLM、129s（本地 17s）、还假失败。

### L1a digest 窗口
- `store.recent(limit=None)` 不截断；digest 用全窗口。
- 实测（17:18Z）：窗口 895 条（原只看最新 600）；候选最旧 17:23Z（原 01:58Z）→ 覆盖 15.5h → 24h。
- **但 `pick` 的 weight×recency 打分仍偏新**：70 条入选只有 3 条来自新解锁的旧时段。后续要改 pick 的打分（下一轮）。

### L4 并发
- `watch.verify_hits` 用 ThreadPoolExecutor 并发（`GEOINTEL_VERIFY_WORKERS` 默认 6）；`llm._record_usage` 的账本写加 `_LEDGER_LOCK`。
- 顺序回填、单条异常降级为未复核。

### L2 短周期反馈
- decide prompt：至少 2 条 resolution.date 在生成日起 14 天内；
- `_check` 加硬校验（不达标带反馈重试）；失败退回宽松校验（`_check_loose`）保底 + log.warn 留痕；
- meta 记 `short_forecasts`（bench 读数）；测试断言。

### L1b 检索材料
- questions.json 15 题 `items` 40→120；decide 默认 120。

### L3 证据层（第一切片）
- 新 `claims.py`：正则抽「数字+单位+上下文」→ `claims` 表（unique(item_id,value,unit,context)）；
- digest 每天对全窗口抽 claims；`python3 claims.py --extract --days 7` 已抽：5245 item → 997 claims，579 条 item 有 claim（11%）；
- 英文单位（million/billion/percent/bn）也覆盖（digest 窗口英文标题占多数）；
- 语义抽取（实体/指标）未做，仍是下一步。

### bench capability 面板
- `bench.capability_state()`：digest in_window/db_last_24h、memo avg_items_used、forecasts total/short_14d/settled/lag_median_days、claims 总量。
- 当前读数（实施后、新流程首次运行前）：digest 600/896；memo 40；forecasts 55/12/8；claims 997。

### 未做
- pick 打分未调（L1a 只扩了候选池）。
- grounding 闸门没动（50.4% / 180 unsourced 仍是实测）。
- trigger_lint 2 个旧错、BRENT/WTI/HHGAS 过期、collect 13h 告警未处理。

## 2026-12-27：区域宏观研究页版面修正

用户：“区域宏观研究版面格式有些小问题”。用 Playwright 量了线上页（1440/820/390）后修的：

1. **缩进/两端对齐泄漏**：`.body p{text-indent:2em; text-align:justify}`（0-1-1）比
   `.am-deck` / `.am-kicker` / `.am-meta` / `.mh-jlede` / `.mh-jsum` / `.mh-fx-sum` /
   `.note` / `.fig-src` / `.fig-note` 自己的 `text-indent:0`（0-1-0）更具体 →
   首屏副标题缩进 34px 且被 justify 拉开字距（“布 油 周 涨”）；图注/导语同样中招。
   修：新增 `.body p.<class>{text-indent:0; text-align:left}` 覆盖规则。
2. **手机 KPI 第三块换行**：`auto-fit minmax(160px,1fr)` 在 335px 只剩 2 列 →
   ≤640px 改 `repeat(3,minmax(0,1fr))`，`b` 字号 22→19px（实测 111.55px×3，文字不裁）。
3. **手机图表字太小**：SVG viewBox 680 缩到 335px，11.5px 字只剩 5.6px →
   `charts.figure` 加 `.fig-plot` 包裹，≤640px `overflow-x:auto` + `svg min-width:560px`。
4. **Figure 4 未对齐**：`.am-figs .fig` 的 margin 归零只对 .am-figs 生效，`.mh-journal`
   里的 Figure 4 仍是浏览器默认 `figure{margin:1em 40px}` → 桌面右缩 40px、手机 255px。
   修：`.am-figs .fig` → `.fig`（全局）。
5. 汇率节副标题 “1/3 个月变动” 与表头（1周/1月/3月）不一致 → “1周 / 1月 / 3月变动”。

顺带：rebase 了云机 12-25 的 `fcntl` 建站锁提交——Windows 无 fcntl，本地 70 个测试 error。
加 `_fcntl = None` 回退 + `msvcrt.locking` 分支；`jsonio.load_json` except 补 log.debug。
另修一个预存在 flaky：fix_numeric_triggers 的 plan_for 守卫读本地行情，数据过期即失败
→ 测试注入 eval_fn。

验证：Playwright 量得 text-indent 全 0、text-align left、KPI 3 列、4 个 fig-plot 335px（内容 560 可滚）、
表格/图表容器外无溢出；862 tests OK、ruff/mypy 干净、CI 绿（7731955f3）。线上已发布 58d5e82f8。
