"""预测结算与校准测试（对齐 v1 forecast.py 语义 + v2 新增强化）。"""

from __future__ import annotations

from datetime import date

import pytest

from geointel.core.forecast import (
    STALE_DAYS,
    backtest,
    brier,
    brier_decomposition,
    calibration_table,
    extract_forecasts,
    normalize,
    settle,
)
from geointel.core.models import Forecast


def _f(fid="f1", prob=70.0, op=">=", value=4.0, when="2026-12-01"):
    return Forecast(id=fid, question="q", prob=prob, series="DGS10", op=op, value=value, date=when)


class TestNormalize:
    def test_valid(self):
        f = normalize(
            {
                "id": "x",
                "question": "q",
                "prob": 60,
                "resolution": {"series": "DGS10", "op": ">=", "value": 4.0, "date": "2026-12-01"},
            }
        )
        assert f and f.prob == 60 and f.series == "DGS10"

    def test_missing_resolution(self):
        assert normalize({"id": "x", "prob": 60}) is None

    def test_bad_op(self):
        assert (
            normalize(
                {
                    "prob": 60,
                    "resolution": {"series": "s", "op": "~=", "value": 1, "date": "2026-01-01"},
                }
            )
            is None
        )

    def test_prob_clamped(self):
        f = normalize(
            {
                "prob": 150,
                "resolution": {"series": "s", "op": ">", "value": 1, "date": "2026-01-01"},
            }
        )
        assert f and f.prob == 100.0

    def test_prob_not_number(self):
        assert (
            normalize(
                {
                    "prob": "abc",
                    "resolution": {"series": "s", "op": ">", "value": 1, "date": "2026-01-01"},
                }
            )
            is None
        )

    def test_autoid(self):
        f = normalize(
            {
                "prob": 50,
                "resolution": {"series": "s", "op": ">", "value": 1, "date": "2026-01-01"},
            },
            "memo-a",
            3,
        )
        assert f and f.id == "memo-a-3"

    def test_extract_from_memo(self):
        memo = {
            "forecasts": [
                {
                    "id": "a",
                    "prob": 60,
                    "resolution": {"series": "s", "op": ">", "value": 1, "date": "2026-01-01"},
                },
                {"id": "b", "prob": 60},  # 无效，跳过
            ]
        }
        assert len(extract_forecasts(memo, "m")) == 1


class TestSettle:
    HIST = [("2026-11-28", 3.9), ("2026-12-01", 4.1), ("2026-12-02", 4.2), ("2026-12-08", 4.15)]

    def test_true_outcome(self):
        r = settle([_f(value=4.0)], lambda s: self.HIST, today=date(2026, 12, 10))[0]
        assert r.outcome == 1 and r.observed == 4.1
        assert r.brier == pytest.approx((0.7 - 1) ** 2)

    def test_false_outcome(self):
        r = settle([_f(value=4.5)], lambda s: self.HIST, today=date(2026, 12, 10))[0]
        assert r.outcome == 0

    def test_not_yet_due_skipped(self):
        assert settle([_f(when="2027-06-01")], lambda s: self.HIST, today=date(2026, 12, 10)) == []

    def test_no_series_unresolved(self):
        r = settle([_f()], lambda s: [], today=date(2026, 12, 10))[0]
        assert r.outcome is None and "no series" in r.note

    def test_stale_series_unresolved(self):
        stale = [("2026-01-01", 4.5)]
        r = settle([_f()], lambda s: stale, today=date(2026, 12, 10))[0]
        assert r.outcome is None and r.note == "stale series"

    def test_no_observation_after_date(self):
        # 序列最新值在目标日之前，且序列本身不算陈旧
        hist = [("2026-11-25", 4.5)]
        r = settle([_f(when="2026-11-26")], lambda s: hist, today=date(2026, 11, 27))[0]
        assert r.outcome is None and "no observation" in r.note

    def test_no_lookahead(self):
        """目标日之前的值不得用于结算（防前视偏差）。"""
        hist = [("2026-11-01", 9.9), ("2026-12-01", 4.5)]
        r = settle([_f(value=4.0)], lambda s: hist, today=date(2026, 12, 3))[0]
        assert r.observed == 4.5

    def test_ops_all(self):
        for op, expect in ((">", 1), (">=", 1), ("<", 0), ("<=", 0), ("==", 0)):
            r = settle([_f(op=op, value=4.0)], lambda s: self.HIST, today=date(2026, 12, 10))[0]
            assert r.outcome == expect, op

    def test_bad_date_resolution_unresolved(self):
        r = settle([_f(when="not-a-date")], lambda s: self.HIST, today=date(2026, 12, 10))[0]
        assert r.outcome is None

    def test_stale_days_constant(self):
        assert STALE_DAYS == 7


class TestCalibration:
    def test_brier_empty(self):
        assert brier([]) is None

    def test_brier_perfect(self):
        from geointel.core.forecast import Resolution

        rs = [Resolution("a", 1, 100.0), Resolution("b", 0, 0.0)]
        assert brier(rs) == 0.0

    def test_brier_coinflip(self):
        from geointel.core.forecast import Resolution

        rs = [Resolution("a", 1, 50.0)] * 4
        assert brier(rs) == pytest.approx(0.25)

    def test_decomposition_identity(self):
        from geointel.core.forecast import Resolution

        rs = [
            Resolution("a", 1, 80.0),
            Resolution("b", 0, 70.0),
            Resolution("c", 1, 55.0),
            Resolution("d", 0, 20.0),
        ]
        d = brier_decomposition(rs)
        # Brier ≈ Rel - Res + Unc（桶口径，允许小误差）
        assert abs(d["brier"] - (d["reliability"] - d["resolution"] + d["uncertainty"])) < 0.15

    def test_decomposition_empty(self):
        assert brier_decomposition([])["n"] == 0

    def test_calibration_table_bins(self):
        from geointel.core.forecast import Resolution

        rs = [Resolution("a", 1, 95.0), Resolution("b", 0, 5.0)]
        table = calibration_table(rs)
        assert len(table) == 2
        assert {r["bin"] for r in table} == {"0-10%", "90-100%"}

    def test_calibration_skips_unresolved(self):
        from geointel.core.forecast import Resolution

        assert calibration_table([Resolution("a", None, 50.0)]) == []

    def test_backtest(self):
        ledger = [
            {
                "slug": "m1",
                "forecasts": [
                    {
                        "id": "m1-0",
                        "prob": 70,
                        "resolution": {
                            "series": "S",
                            "op": ">=",
                            "value": 4.0,
                            "date": "2026-12-01",
                        },
                    }
                ],
            }
        ]
        out = backtest(ledger, lambda s: TestSettle.HIST)
        assert out["total"] == 1 and out["settled"] == 1 and out["brier"] is not None
