# attic — 已退役脚本（可回滚）

移入日期：2026-12-12，分支 feat/resolvable-forecasts。仓库内无任何引用（已 grep 确认）。

| 原路径 | 现路径 | 原因 |
|---|---|---|
| decide-nvidia.py | attic/decide-nvidia.py | 一次性实验脚本，已被 decide.py 的 questions.json 轮转取代 |
| decide-bilingual.py | attic/decide-bilingual.py | CN_EN_KEYWORDS 与 store.LEXICON 重复，检索已统一走 store.search |

回滚：`bash attic/rollback.sh`
