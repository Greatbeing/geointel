<p align="center">
  <a href="https://greatbeing.github.io/geointel/"><picture><source media="(prefers-color-scheme: dark)" srcset=".github/assets/banner-dark.png"><img src=".github/assets/banner-light.png" alt="geointel — 主权外贷 · 判断账本 · 90 天复盘" width="100%"></picture></a>
</p>

<p align="center">
  <a href="https://greatbeing.github.io/geointel/"><b>在线阅读</b></a>
  &nbsp;·&nbsp;
  <a href="https://greatbeing.github.io/geointel/track-record.html">预测战绩</a>
  &nbsp;·&nbsp;
  <a href="https://greatbeing.github.io/geointel/decisions.html">备忘录</a>
  &nbsp;·&nbsp;
  <a href="https://greatbeing.github.io/geointel/alerts.html">告警</a>
  &nbsp;·&nbsp;
  <a href="https://greatbeing.github.io/geointel/calibration.html">校准</a>
</p>

<p align="center">
  <a href="https://github.com/Greatbeing/geointel/actions/workflows/test.yml"><img src="https://img.shields.io/github/actions/workflow/status/Greatbeing/geointel/test.yml?style=flat-square&label=tests&color=1d1d1b&labelColor=f6f3ec" alt="tests"></a>
  <img src="https://img.shields.io/badge/dependencies-none-1d1d1b?style=flat-square&labelColor=f6f3ec" alt="no dependencies">
  <img src="https://img.shields.io/badge/stdlib-python%20%2B%20sqlite-1d1d1b?style=flat-square&labelColor=f6f3ec" alt="stdlib">
</p>

<br>

> 多数情报工具止于「发生了什么」。geointel 多走三步：**它会给出概率，写下自己怎样会错，并在到期那天认账。**

<br>

<picture><source media="(prefers-color-scheme: dark)" srcset=".github/assets/loop-dark.png"><img src=".github/assets/loop-light.png" alt="采集 → 简报 → 备忘录 → 监控 → 认账" width="100%"></picture>

<br>

### 四条原则

**只说材料里有的。** 每个结论附原文链接与抓取时间；材料不够，就写「材料不足」，不让模型补。

**给概率，不给形容词。** 「可能」「或将」不算判断。备忘录写情景概率、触发条件、证伪条件和复盘日期。

**宁缺毋滥的告警。** 主体、动作、对象须在同一篇材料里同时成立；可再请 LLM 逐条复核，出错时降级而不沉默。

**到期认账。** 复盘日自动结算 Brier 分数。猜对的、猜错的，都留在战绩页上。

<br>

### 10+3 宏观研究板块

`macro.html` 把三样东西放在一页上：AMRO 与东盟秘书处的公开产出、区域内的宏观新闻、以及已经写下的判断。

- **机构发布**：AMRO 站点四个 RSS（最新、新闻稿、讲话、ASEAN+3 标签）全收；东盟秘书处只收命中研究/数据词的条目——它一天十几条礼节性会见，不收进来会把这一节刷屏。
- **区域宏观信号**：覆盖 13 个经济体——文莱、柬埔寨、印尼、老挝、马来西亚、缅甸、菲律宾、新加坡、泰国、越南，加上中国、日本、韩国。每国接央行 / 统计局 / 财政部的官方发布（Google News `site:` 查询），region 存国家代码，分组不靠标题里的国名。
- **两档宏观词**：核心词（增长、物价、货币、外部账户、劳动力）单独成立；弱词（税收、贸易、投资、指数、调查）只对官方源成立——不分档的话「税收养了煤老板的私人飞机」这种报道靠一个 tax 就进板块了。
- **取数与去噪**：按经济体轮替，单一国家最多两条；空标题、纯机构名、模板页、订阅页有独立门槛。
- **相关判断**：问题命中财政与宏观主题词的备忘录，带置信度与复盘日期。

口径写在页面末尾，不写在代码注释里。

<br>

### 开始

```bash
./run-collect.sh                     # 采集，并评估触发条件
./run-digest.sh                      # 今日简报
./run-decide.sh "未来 90 天半导体出口管制升级的概率与应对" --horizon 90 --slug chips
python3 render.py                    # 生成 docs/ 静态站
python3 -m unittest discover -s tests
```

只需要 Python 标准库与 SQLite FTS5。LLM 走本机 magpie 网关 `127.0.0.1:3425`。

<br>

<details>
<summary><b>组件</b></summary>
<br>

| | |
|---|---|
| `collect.py` | 并发抓取、容错解析、URL 去重；429/5xx 退避重试；结束时汇总失败源 |
| `store.py` | SQLite + FTS5；中文问题经 `LEXICON` 映射为英文检索词 |
| `market_collect.py` | 利率与汇率（FRED · ECB · Frankfurter，免 key） |
| `digest.py` | 每日简报 |
| `decide.py` | 决策备忘录，落盘即评结构分 |
| `watch.py` | 触发条件：关键词组、排除词、LLM 复核、推送去重 |
| `score.py` · `review.py` | 结构分与 Brier 校准 |
| `render.py` | 离线可读的静态站，单文件 CSS，无外链 |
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
| `geointel-decide` | 01:00 UTC | 轮转生成一份备忘录 |

运行于 Instabox 云机，systemd user timer 驱动；空闲挂起后由 `Persistent=true` 补跑。

</details>

<details>
<summary><b>版式</b></summary>
<br>

站点是给人读的报告，不是仪表盘：运维数字不上页面；出处压成灰色小字；概率渲染为数字加一条发丝线，50% 就是半条。单栏 720px，衬线标题，深色与打印样式齐备。

</details>

<br>

<p align="center"><b>判断留痕，到期对账。</b><br><sub>先读世界，再下判断。</sub></p>

<p align="center"><sub>横幅中的概率与分数为示意。真实记录见 <a href="https://greatbeing.github.io/geointel/track-record.html">预测战绩</a>。</sub></p>
