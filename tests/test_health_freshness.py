"""健康检查的「新鲜度」判断。

回归用例：原来只看 items 的 fetched，而 upsert 会无视 Item.fetched、统一盖上
入库时刻。后果是回填的历史数据全被当成「刚刚抓取」，一个停更 30 天的源会被报成 ok。
现在：insert 尊重调用方给的 fetched，且新鲜度优先看采集水位（最近一次成功抓取）。
"""

from __future__ import annotations

from datetime import timedelta

from geointel.core.models import Item
from geointel.core.store import Store, iso, now_utc
from geointel.observability.health import check_freshness


def _item(i: str, source: str, when) -> Item:
    return Item(
        id=i,
        source=source,
        title=f"t-{i}",
        summary="",
        link=f"https://x/{i}",
        published=iso(when),
        fetched=iso(when),
    )


class TestFreshness:
    def test_backfilled_old_data_is_not_fresh(self, tmp_path):
        store = Store(tmp_path / "h.db")
        old = now_utc() - timedelta(days=30)
        store.upsert_items([_item("o1", "a", old)])
        check = check_freshness(store)
        assert check.status != "ok", check.detail

    def test_watermark_marks_source_fresh(self, tmp_path):
        store = Store(tmp_path / "h.db")
        store.upsert_items([_item("n1", "b", now_utc())])
        store.set_watermark("b", "etag", ok=True)
        assert check_freshness(store).status == "ok"

    def test_fetched_is_preserved_on_insert(self, tmp_path):
        """入库不能改写 fetched —— 否则回填数据永远显示为「刚刚抓取」。"""
        store = Store(tmp_path / "h.db")
        old = now_utc() - timedelta(days=30)
        store.upsert_items([_item("o1", "a", old)])
        row = store.connect().execute("SELECT fetched FROM items WHERE id='o1'").fetchone()
        assert row[0][:10] == iso(old)[:10]
