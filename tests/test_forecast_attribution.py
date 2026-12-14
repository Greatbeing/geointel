"""子预测归属与结算健壮性。

回归用例：
1. id 归属——结算结果按 id 前缀归回台账时，光秃秃的 "f1" 会归错账，
   而 fed-path 与 fed-path-90d 这种同前缀 slug 会互相误吃。
2. settle 遇到脏日期不能把整轮结算炸掉——到期对账是闭环的最后一步。
"""

from __future__ import annotations

from datetime import date

from geointel.core.forecast import extract_forecasts, settle
from geointel.core.models import Forecast


def _memo(slug: str, *ids: str | None) -> dict:
    return {
        "slug": slug,
        "forecasts": [
            {
                "id": i,
                "question": f"q-{i}",
                "prob": 60,
                "resolution": {
                    "series": "us10y",
                    "op": ">=",
                    "value": 4.0,
                    "date": "2026-12-01",
                },
            }
            for i in ids
        ],
    }


class TestForecastIdAttribution:
    def test_id_gets_memo_prefix(self):
        fs = extract_forecasts(_memo("fed-path", "f1"), "fed-path")
        assert fs[0].id == "fed-path-f1"
        assert fs[0].memo_slug == "fed-path"

    def test_already_prefixed_id_is_kept(self):
        # 既有台账用的是 fed-path-1 这种键，不能因为重构把历史键改掉
        fs = extract_forecasts(_memo("fed-path", "fed-path-1"), "fed-path")
        assert fs[0].id == "fed-path-1"

    def test_similar_slugs_do_not_collide(self):
        a = extract_forecasts(_memo("fed-path", None), "fed-path")
        b = extract_forecasts(_memo("fed-path-90d", None), "fed-path-90d")
        assert {f.memo_slug for f in a} == {"fed-path"}
        assert {f.memo_slug for f in b} == {"fed-path-90d"}
        assert a[0].id != b[0].id


class TestSettleRobustness:
    def _history(self, _series):
        return [("2026-12-01", 4.2)]

    def test_dirty_date_does_not_crash(self):
        # 带尾缀的脏日期：记「无法结算」，不能抛异常
        bad = Forecast(
            id="x-1",
            question="q",
            prob=50,
            series="us10y",
            op=">=",
            value=4.0,
            date="not-a-date",
        )
        out = settle([bad], self._history, today=date(2026, 12, 14))
        assert out and out[0].outcome is None
        assert out[0].note

    def test_iso_datetime_accepted(self):
        f = Forecast(
            id="x-2",
            question="q",
            prob=60,
            series="us10y",
            op=">=",
            value=4.0,
            date="2026-12-01T00:00:00",
        )
        # today 与序列最新值相差 3 天，不触发 STALE_DAYS=7 的陈旧判定
        out = settle([f], self._history, today=date(2026, 12, 4))
        assert out[0].outcome == 1

    def test_bad_series_date_is_unresolved(self):
        f = Forecast(
            id="x-3",
            question="q",
            prob=60,
            series="us10y",
            op=">=",
            value=4.0,
            date="2026-12-01",
        )
        out = settle([f], lambda _s: [("garbage", 4.2)], today=date(2026, 12, 14))
        assert out[0].outcome is None
