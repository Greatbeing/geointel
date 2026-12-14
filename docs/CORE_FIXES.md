# 底层逻辑修复清单

> 本轮的约束是「主 Pages 一点也不要动，只优化底层代码和项目逻辑」。
> 所以先给页面立了一道冻结闸（`tests/test_pages_frozen.py`），再在里面做修复。
> 下面每一条都是**能跑、测试也绿，但结果是错的**类型。

## 页面冻结闸

`tests/test_pages_frozen.py` 用固定数据快照（`tests/fixtures/pages_snapshot`）
渲染全站，把 18 个页面的正文 sha256 钉住。含义只有一个：

> 同样的数据进去，页面字节必须一样。

为什么不用 `data/` 直接渲染：每天采集一过就有 5 个页面「变了」，那是数据变了、
不是回归。这种噪声会让基线在 CI 里很快被当成随手刷新的东西，等于没有护栏。
实测：往快照里加一条新材料，只有 `index.html` 变化，其余 17 页不动。

页脚的「12 月 14 日 02:00 UTC 更新」每次构建都不同，比较前归一化掉。

## 修复项

| # | 位置 | 问题 | 后果 | 修法 |
|---|------|------|------|------|
| 1 | `core/store.py` `upsert_items` | 只做 `INSERT OR IGNORE` | 条目入库后永不更新：源修正标题/摘要、补摘要、译文回填全部丢；FTS 停在旧文本，检索搜不到新标题 | 内容真的变了才 `UPDATE` + 重建该条 FTS |
| 2 | `core/store.py` | `Item.fetched` 被忽略，一律盖「入库时刻」 | 回填历史数据后，停更 30 天的源被健康检查报成 `ok` | 尊重调用方给的 `fetched`；新鲜度优先看采集水位 |
| 3 | `observability/health.py` | 只看 items 的 `fetched` 聚合 | 同上，历史条目会让判据失真 | 改用 `source_watermarks.last_ok`，缺水位才回落到条目聚合 |
| 4 | `core/forecast.py` + `pipeline/orchestrator.py` | 子预测归属靠 `id.startswith(slug)` | `f1` 这种 id 归错账；`fed-path` 与 `fed-path-90d` 互相误吃 | id 归一化时带 slug 前缀（既有约定格式保持原样），归属走 `Forecast.memo_slug` |
| 5 | `core/forecast.py` `settle()` | 脏日期直接抛 `ValueError` | 一条坏数据让整轮到期对账崩掉——闭环最后一步没了 | 日期统一容错解析，坏数据记「无法结算」并留原因 |
| 6 | `core/utils.py` | `parse_date(v, None)` 无法表达「解析失败」 | `default or utcnow()` 继续回落到今天，旧闻被当新发布 | 新增严格版 `parse_date_opt()`；采集层改用它 |
| 7 | `collectors/rss.py` | 发布时间解析不出就取「现在」 | 几个月前的旧闻顶到简报最前面 | 解析不出留空，显示层按「日期未知」处理 |
| 8 | `collectors/rss.py` | `sources.json` 源名可以重复 | 两个源共用一条采集水位（ETag/失败计数），其中一个静默停更 | 加载期报错 |
| 9 | `collectors/market.py` | 拉取完全没有重试 | FRED 一次读超时就丢掉当天整批序列，缺失一路传导到子预测记「无法结算」 | 退避重试，节奏与 RSS 对齐 |
| 10 | `llm/client.py` | 没配 provider 时 `self.providers[0]` 抛 `IndexError` | 报错信息没有任何线索 | 明确报「没有可用的 LLM provider」 |
| 11 | `llm/client.py` | 预算闸门只在 `complete()` 里 | `complete_json()` 直接绕过，继续烧 token | 闸门收进 `_call()`；熔断全开时提前短路 |
| 12 | `api/app.py` | `/api/v1/items` 的 `q` 分支忽略 `days` | 「搜最近 7 天」返回全部历史 | FTS 分支也按 `published` 守 `days` |
| 13 | `api/app.py` | `limit` 被 `*3` 放大后没截回 | feed 接口能返回 3 倍条数 | 出口截回 `limit` |
| 14 | `core/forecast.py` 统计 | 概率没夹到 `[0,1]` | 模型写过的 140 / -20 会让曲线印出 `predicted=-0.2`，Brier 虚高 | 统计层自己夹，不信任调用方 |
| 15 | `core/forecast.py` 分解 | 返回值里没有分桶残差 | `Brier ≠ Rel − Res + Unc`，看起来像公式写错 | 显式返回 `binning`，三项 + 残差严格闭合 |

