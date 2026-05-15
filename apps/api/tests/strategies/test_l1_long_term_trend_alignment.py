"""Tests for L1 - Long-Term Trend Alignment strategy (V2)."""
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
from app.services.strategies.l1_long_term_trend_alignment import LongTermTrendAlignmentStrategy

from .conftest import make_scan_context, synth_uptrending_daily


def _l1_stock_bars(*, breakout: bool = True, weak_rs: bool = False) -> pd.DataFrame:
    rows = []
    price = 100.0
    start = datetime(2024, 1, 1, tzinfo=UTC)
    for i in range(260):
        if i < 230:
            drift = 0.32 if not weak_rs else 0.18
            open_ = price
            low = open_ - 0.9
            high = open_ + 1.25
            close = open_ + drift
        elif i < 255:
            drift = 0.16 if not weak_rs else 0.08
            open_ = price
            low = open_ - 0.65
            high = open_ + 0.95
            close = open_ + drift
        else:
            open_ = price
            low = open_ - 0.55
            high = open_ + 0.9
            close = open_ + (0.36 if breakout else 0.06)
        rows.append(
            {
                "timestamp": start + timedelta(days=i),
                "open": open_,
                "high": max(high, close + 0.05),
                "low": min(low, open_ - 0.05),
                "close": close,
                "volume": 1_100_000 + (i % 6) * 45_000,
            }
        )
        price = close + 0.12

    bars = pd.DataFrame(rows)
    prior_5_high = float(bars["high"].iloc[-6:-1].max())
    if breakout:
        bars.loc[bars.index[-1], ["close", "high"]] = [prior_5_high + 0.55, prior_5_high + 0.82]
    else:
        bars.loc[bars.index[-1], ["close", "high"]] = [prior_5_high - 0.08, prior_5_high + 0.12]
    return bars


def test_l1_triggers_on_breakout_with_positive_relative_strength():
    bars = _l1_stock_bars(breakout=True, weak_rs=False)
    benchmark = synth_uptrending_daily(n=280, start_price=95.0, drift=0.20)
    ctx = make_scan_context(bars_by_tf={"1d": bars}, benchmark_bars=benchmark)

    result = LongTermTrendAlignmentStrategy().evaluate(ctx)

    assert result.triggered is True
    assert result.stop < result.entry
    assert result.target1 > result.entry
    assert result.target2 > result.target1
    assert result.features["rs_excess_6mo"] > 0
    assert result.features["trigger_level"] > 0


def test_l1_skips_when_close_does_not_clear_prior_five_day_high():
    bars = _l1_stock_bars(breakout=False, weak_rs=False)
    benchmark = synth_uptrending_daily(n=280, start_price=95.0, drift=0.20)
    ctx = make_scan_context(bars_by_tf={"1d": bars}, benchmark_bars=benchmark)

    result = LongTermTrendAlignmentStrategy().evaluate(ctx)

    assert result.triggered is False
    assert any("5-day high" in reason.detail.lower() for reason in result.reasoning)


def test_l1_metrics_within_documented_ranges():
    bars = _l1_stock_bars(breakout=True, weak_rs=False)
    benchmark = synth_uptrending_daily(n=280, start_price=95.0, drift=0.20)
    ctx = make_scan_context(bars_by_tf={"1d": bars}, benchmark_bars=benchmark)
    result = LongTermTrendAlignmentStrategy().evaluate(ctx)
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
