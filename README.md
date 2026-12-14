# geointel v2

> 全球宏观 · 判断账本 · 到期对账 —— **先框架，后判断。**
>
> v1 证明了理念：只说材料里有的、先框架后判断、给概率不给形容词、到期认账、宁缺毋滥。
> v2 把这些理念工程化：分层包结构、类型全覆盖、异步采集、LLM 熔断与结构化输出、增量渲染、HTTP API、可观测性。

```
采集 → 简报 → 研究（框架诊断） → 判断（情景概率 + 子预测） → 对账（自动结算 + Brier 校准）
```

---

## 30 秒上手

```bash
pip install -e ".[dev,api]"      # 核心零依赖；api/llm 为可选 extra
python scripts/seed_demo.py      # 生成演示数据（无需网络/LLM）
geointel settle                  # 结算子预测
geointel render                  # 构建静态站 → docs/（离线，不调 LLM）
geointel render --translate      # 同上，并用 LLM 翻译新的英文标题（写 data/translations.json）
geointel review                  # 到期复盘清单（只读，不调 LLM、不写账本）
geointel weekly                  # 周报（纯数据拼装，不调 LLM）
geointel serve                   # 起 API + 站点 → http://127.0.0.1:8000
```

生产（有网络与 LLM 网关）：

```bash
geointel collect --workers 32    # 异步采集 75 个源（ETag 增量 + 重试 + 死信）
geointel market                  # 32 条市场/宏观序列
geointel decide --slug fed-path-90d   # 生成备忘录（schema 校验 + 自动修复）
geointel watch                   # 扫描触发条件（可选 LLM 复核）
geointel settle && geointel render && geointel health
```

或一条命令：`geointel run all`；容器化：`docker compose up -d`。

---

## 一分钟看懂 v1 → v2 的差别

| | v1 | v2 |
|---|---|---|
| 结构 | 30+ 个脚本平铺在根目录，`sys.path.insert` | `src/geointel/` 九层包：core / collectors / llm / analysis / render / api / cli / observability / pipeline |
| 最大单文件 | `render.py` **2,484 行**（CSS + Markdown + 12 个页面构建器） | **≤ 357 行**（`render/` 拆成模板 / Markdown / 页面 / 编排） |
| 类型 | 0% 注解 | **99.5%** 函数有返回类型，可跑 `mypy` |
| 入口 | 15 个 `run-*.sh` + 14 个 systemd unit | 1 个 CLI：`geointel <job>`，systemd 只需一个模板 unit |
| 采集 | 线程池，无 ETag、无重试队列 | 异步 + 连接复用 + ETag 304 + 指数退避 + 死信 |
| LLM | 单网关硬编码，JSON 解析失败整轮作废 | Provider 可插拔 + 熔断器 + 指数退避 + **schema 校验与自动修复** + token 成本入账 |
| 检索 | FTS5 + 手写词表 + 静态 search.json | FTS5 + 向量 **RRF 混合**（可开关）+ 静态 search.json |
| 渲染 | 每次全量重建 | **内容哈希增量**（实测第二次构建 0 写入 / 27ms） |
| 安全 | 任意 URL 直接 `urlopen` | **SSRF 白名单**（拦私网/回环/元数据 IP）+ CSP + 全量转义 + FTS 注入转义 |
| 可观测 | `print` | 结构化 JSON 日志（trace_id）+ Prometheus `/metrics` + 状态机 `/healthz` |
| 产品能力 | 静态 HTML + 站内检索 + 知识库 | **13 个 REST 端点 + RSS 订阅 + CSV/JSON 导出 + 站内检索 + 带出处的知识库** |
| 门禁 | 6 条 ruff 规则 | ruff（E/F/W/I/N/UP/B/SIM/S/C4/PT/RET/ARG/PL）+ mypy 信号 + 覆盖率 85% 门禁 + bandit/pip-audit + 密钥扫描 |

实测记分卡（`geointel bench --v1-root ../geointel`）：

```
指标                          v1          v2            倍数
最大单文件行数              2484         357             7.0
类型覆盖                     0.0       0.995   ∞ (0% → 100%)
API 端点                       0          11      ∞ (0 → 11)
Python 文件                   32          36              —
代码行数                   11229        4668              —
```

