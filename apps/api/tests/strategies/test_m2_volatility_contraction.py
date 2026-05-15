"""Tests for M2 - Volatility Contraction Breakout strategy (V2)."""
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
from app.services.indicators import calculate_indicators
from app.services.strategies.m2_volatility_contraction import VolatilityContractionBreakoutStrategy

from .conftest import make_scan_context


def _m2_bars(*, breakout: bool = True, rel_vol_mult: float = 2.0) -> dict[str, pd.DataFrame]:
    rows = []
    price = 100.0
    start = datetime(2024, 1, 1, tzinfo=UTC)
    for i in range(260):
        if i < 220:
            drift = 0.35 + (0.04 if i % 5 == 0 else 0.0)
            open_ = price
            low = open_ - 1.2
            high = open_ + 1.6
            close = open_ + drift
        elif i < 252:
            drift = 0.12 if i % 3 else 0.04
            open_ = price
            low = open_ - 0.55
            high = open_ + 0.65
            close = open_ + drift
        elif i < 259:
            drift = 0.06 if i % 2 == 0 else 0.03
            open_ = price
            low = open_ - 0.22
            high = open_ + 0.28
            close = open_ + drift
        else:
            open_ = price + 0.10
            low = open_ - 0.06
            high = open_ + 0.28
            close = high - 0.04 if breakout else open_ + 0.08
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
        price = close + 0.04

    bars = pd.DataFrame(rows)
    bars.loc[bars.index[-1], "volume"] = int(float(bars["volume"].iloc[-20:].mean()) * rel_vol_mult)
    indicators = calculate_indicators(bars, timeframe="1d")
    prior_7_high = float(indicators["high"].iloc[-8:-1].max())
    if breakout:
        bars.loc[bars.index[-1], ["open", "low", "close", "high"]] = [
            prior_7_high + 0.04,
            prior_7_high - 0.02,
            prior_7_high + 0.18,
            prior_7_high + 0.24,
        ]
    else:
        bars.loc[bars.index[-1], ["open", "low", "close", "high"]] = [
            prior_7_high - 0.08,
            prior_7_high - 0.14,
            prior_7_high - 0.04,
            prior_7_high + 0.01,
        ]
    return {"1d": bars}


def test_m2_triggers_on_nr7_breakout_from_squeeze():
    ctx = make_scan_context(bars_by_tf=_m2_bars(breakout=True, rel_vol_mult=2.1))
    result = VolatilityContractionBreakoutStrategy().evaluate(ctx)

    assert result.triggered is True
    assert result.stop < result.entry
    assert result.target1 > result.entry
    assert result.target2 > result.target1
    assert result.features["prior_7_high"] > 0
    assert 0 <= result.setup_quality <= 15


def test_m2_skips_when_close_does_not_break_prior_seven_bar_high():
    ctx = make_scan_context(bars_by_tf=_m2_bars(breakout=False, rel_vol_mult=2.1))
    result = VolatilityContractionBreakoutStrategy().evaluate(ctx)

    assert result.triggered is False
    assert any("prior 7-bar high" in reason.detail.lower() for reason in result.reasoning)


def test_m2_metrics_within_documented_ranges():
    ctx = make_scan_context(bars_by_tf=_m2_bars(breakout=True, rel_vol_mult=2.1))
    result = VolatilityContractionBreakoutStrategy().evaluate(ctx)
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
