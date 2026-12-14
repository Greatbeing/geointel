"""测试公共夹具：临时 DB、临时仓库、样本材料。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from geointel.core.config import Settings  # noqa: E402
from geointel.core.models import Item  # noqa: E402
from geointel.core.store import Store, canonical_id  # noqa: E402


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """指向临时目录的配置（不碰真实 data/ docs/）。"""
    (tmp_path / "data").mkdir()
    (tmp_path / "docs").mkdir()
    return Settings(
        repo_root=tmp_path,
        db_path=tmp_path / "data" / "intel.db",
        docs_dir=tmp_path / "docs",
        data_dir=tmp_path / "data",
        collect_workers=4,
        collect_timeout=5,
        collect_retries=1,
        llm_gateway="",
    )


@pytest.fixture
def store(settings: Settings) -> Store:
    return Store(settings.resolved_db())


@pytest.fixture
def sample_items() -> list[Item]:
    raw = [
        ("Fed signals rate cut in September as inflation cools", "fed"),
        ("ECB holds rates, warns on growth", "ecb"),
        ("人民币汇率承压，央行加大逆回购", "pboc"),
        ("OPEC+ extends production cuts through Q1", "reuters"),
        ("Singapore MAS keeps policy band unchanged", "mas"),
        ("Copper hits record on supply chain fears", "ft"),
        ("US 10-year yield inverts further against 2-year", "bloomberg"),
        ("Indonesia central bank cuts BI rate by 25bp", "jakarta"),
    ]
    return [
        Item(
            id=canonical_id(f"https://example.com/{i}"),
            source=src,
            title=title,
            link=f"https://example.com/{i}",
            summary=f"{title} — 详细内容，包含数字 42% 与机制说明。" * 2,
            published=f"2026-12-{10 + i % 5:02d}T08:00:00Z",
            fetched="2026-12-14T00:00:00Z",
        )
        for i, (title, src) in enumerate(raw)
    ]


@pytest.fixture
def seeded_store(store: Store, sample_items: list[Item]) -> Store:
    store.upsert_items(sample_items)
    return store