完整评审（优势 / 短板 / 10 个提升杠杆 / 迁移与回滚）：[`docs/REVIEW.md`](docs/REVIEW.md)

---

## 架构

```
src/geointel/
├── core/           配置(Settings) · 领域模型 · SQLite(迁移/池/FTS/向量) · 预测结算 · 评分 · 分类法 · 框架卡片
├── collectors/     RSS/Atom 解析 · SSRF 防护 · ETag 水位 · 重试/死信 · FRED/汇率序列
├── llm/            Provider 协议(Magpie/OpenAI 兼容) · 熔断器 · 结构化输出修复 · 成本账本
├── analysis/       备忘录(decide) · 触发扫描(watch) · 记分卡(bench) · 知识库(kb/kb_store/kb_draft) · 检索索引
├── render/         模板/CSS · 安全 Markdown · 报告页 · 知识库页 · 增量编排 · 死链门禁
├── api/            FastAPI：items/search/pillars/lenses/memos/forecasts/export/healthz/metrics
├── cli/            统一入口，替代 15 个 shell 脚本
├── observability/  JSON 日志 · Prometheus 指标 · 健康状态机（问题集合变化才告警）
└── pipeline/       编排：collect → market → settle → render → health
```

依赖方向单向：`api/cli/pipeline → analysis/render → collectors/llm → core`。`core` 不 import 任何上层，也不 import 第三方包——**装不上 fastapi 也能跑采集、判断、结算、渲染**。

---

## 数据与配置

| 文件 | 作用 |
|---|---|
| `sources.json` | 75 个信源（RSS/Atom，v2 新增 `kind` 字段；v1 数据原样兼容） |
| `market_series.json` | 32 条序列（FRED 20 条 + 汇率 8 条 + 利差等），结算子预测的观测源 |
| `questions.json` | 10 个轮换研究问题，带 pillar 标签 |
| `pillars.json` | 8 条主线的框架卡片（机制 / 变量 / 领先指标 / 常见误区），带字段校验 |
| `.env.example` | 所有环境变量与默认值 |

关键环境变量：`GEOINTEL_LLM_GATEWAY`（默认本机 magpie `127.0.0.1:3425`）、`GEOINTEL_LLM_BASE_URL/API_KEY/MODEL`（任何 OpenAI 兼容端点）、`GEOINTEL_LLM_DAILY_TOKEN_BUDGET`、`GEOINTEL_SEMANTIC_SEARCH`、`GEOINTEL_ALERT_WEBHOOK`。

---

## 判断的纪律（v2 用代码强制）

1. **概率必须加总为 100**——`normalize_scenarios()` 归一化并记录 issue，不静默放过。
2. **子预测必须可结算**——`resolution` 缺 series/op/value/date 直接判为无效，不进台账。
3. **拿不到数据不猜**——序列缺失记 `no series`，超 7 天未更新记 `stale series`，都算「无法结算」。
4. **不许前视**——结算只取目标日当天或之后 7 天内的值（`test_no_lookahead` 守门）。
5. **弱词不算证据**——「据悉/可能/或将」只在官方源命中时成立。
6. **校准要分解**——Brier 拆成可靠性 / 分辨率 / 不确定性（Murphy 分解），不只看一个总分。

---

## 开发

```bash
make dev        # 安装 dev 依赖
make test       # pytest + 覆盖率（当前 **331 个测试全部通过 / 88.7% 行覆盖**）
make lint       # ruff check
make fmt        # ruff format + fix
make check      # lint + test
make all        # 跑完整管线
```

CI（`.github/workflows/ci.yml`）：Python 3.12/3.13 双版本 → lint → mypy 信号 → 测试 + 覆盖率 → **零依赖冒烟测试**（核心必须在不装额外包时可用）→ 安全扫描（bandit / pip-audit / 密钥扫描）。

---

## 从 v1 迁移

1. **同库双跑**：v2 只加表不改表（`PRAGMA user_version` 迁移），可直接指向 v1 的 `data/intel.db`。
2. **影子验证**：`geointel render --out docs-v2`，与 v1 `docs/` 逐页 diff；死链门禁双跑。
3. **灰度切换**：先 `collect`（只写库）→ 再 `render` → 最后 `decide`（写 memo）。
4. **回滚**：`systemctl start geointel-v1`，数据库无需回滚。

