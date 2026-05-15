"""Tests for M4 - Daily Bull Flag strategy (V2)."""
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
from app.services.strategies.m4_daily_bull_flag import DailyBullFlagStrategy

from .conftest import make_scan_context


def _m4_bars(*, breakout: bool = True, rel_vol_mult: float = 1.7) -> dict[str, pd.DataFrame]:
    rows = []
    price = 100.0
    start = datetime(2024, 1, 1, tzinfo=UTC)
    for i in range(60):
        if i < 44:
            open_ = price
            low = open_ - 0.9
            high = open_ + 1.3
            close = open_ + 0.38
        elif i < 50:
            open_ = price
            low = open_ - 1.0
            high = open_ + 2.0
            close = open_ + 1.6
        elif i < 56:
            open_ = price
            low = open_ - 0.7
            high = open_ + 0.8
            close = open_ - 0.08
        elif i < 59:
            open_ = price
            low = open_ - 0.5
            high = open_ + 0.7
            close = open_ + 0.04
        else:
            open_ = price - 0.10
            low = open_ - 0.4
            high = open_ + 1.2
            close = open_ + (0.92 if breakout else 0.22)
        rows.append(
            {
                "timestamp": start + timedelta(days=i),
                "open": open_,
                "high": max(high, close + 0.04),
                "low": min(low, open_ - 0.04),
                "close": close,
                "volume": 1_000_000 + (i % 6) * 50_000,
            }
        )
        price = close + 0.08

    bars = pd.DataFrame(rows)
    bars.loc[bars.index[44:50], "volume"] = [1_850_000, 1_950_000, 2_050_000, 2_100_000, 2_150_000, 2_200_000]
    bars.loc[bars.index[50:59], "volume"] = [760_000, 720_000, 700_000, 680_000, 660_000, 640_000, 620_000, 600_000, 590_000]
    bars.loc[bars.index[-1], "volume"] = int(float(bars["volume"].iloc[-20:].mean()) * rel_vol_mult)
    return {"1d": bars}


def test_m4_triggers_on_daily_flag_breakout():
    ctx = make_scan_context(bars_by_tf=_m4_bars(breakout=True, rel_vol_mult=1.8))
    result = DailyBullFlagStrategy().evaluate(ctx)

    assert result.triggered is True
    assert result.stop < result.entry
    assert result.target1 > result.entry
    assert result.target2 > result.target1
    assert result.features["flag_length"] >= 3
    assert 0 <= result.setup_quality <= 15


def test_m4_skips_when_close_does_not_clear_flag_high():
    ctx = make_scan_context(bars_by_tf=_m4_bars(breakout=False, rel_vol_mult=1.8))
    result = DailyBullFlagStrategy().evaluate(ctx)

    assert result.triggered is False
    assert any("flag-high" in reason.detail.lower() for reason in result.reasoning)


def test_m4_metrics_within_documented_ranges():
    ctx = make_scan_context(bars_by_tf=_m4_bars(breakout=True, rel_vol_mult=1.8))
    result = DailyBullFlagStrategy().evaluate(ctx)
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
