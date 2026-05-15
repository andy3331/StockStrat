"""Tests for M6 - Daily Demand Zone strategy (V2)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd

from app.services.features import (
    MAX_HISTORICAL_STRATEGY_PERFORMANCE,
    MAX_MARKET_CONTEXT,
    MAX_RECENT_BIAS,
    MAX_RISK_REWARD,
    MAX_SETUP_QUALITY,
    MAX_TREND_ALIGNMENT,
    MAX_VOLUME_CONFIRMATION,
    compute_all_metrics,
)
from app.services.strategies.m6_daily_demand_zone import DailyDemandZoneStrategy

from .conftest import make_scan_context


def _m6_bars(*, reclaim: bool = True, rel_vol_mult: float = 1.6) -> dict[str, pd.DataFrame]:
    rows = []
    price = 100.0
    start = datetime(2024, 1, 1, tzinfo=UTC)
    for i in range(68):
        if i < 50:
            open_ = price
            low = open_ - 0.45
            high = open_ + 0.75
            close = open_ + 0.22
        elif i < 53:
            open_ = price
            low = open_ - 0.18
            high = open_ + 0.22
            close = open_ - 0.01
        elif i == 53:
            open_ = price
            low = open_ - 0.16
            high = open_ + 2.65
            close = open_ + 2.28
        elif i < 60:
            open_ = price
            low = open_ - 0.30
            high = open_ + 0.55
            close = open_ + 0.14
        elif i < 67:
            open_ = price
            low = open_ - 0.80
            high = open_ + 0.28
            close = open_ - 0.18
        else:
            open_ = price - 0.10
            low = open_ - 0.22
            high = open_ + 1.10
            close = open_ + (0.94 if reclaim else 0.20)
        rows.append(
            {
                "timestamp": start + timedelta(days=i),
                "open": open_,
                "high": max(high, close + 0.04),
                "low": min(low, open_ - 0.04),
                "close": close,
                "volume": 1_000_000 + (i % 7) * 40_000,
            }
        )
        price = close + 0.06

    bars = pd.DataFrame(rows)
    bars.loc[bars.index[-1], "volume"] = int(float(bars["volume"].iloc[-20:].mean()) * rel_vol_mult)
    bars.loc[bars.index[-3:], ["open", "high", "low", "close"]] = [
        [115.30, 115.58, 114.22, 114.62],
        [114.68, 114.92, 114.02, 114.28],
        [114.24, 115.10 if reclaim else 114.52, 114.06, 114.82 if reclaim else 114.26],
    ]
    return {"1d": bars}


def test_m6_triggers_on_daily_zone_reclaim():
    ctx = make_scan_context(bars_by_tf=_m6_bars(reclaim=True, rel_vol_mult=1.7))
    result = DailyDemandZoneStrategy().evaluate(ctx)

    assert result.triggered is True
    assert result.stop < result.entry
    assert result.target1 > result.entry
    assert result.target2 > result.target1
    assert result.features["zone_high"] > result.features["zone_low"]
    assert 0 <= result.setup_quality <= 15


def test_m6_skips_when_close_does_not_reclaim_zone_high():
    ctx = make_scan_context(bars_by_tf=_m6_bars(reclaim=False, rel_vol_mult=1.7))
    result = DailyDemandZoneStrategy().evaluate(ctx)

    assert result.triggered is False
    assert any("zone-high" in reason.detail.lower() for reason in result.reasoning)


def test_m6_metrics_within_documented_ranges():
    ctx = make_scan_context(bars_by_tf=_m6_bars(reclaim=True, rel_vol_mult=1.7))
    result = DailyDemandZoneStrategy().evaluate(ctx)
    assert result.triggered is True

    metrics = compute_all_metrics(
        ctx,
        setup_quality=result.setup_quality,
        entry=result.entry,
        stop=result.stop,
        target1=result.target1,
        target2=result.target2,
    )

    assert 0 <= metrics["trend_alignment"] <= MAX_TREND_ALIGNMENT
    assert 0 <= metrics["volume_confirmation"] <= MAX_VOLUME_CONFIRMATION
    assert 0 <= metrics["setup_quality"] <= MAX_SETUP_QUALITY
    assert 0 <= metrics["risk_reward"] <= MAX_RISK_REWARD
    assert 0 <= metrics["recent_bias"] <= MAX_RECENT_BIAS
    assert 0 <= metrics["market_context"] <= MAX_MARKET_CONTEXT
    assert 0 <= metrics["historical_strategy_performance"] <= MAX_HISTORICAL_STRATEGY_PERFORMANCE
