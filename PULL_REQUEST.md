# geointel v2：系统重构

把 v1 的 11,229 行 / 32 个平铺脚本重构为 53 个模块，**行为不变、判据可验**。

- 评审报告：[`docs/REVIEW.md`](docs/REVIEW.md)（v1 的问题、依据、修法）
- 差分报告：[`docs/diff-report.json`](docs/diff-report.json)（66 项，逐条可复跑）

---

## 1. 这次重构改了什么

| 维度 | v1 | v2 | 说明 |
|---|---|---|---|
| 最大单文件 | 2,484 行（`render.py`） | 357 行 | 拆到「一个文件一件事」 |
| 类型覆盖 | 0 | 99.7% | 全部公开函数带注解 |
| API 端点 | 0 | 13 | `api/app.py`，含 OpenAPI |
| 定时任务 | 15 个 `run-*.sh` + 15 个 systemd unit | 1 条命令 `geointel run <job\|all>` | 加一步不必再改 4 处 |
| 测试 | — | 525 个，覆盖率 91.1% | 含 v1↔v2 差分回归 |
| 依赖 | 混装 | 核心零依赖，`api`/`llm` 为可选 extra | 装核心不需要 FastAPI |

**同一套判断流程仍然完整跑通**：采集 → 备忘 → 结算 → 复盘 → 渲染 → 健康检查。

## 2. 怎么证明重构没改行为

`tools/diff_v1_v2.py` 把 v1 的对应实现和 v2 的实现拿**同一批输入**跑一遍，逐条比对：

```bash
python tools/diff_v1_v2.py --v1 ../geointel
# 汇总：equivalent=62  improved=4
```

覆盖：Markdown 渲染、中文日期、Brier 格式化、slug、转义、**复盘计分公式**、
事实校验、分词、标题清洗、索引形状、**10+3 区域板块的选中结果**、**标题译文校验**。

任何一项判定为 `regression` 时进程返回非零，已接进 CI（`.github/workflows/ci.yml`）。

### 差分工具实际抓到的 6 个问题（全部已修）

| 类型 | 问题 | 修复 |
|---|---|---|
| 缺失 | `cn_date()` v1 有、v2 漏了 | 补进 `core.utils` |
| 新增 | 材料列表只有绝对日期 | `relative_day()`：今天 / 3 天前 |
| **回归** | KB 词条 slug 退化成哈希（中文标题被 ASCII 化） | `slugify_cjk()` 保留中日韩字符 |
| **缺陷** | 事实校验用裸子串匹配数字：原文「3.50%」放行事实「50bp」（假阳性），又把「3.5%」误杀（假阴性） | 改成数值集合比对，两个方向一起修 |
| **漏配** | 区域板块的 47 个宏观词全是英文，中文标题条目永远进不了「区域宏观信号」 | 补 26 个中文宏观词 |
| **显示层假数字** | 标题翻译只校验长度，模型把「4.1%」译成「4%」也照收 | 要求原题每个数字逐字出现在译文里，不符则退回原文 |

前四条里，**后三条是 v1 一直带着的缺陷**——不是重构引入的，是重构过程中被差分用例逼出来的。

## 3. v1 独有能力的迁移情况

`docs/REVIEW.md` §7.5 有完整矩阵。**现在没有未迁移项。**

| 能力 | v1 | v2 | 状态 |
|---|---|---|---|
| 知识库（带来源校验） | `kb.py` 等 1,417 行 | `analysis/kb*.py` | ✅ 并修复数值假阳性 |
| 站内检索索引 | `search_index.py` 202 行 | `analysis/search_index.py` | ✅ 38 项差分等价 |
| 10+3 机构板块 | `render.py::amro_material` | `analysis/region*.py` | ✅ 43 项等价 + 1 项改进 |
| 标题显示层翻译 | `translate.py` 112 行 | `analysis/i18n.py` | ✅ 并修复显示层假数字 |
| 周报 / 复盘 | 3 文件 951 行 | 5 层拆分 | ✅ 4 项改进 |
| 主线框架 / 战绩页 / 备忘渲染 | `render.py` | `core/frameworks.py`、`render/pages.py` | ✅ |

### 一处澄清：v1 的 `/en/` 英文站并不存在

v1 每页顶栏都有指向 `/en/` 的「EN」按钮，但那个目录**从未生成过**：

```bash
git log --oneline --all -- 'docs/en/*' 'en/*.py'   # 空
git log -S'"en/index.html"' -- .                   # 空
```

那是一条全站死链。v2 没有复刻这条死链，而是解决了真问题：中文页面上的英文标题
原本原样堆着。现在译文显示、原题悬停可核对、缓存随仓库提交。

## 4. 几个刻意的设计取舍

1. **默认不联网。** `render`、`review`、`weekly` 都不调 LLM；`--translate` / `--draft`
   才联网。没配 key、断网、预算耗尽都不影响建站。
2. **自动对账要两道闸。** `review` 默认只读；`--draft` 才起草，`--record` 才写账本。
   `run all` 里也只做只读复盘——改判分账本的动不该悄悄跑在夜间定时任务里。
3. **模型表态，代码否决。** KB 起草的每个数字都要在原文里找到；复盘结论没有引用材料
   就记 `unclear`；译文数字不符就退回原文。
4. **难看的结果照实显示。** 复盘页的「主情景命中率 0.0%」不会藏；一份都没对账时写
   「还没有正式对账」，不拿「0 次失败」充战绩。

## 5. 怎么验

```bash
pip install -e ".[dev,api]"
python scripts/seed_demo.py          # 演示数据，无需网络/LLM
geointel settle && geointel render   # 18 页，0 死链
pytest -q                            # 525 passed
ruff check src tests tools scripts   # 0
python tools/diff_v1_v2.py --v1 ../geointel   # 62 等价 / 4 改进 / 0 回归
```

## 6. 合并前要注意

- **v2 与 v1 没有共同 git 历史**（v2 是全新仓库，根提交是项目骨架）。

  这一点会直接决定 PR 能不能建：GitHub 要求 `head` 与 `base` 之间存在 merge base，
  否则建 PR 会返回 422 `No commits between ...`。

  三种处理方式，按推荐顺序：

  1. **独立仓库（最省事）**：把 v2 推到 `Greatbeing/geointel-v2`，作为新仓库的首个分支。
     v1 保持原样可随时回滚，两个仓库并存一段时间再决定谁转正。
  2. **同仓库新分支（要 graft 历史）**：`git replace --graft <v2根提交> f528dcb`，
     让 v2 看起来长在 v1 的 HEAD 上，再推分支即可正常开 PR。
     注意 graft 只是本地视图，克隆方默认看不到，除非推 `refs/replace/*`。
  3. **直接覆盖 main**：`git push --force origin feat/v2-rewrite:main`。
     历史最干净，但**不可回滚**，除非之前打了 tag。

  我没有替你选——这取决于你希望 v1 留多久。
- 两个仓库都叫 `geointel`。合并后请确认 `.gitignore` 里 `data/*.db`、`docs/*.html`
  仍是忽略状态（v2 已配好，产物不提交）。
- 生产切换建议灰度：先 `geointel render --out docs-v2` 与现有站点逐页对比，再切流量。
  数据库不用迁移——v2 只加表不改表（`PRAGMA user_version`）。
