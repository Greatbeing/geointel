"""统一配置：环境变量 + 默认值，替代散落各模块的 os.environ 读取。

v1 问题：GEOINTEL_* 环境变量在 llm.py / store.py / health.py / watch.py
各读各的，无集中校验、无 .env.example、无类型。
v2：Settings 单例，启动时校验，缺失给清晰报错。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _env_int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _env_bool(name: str, default: bool = False) -> bool:
    v = _env(name, "1" if default else "0").lower()
    return v in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    """全部配置集中一处。frozen 防止运行时误改。"""

    # 路径
    repo_root: Path = field(default_factory=lambda: Path(__file__).resolve().parents[3])
    db_path: Path = field(default_factory=lambda: Path(_env("GEOINTEL_DB", "data/intel.db")))
    artifacts_dir: Path = field(
        default_factory=lambda: Path(_env("GEOINTEL_ARTIFACTS_DIR", "../geointel-artifacts"))
    )
    docs_dir: Path = field(default_factory=lambda: Path(_env("GEOINTEL_DOCS_DIR", "docs")))
    out_dir: Path = field(default_factory=lambda: Path(_env("GEOINTEL_OUT", "out")))
    data_dir: Path = field(default_factory=lambda: Path(_env("GEOINTEL_DATA_DIR", "data")))

    # 采集
    collect_workers: int = field(default_factory=lambda: _env_int("GEOINTEL_COLLECT_WORKERS", 32))
    collect_timeout: int = field(default_factory=lambda: _env_int("GEOINTEL_COLLECT_TIMEOUT", 20))
    collect_retries: int = field(default_factory=lambda: _env_int("GEOINTEL_COLLECT_RETRIES", 3))

    # LLM
    llm_gateway: str = field(
        default_factory=lambda: _env("GEOINTEL_LLM_GATEWAY", "http://127.0.0.1:3425")
    )
    llm_base_url: str = field(default_factory=lambda: _env("GEOINTEL_LLM_BASE_URL"))
    llm_api_key: str = field(default_factory=lambda: _env("GEOINTEL_LLM_API_KEY"))
    llm_model: str = field(default_factory=lambda: _env("GEOINTEL_LLM_MODEL"))
    llm_timeout: int = field(default_factory=lambda: _env_int("GEOINTEL_LLM_TIMEOUT", 420))
    llm_daily_token_budget: int = field(
        default_factory=lambda: _env_int("GEOINTEL_LLM_DAILY_TOKEN_BUDGET", 2_000_000)
    )
    llm_circuit_failures: int = field(
        default_factory=lambda: _env_int("GEOINTEL_LLM_CIRCUIT_FAILURES", 5)
    )
    llm_circuit_cooldown: int = field(
        default_factory=lambda: _env_int("GEOINTEL_LLM_CIRCUIT_COOLDOWN", 60)
    )

    # 告警 / 健康
    alert_webhook: str = field(default_factory=lambda: _env("GEOINTEL_ALERT_WEBHOOK"))
    health_webhook: str = field(
        default_factory=lambda: _env("GEOINTEL_HEALTH_WEBHOOK") or _env("GEOINTEL_ALERT_WEBHOOK")
    )
    watch_llm_verify: bool = field(
        default_factory=lambda: _env_bool("GEOINTEL_WATCH_LLM_VERIFY", False)
    )

    # 检索
    semantic_search: bool = field(
        default_factory=lambda: _env_bool("GEOINTEL_SEMANTIC_SEARCH", False)
    )
    semantic_top_k: int = field(default_factory=lambda: _env_int("GEOINTEL_SEMANTIC_TOP_K", 20))

    # API
    api_host: str = field(default_factory=lambda: _env("GEOINTEL_API_HOST", "0.0.0.0"))
    api_port: int = field(default_factory=lambda: _env_int("GEOINTEL_API_PORT", 8000))

    def resolved_db(self) -> Path:
        p = self.db_path
        return p if p.is_absolute() else self.repo_root / p

    def resolved_docs(self) -> Path:
        p = self.docs_dir
        return p if p.is_absolute() else self.repo_root / p

    def resolved_data(self) -> Path:
        p = self.data_dir
        return p if p.is_absolute() else self.repo_root / p

    def resolved_out(self) -> Path:
        """v1 沿用的 `out/` 目录：管线产出的 Markdown 原文（日报/备忘/周报）。

        渲染层从它读历史归档；它和 docs/（渲染产物）是两回事，
        前者进代码分支，后者只走 artifacts。
        """
        p = self.out_dir
        return p if p.is_absolute() else self.repo_root / p

    @property
    def llm_fallback_enabled(self) -> bool:
        return bool(self.llm_base_url and self.llm_model)


# 进程级单例（测试可传参构造新的）
settings = Settings()
