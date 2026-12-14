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


class TestScoreStatisticsHygiene:
    """统计层不能信任调用方给的概率。

    备忘是模型写的，真出现过 140 和 -20 这种概率；不夹到 [0,1] 的话，可靠性
    曲线会印出 predicted=-0.2 / 1.4 这种不可能的数，Brier 也被虚高。
    """

    def test_out_of_range_probs_are_clamped(self):
        from geointel.core.forecast import Resolution, calibration_table

        table = calibration_table(
            [Resolution("n", 0, -20, observed=0.0), Resolution("m", 0, 140, observed=0.0)]
        )
        assert all(0.0 <= row["predicted"] <= 1.0 for row in table), table

    def test_brier_is_clamped(self):
        from geointel.core.forecast import Resolution

        assert Resolution("x", 0, 140, observed=0.0).brier == 1.0
        assert Resolution("y", 0, -50, observed=0.0).brier == 0.0

    def test_decomposition_identity_holds(self):
        from geointel.core.forecast import Resolution, brier_decomposition

        rows = [
            Resolution(f"f{i}", 1 if i % 3 else 0, 20 + i * 7, observed=float(i % 3 == 0))
            for i in range(10)
        ]
        d = brier_decomposition(rows)
        # 分桶近似会留下残差，所以显式带上 binning 项：三项 + 残差必须闭合
        total = d["reliability"] - d["resolution"] + d["uncertainty"] + d["binning"]
        assert abs(total - d["brier"]) < 1e-3, d