### 怎么证明重构没丢东西

```bash
python tools/diff_v1_v2.py --v1 ../geointel     # 66 项函数级等价检查（KB、检索、区域、翻译、复盘计分）
```

当前结果：**62 项完全等价、4 项有意改进、0 项回归**。输出示例：

```
markdown.heading         equivalent  ✓
cn_date.2026-12-14       equivalent  ✓
fmt_brier.0.1834         equivalent  ✓
href.base_prefix         improved    ≠   v1 硬编码 /geointel 前缀；v2 用相对路径
xss.escape               equivalent  ✓   （实测 v1 的 md2html 也已转义，不夸大差异）
kb.verify_fact.false_positive_50bp  improved  ≠   v1 子串匹配放过了错的数字，v2 拦住
region.amro_material.regional       improved  ≠   v1 宏观词表全英文，中文标题条目进不来
translate.verify.1                  improved  ≠   v1 只校验译文长度，4.1% 被译成 4% 也照收
review.brier.2                      equivalent  ✓   （计分公式不能因重构而变）
review.due_reviews                  equivalent  ✓
```

差分工具会拿 v1 的对应实现跑同一批输入：Markdown、中文日期、Brier 格式化、日期解析、
转义、slug、**10+3 区域板块的选中结果**（来自 `render.py`），以及事实校验、分词、
Markdown 清洗、标题清洗、索引形状（来自 `kb.py` / `search_index.py`）。任何一项判定为 `regression` 时进程返回非零，
可直接接进 CI（`.github/workflows/ci.yml` 已配置）。

**它实际抓到了 6 个问题**，全部已修：

| 类型 | 问题 | 修复 |
|---|---|---|
| 缺失 | `cn_date()` v1 有、v2 漏了 | 补进 `core.utils`，接入首页与备忘页 |
| 新增 | 材料列表只有绝对日期 | `relative_day()`：今天 / 3 天前 |
| **回归** | KB 词条 slug 退化成哈希（中文标题全被 ASCII 化） | `slugify_cjk()` 保留中日韩字符，URL 可读 |
| **缺陷** | v1 校验器用裸子串匹配数字：原文「3.50%」能放行事实「50bp」（假阳性），又把「3.5%」误杀（假阴性） | 改成**数值集合比对**，两个方向一起修 |
| **漏配** | 区域板块的宏观词表 47 个词全是英文，中文标题的条目永远进不了「区域宏观信号」 | 补 26 个中文宏观词，差分把这条单列为 `improved` 而非掩盖 |
| **显示层假数字** | 标题翻译只校验长度，模型把「4.1%」译成「4%」也照收 | 要求原题每个数字逐字出现在译文中，不符则退回原文 |

最后一条尤其值得记：**它是我移植 v1 时照抄过来的 bug**。没有差分用例，这个假阳性会一直写在
知识库里——知识库存在的意义就是「数字必须对得上」，结果它自己放过错的数字。

---

## 推送与开 PR

v2 与 v1 没有共同 git 历史，选哪种方式取决于你想让 v1 留多久：

```bash
# A. 推到独立仓库（最省事，v1 原样保留可随时回滚）
export GITHUB_TOKEN=ghp_xxx
bash scripts/push_pr.sh            # OWNER_REPO=Greatbeing/geointel-v2

# B. 同一仓库开 PR（先把历史 graft 到 v1 的 HEAD 上）
bash scripts/graft_onto_v1.sh
bash scripts/push_pr.sh            # 默认 Greatbeing/geointel

# C. 直接覆盖 main（历史最干净，但不可回滚——先打 tag）
git tag v1-final && git push origin v1-final
git push --force origin feat/v2-rewrite:main
```

Token 只从 `GITHUB_TOKEN` 环境变量读，不接受命令行参数（避免落进 shell 历史和进程列表）。
PR 正文在 `PULL_REQUEST.md`，脚本会把它作为 PR 描述提交。

## 免责

本站所有内容为分析练习，不构成投资建议。数据以原始来源为准。
