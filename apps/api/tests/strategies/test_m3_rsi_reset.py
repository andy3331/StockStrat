"""Tests for M3 - RSI Reset strategy (V2)."""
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
from app.services.strategies.m3_rsi_reset import RsiResetStrategy

from .conftest import make_scan_context


def _m3_bars(*, trigger: bool = True) -> dict[str, pd.DataFrame]:
    rows = []
    price = 100.0
    start = datetime(2024, 1, 1, tzinfo=UTC)
    for i in range(230):
        if i < 210:
            open_ = price
            low = open_ - 0.9
            high = open_ + 1.4
            close = open_ + 0.42
        elif i < 223:
            open_ = price
            low = open_ - 0.48
            high = open_ + 0.28
            close = open_ - 0.13
        elif i < 229:
            open_ = price
            low = open_ - 0.24
            high = open_ + 0.56
            close = open_ + 0.20
        else:
            open_ = price - 0.10
            low = open_ - 0.35
            high = open_ + 0.95
            close = open_ + (0.72 if trigger else 0.18)
        rows.append(
            {
                "timestamp": start + timedelta(days=i),
                "open": open_,
                "high": max(high, close + 0.04),
                "low": min(low, open_ - 0.04),
                "close": close,
                "volume": 1_000_000 + (i % 6) * 45_000,
            }
        )
        price = close + 0.10

    bars = pd.DataFrame(rows)
    indicators = calculate_indicators(bars, timeframe="1d")
    prior_high = float(indicators["high"].iloc[-2])
    if trigger:
        bars.loc[bars.index[-1], ["close", "high"]] = [prior_high + 0.45, prior_high + 0.62]
    else:
        bars.loc[bars.index[-1], ["close", "high"]] = [prior_high - 0.05, prior_high + 0.10]
    return {"1d": bars}


def test_m3_triggers_on_rsi_turn_up_after_reset():
    ctx = make_scan_context(bars_by_tf=_m3_bars(trigger=True))
    result = RsiResetStrategy().evaluate(ctx)

    assert result.triggered is True
    assert result.stop < result.entry
    assert result.target1 > result.entry
    assert result.target2 > result.target1
    assert result.features["rsi_reset_min"] >= 38
    assert 0 <= result.setup_quality <= 15


def test_m3_skips_when_close_does_not_clear_prior_bar_high():
    ctx = make_scan_context(bars_by_tf=_m3_bars(trigger=False))
    result = RsiResetStrategy().evaluate(ctx)

    assert result.triggered is False
    assert any("prior bar's high" in reason.detail.lower() for reason in result.reasoning)


def test_m3_metrics_within_documented_ranges():
    ctx = make_scan_context(bars_by_tf=_m3_bars(trigger=True))
    result = RsiResetStrategy().evaluate(ctx)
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
