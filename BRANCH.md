# artifacts 分支 — 生成物专用，请勿手工编辑

本分支只存放生成物，由云机上的 `publish.sh`（代码在 `main` 分支）自动同步推送：

- `docs/` — 静态站点（GitHub Pages 发布源：本分支 `/docs`）
- `out/` — 简报、备忘录、告警等运行产物存档
- `scores.jsonl` / `forecasts.jsonl` / `questions.json.state.json` — 评分与状态流水

代码（`*.py`、`tests/`、`sources.json` 等）都在 `main` 分支。2026-12-12 从 `main` 迁出。
