"""存储层 upsert 语义：内容变了必须真的写进去。

回归用例，钉住两个曾经静默失效的行为：
1. 条目一旦入库就不再更新（源事后修正标题/摘要、译文回填都会丢）
2. FTS 索引停在旧文本上，站内检索永远搜不到新标题
"""

from __future__ import annotations

import pytest

from geointel.core.models import Item
from geointel.core.store import Store


def _item(**kw) -> Item:
    base = {
        "id": "n1",
        "source": "reuters",
        "title": "Fed signals slower cuts",
        "summary": "演示摘要",
        "link": "https://example.test/1",
        "published": "2026-12-14",
    }
    base.update(kw)
    return Item(**base)


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "t.db")


def test_insert_counts_only_new(store):
    assert store.upsert_items([_item()]) == 1
    assert store.upsert_items([_item()]) == 0  # 内容没变：不算新增


def test_title_update_persists(store):
    store.upsert_items([_item()])
    store.upsert_items([_item(title="Fed signals slower cuts (updated)")])
    assert store.recent(days=45)[0].title == "Fed signals slower cuts (updated)"


def test_summary_backfill_persists(store):
    store.upsert_items([_item(summary="")])
    store.upsert_items([_item(summary="后来补上的摘要")])
    assert store.recent(days=45)[0].summary == "后来补上的摘要"


def test_fts_follows_update(store):
    store.upsert_items([_item(title="fed cuts rates")])
    assert len(store.search_fts("rates")) == 1
    store.upsert_items([_item(title="ECB holds rates")])
    # 新标题的词能搜到，旧标题独有的词搜不到
    assert len(store.search_fts("ECB")) == 1
    assert store.search_fts("fed") == []


def test_link_update_persists(store):
    store.upsert_items([_item()])
    store.upsert_items([_item(link="https://example.test/canonical")])
    assert store.recent(days=45)[0].link == "https://example.test/canonical"
