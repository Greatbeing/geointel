# 技术债清单（v1 现状）

> 这份清单是 PR #68（`feat/v2-rewrite`）里 `docs/REVIEW.md` 的 v1 评审结论，
> **经我在当前 main 上重新实测后**整理的待办。凡是与旧评审不一致的数字，以本文件为准。
>
> 实测基线（2026-12-14，main `b5b7f70d`）：
>
> | 项 | 数值 | 测法 |
> |---|---|---|
> | 根目录 `.py` | 31 个 / 9,792 行 | `Get-ChildItem *.py` |
> | 最大单文件 | `render.py` 2,240 行 | 行数统计 |
> | `sys.path.insert` | 9 处 | grep |
> | 静默 `except: pass` | **0 处**（原有 9 处，已全部改为分级日志） | grep |
> | `print()` / `log.*()` 调用 | 114 / 20 | grep |
> | `run-*.sh` / systemd unit | 7 / 14 | 文件计数 |
> | 单元测试 | 469 个（4 skip） | `unittest discover` |
> | 行覆盖率 | **74.5%**（门禁 70%） | `coverage report` |
> | mypy（宽松模式） | **0 错误 / 91 文件** | `mypy .` |
>
> 已在本轮修复：ruff 增加 SIM115（未关闭句柄）、CI 覆盖率门禁、mypy 硬闸门、
> `out/` 不再吞掉测试 fixture。

---

## P0 — 可维护性：`render.py` 是上帝文件

**证据**：`render.py` 2,240 行，内含 CSS 字符串、Markdown 解析器、12 个页面构建器、
透镜过滤、引用本地化、告警清洗。改任何一页都要通读全文件。

**影响**：任何回归都会波及全站；无法单元级复用（想在 API 里调一个页面构建器，
只能 import 整个 2,240 行的模块）。

**建议**：按职责拆成 `render/` 包：`markdown` / `shell`(页面骨架+CSS) / `pages` /
`memo` / `region`(10+3 板块) / `kb` / `review`。拆的时候用行为等价测试钉死
（见 P2 的差分工具）。

---

## P0 — 无包结构、无统一入口

**证据**：31 个 `.py` 平铺在仓库根；9 处 `sys.path.insert`；无 `pyproject.toml`、
无 `__init__.py` 契约。7 个 `run-*.sh` + 14 个 systemd unit 手工拼装——
加一个新任务要同时改 shell、service、timer、安装脚本四处。

**影响**：新人上手成本高；重命名一个模块要全局搜 `sys.path.insert`。

**建议**：先做最小化——`pyproject.toml` 声明包 + `geointel` 单命令入口
（`geointel run collect|digest|decide|watch|render`），shell 脚本退化为薄封装。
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

**剩余**：
- 结构化输出失败仍会整轮作废，没有「修复重试」（PR #68 `complete_json` 实测
  92% 可救回）——这是下一批最该复用的一块。
- 死信队列：表已建（`dead_letters`），尚无写入方。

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

**证据**：`ETag` 0 处；`market_collect.py` 每次拉 35 天全量；`render.py` 每次全量重建。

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
  CLI stdout），9 处静默 `except: pass` 全部改为分级日志——`decide.py` 的轮转状态
  写失败升为 `error`（静默失败会导致重复/漏发），`market_collect.py` 的汇率解析
  失败升为 `warn`（该币种会静默消失），其余 7 处为预期降级，记 `debug`。
- ✅ **P1 LLM 熔断**：连续失败 N 次熔断 + 冷却后半开放行；单次 `chat()` 跨模型
  总预算 600s（原最坏 5 模型 × 420s = 4200s）；单次请求超时收敛到剩余预算；
  模型间加抖动退避。全部可用环境变量调整（`GEOINTEL_LLM_*`）。
