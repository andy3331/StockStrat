"""Tests for L2 - Relative Strength Pullback strategy (V2)."""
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
from app.services.strategies.l2_relative_strength_pullback import RelativeStrengthPullbackStrategy

from .conftest import make_scan_context, synth_uptrending_daily


def _l2_stock_bars(*, trigger: bool = True, broken_pullback: bool = False) -> pd.DataFrame:
    rows = []
    price = 100.0
    start = datetime(2024, 1, 1, tzinfo=UTC)
    for i in range(254):
        open_ = price
        low = open_ - 0.9
        high = open_ + 1.3
        close = open_ + 0.40
        rows.append(
            {
                "timestamp": start + timedelta(days=i),
                "open": open_,
                "high": max(high, close + 0.05),
                "low": min(low, open_ - 0.05),
                "close": close,
                "volume": 1_250_000 + (i % 7) * 35_000,
            }
        )
        price = close + 0.18

    bars = pd.DataFrame(rows)
    pullback_rows = pd.DataFrame(
        [
            (237.8, 239.0, 235.2, 236.4),
            (236.5, 237.2, 234.8, 235.8),
            (235.9, 236.3, 231.4 if broken_pullback else 233.9, 229.4 if broken_pullback else 234.9),
            (235.0, 236.0, 233.7, 234.8),
            (234.9, 237.1, 234.1, 236.3),
            (236.4, 238.7 if trigger else 237.0, 235.8, 238.0 if trigger else 236.8),
        ],
        columns=["open", "high", "low", "close"],
        index=bars.index[-6:],
    )
    bars.loc[bars.index[-6:], ["open", "high", "low", "close"]] = pullback_rows.to_numpy()
    bars.loc[bars.index[-12:-6], "volume"] = 1_650_000
    bars.loc[bars.index[-6:-1], "volume"] = [980_000, 940_000, 910_000, 890_000, 870_000]
    bars.loc[bars.index[-1], "volume"] = 1_700_000
    return bars


def test_l2_triggers_on_fifty_sma_pullback_reclaim():
    bars = _l2_stock_bars(trigger=True, broken_pullback=False)
    benchmark = synth_uptrending_daily(n=280, start_price=95.0, drift=0.24)
    ctx = make_scan_context(bars_by_tf={"1d": bars}, benchmark_bars=benchmark)

    result = RelativeStrengthPullbackStrategy().evaluate(ctx)

    assert result.triggered is True
    assert result.stop < result.entry
    assert result.target1 > result.entry
    assert result.target2 > result.target1
    assert result.features["rs_excess_6mo"] >= 0.05
    assert result.features["pullback_duration"] >= 1


def test_l2_skips_when_pullback_closes_below_fifty_sma():
    bars = _l2_stock_bars(trigger=True, broken_pullback=True)
    benchmark = synth_uptrending_daily(n=280, start_price=95.0, drift=0.24)
    ctx = make_scan_context(bars_by_tf={"1d": bars}, benchmark_bars=benchmark)

    result = RelativeStrengthPullbackStrategy().evaluate(ctx)

    assert result.triggered is False
    assert any("50 sma" in reason.detail.lower() for reason in result.reasoning)


def test_l2_metrics_within_documented_ranges():
    bars = _l2_stock_bars(trigger=True, broken_pullback=False)
    benchmark = synth_uptrending_daily(n=280, start_price=95.0, drift=0.24)
    ctx = make_scan_context(bars_by_tf={"1d": bars}, benchmark_bars=benchmark)
    result = RelativeStrengthPullbackStrategy().evaluate(ctx)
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
