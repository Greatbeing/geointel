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
> | `print()` 调用 | 114 处；`import logging` 0 处 | grep |
> | `run-*.sh` / systemd unit | 7 / 14 | 文件计数 |
> | 单元测试 | 449 个（4 skip） | `unittest discover` |
> | 行覆盖率 | **74.0%**（门禁 70%） | `coverage report` |
> | mypy（宽松模式） | **0 错误 / 88 文件** | `mypy .` |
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

## P1 — 可观测性：114 处 `print`，0 处 logging

**证据**：`print()` 114 处，`import logging` 0 处，`trace_id` 0 处。

**影响**：线上出问题只能人肉 grep 日志。任务失败时无法把「采集 → 摘要 → 判断 →
渲染」串成一条链路。`health.py` 只看任务退出码，不看信源健康率。

**建议**：引入标准库 `logging`（零依赖），加 JSON formatter + 每次任务一个
`run_id`，让每条日志带上它。这一步成本低、收益高，优先做。

---

## P1 — LLM 调用无熔断、超时过长

**证据**：`llm.py` `DEFAULT_TIMEOUT = 420`（秒）；`MODELS` 为候选列表，
失败后换模型重试；无熔断器（`circuit` 0 处）、无指数退避抖动、无死信队列
（`dead_letter` 0 处）、无 token/成本追踪。

**影响**：网关挂掉时，一轮任务可能 5 个模型 × 420 秒串行打满。
`decide`/`watch` 会整轮作废，且无法回答「这个月花了多少 token、哪个模型最准」。

**建议**：① 超时降到 90–120s；② 连续 N 次失败进熔断，冷却期内直接跳过；
③ 结构化输出失败先做一次「修复重试」（PR #68 实测 92% 可救回），再放弃；
④ 记录 token 用量到账本。

---

## P1 — 数据库无迁移机制

**证据**：`CREATE TABLE IF NOT EXISTS` 7 处，`ALTER TABLE` 0 处。

**影响**：加字段只能手写 ALTER，且没有版本号，线上库和代码可能不一致。

**建议**：`store.py` 加 `schema_version` 表 + 顺序迁移函数列表。
纯标准库即可实现，几十行。

---

## P1 — 采集无增量、无条件请求

**证据**：`ETag` 0 处；`market_collect.py` 每次拉 35 天全量；`render.py` 每次全量重建。

**影响**：信源从 30 增到 300 时采集时间线性爆炸；CI 里渲染是分钟级。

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