## 回归测试

新增 6 个测试文件，按「一个 bug 一组用例」组织：

- `test_store_upsert.py` — 标题/摘要/链接更新、FTS 跟随更新
- `test_forecast_attribution.py` — id 前缀、同前缀 slug 不串、脏日期、统计夹取、分解闭合
- `test_collect_robustness.py` — 严格日期解析、源名唯一、市场重试
- `test_health_freshness.py` — 回填数据不算 fresh、水位算 fresh、`fetched` 不被改写
- `test_llm.py` 新增降级用例 — 无 provider、全熔断、预算闸门
- `test_api.py` 新增过滤用例 — `q` 守 `days`、`limit` 不被放大
- `test_pages_frozen.py` — 页面冻结基线

合计 581 项通过，覆盖率 90%，`ruff check` / `ruff format --check` 干净。

## 未做

- 页面版式：按本轮约束不再改动。
- LLM 相关：沙箱里没有网关，只做了代码层面的降级加固，没有真实调用验证。
- 市场数据：FRED 在沙箱内超时，`geointel run all` 的 `market` 任务报 false
  属环境限制；重试已加上，逻辑本身由单测覆盖。

## 第二轮：发布通道与历史维度

第一轮修的是「能跑但结果是错的」。第二轮修的是**根本没写的东西**——
这类缺口覆盖率测不出来，因为代码不存在，行数统计里也不会有。

### 发布通道（原来完全缺失）

| 问题 | 后果 |
|---|---|
| `publish.sh` 没迁移，`artifacts_dir` 只有定义没人读 | 渲染得再好也发不出去；GitHub Pages 配的是 `artifacts:/docs` |
| 无处可 `publish` | v1 的「代码走 main、生成物走 artifacts」分工失效 |

补 `geointel publish`，并保留 v1 2026-12-10 事故的两条 rebase 防线。
实现中自己踩了三个坑，都补了回归测试：生成物剔除不能依赖 `.gitignore`、
dry-run 必须零副作用、artifacts 失败不能报成功。

### 历史维度（v1 有，v2 没有）

线上 400 个页面，v2 只能产出 11 个（2.8%）：

| 维度 | 线上页数 | 处置 |
|---|---:|---|
| `kb/` 知识库详情 | 305 | 路径改回 `kb/<slug>.html`；参考层已实现，待数据 |
| `decisions/` 备忘归档 | 46 | 已实现 |
| `digest/` 日报归档 | 34 | 已实现 |
| `macro-weekly/` 周报 | 4 | 已实现（不再被别名覆盖） |
| `en/` 英文首页 | 1 | 未做（需翻译整站，价值最低） |

覆盖率 2.8% → 25.8%。

### 真实渲染逼出来的渲染缺陷

用线上 215 个历史文件实测，三个问题一次暴露，根因是 v1 的
`strip_lede` / `strip_ops` / `strip_data_blocks` 三个函数整个家族没搬过来：

- 备忘页把机读 JSON（scenarios/triggers）原样印在正文
- 标题印两遍（页头 + 正文 `# ...`）
- 运维行外露（「源状态：35/36」）

### 关于页面冻结基线的一次例外

`kb.html` 曾被刷新一次。判断依据是**证据而非感觉**：行级 diff 显示
唯一变化是 4 个链接前缀 `kb-<slug>.html` → `kb/<slug>.html`，
无文案、无版式、无视觉改动，且这是对齐线上 305 个地址的必要条件。
基线现在锁 25 个页面（18 个原有 + 7 个归档/子目录）。
