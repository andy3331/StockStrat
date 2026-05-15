"""Unit tests for the centralized feature pipeline.

These tests guard against the failure mode that makes the scoring system fake:
metric values that don't actually vary based on chart data.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from app.models.enums import Horizon, StrategyType
from app.services.features import (
    MAX_HISTORICAL_STRATEGY_PERFORMANCE,
    MAX_MARKET_CONTEXT,
    MAX_RECENT_BIAS,
    MAX_RISK_REWARD,
    MAX_SETUP_QUALITY,
    MAX_TREND_ALIGNMENT,
    MAX_VOLUME_CONFIRMATION,
    compute_all_metrics,
    compute_historical_strategy_performance,
    compute_market_context,
    compute_recent_bias,
    compute_risk_reward,
    compute_trend_alignment,
    compute_volume_confirmation,
)
from app.services.indicators import calculate_indicators
from app.services.strategy_types import (
    MarketRegime,
    ScanContext,
    StrategyHistory,
    TrendRegime,
    VolatilityRegime,
)


def _bull_indicators(n: int = 80) -> pd.DataFrame:
    """Synthesize an uptrending daily frame: close climbs, volume rises slightly."""
    rows = []
    for i in range(n):
        price = 100 + i * 0.5
        rows.append(
            {
                "timestamp": pd.Timestamp("2025-01-01", tz="UTC") + pd.Timedelta(days=i),
                "open": price,
                "high": price + 1.2,
                "low": price - 0.8,
                "close": price + 0.5,
                "volume": 1_000_000 + i * 5_000,
            }
        )
    return calculate_indicators(pd.DataFrame(rows), timeframe="1d")


def _flat_indicators(n: int = 80) -> pd.DataFrame:
    """Sideways frame: same price, same volume."""
    rows = []
    for i in range(n):
        rows.append(
            {
                "timestamp": pd.Timestamp("2025-01-01", tz="UTC") + pd.Timedelta(days=i),
                "open": 100,
                "high": 100.5,
                "low": 99.5,
                "close": 100,
                "volume": 1_000_000,
            }
        )
    return calculate_indicators(pd.DataFrame(rows), timeframe="1d")


def _make_ctx(daily_indicators: pd.DataFrame, *, regime: MarketRegime | None = None,
              history: StrategyHistory | None = None) -> ScanContext:
    bars = pd.DataFrame({"close": daily_indicators["close"], "high": daily_indicators["high"],
                         "low": daily_indicators["low"], "open": daily_indicators["open"],
                         "volume": daily_indicators["volume"], "timestamp": daily_indicators["timestamp"]})
    if regime is None:
        regime = MarketRegime(
            trend=TrendRegime.BULL,
            volatility=VolatilityRegime.NORMAL,
            breadth_pct_above_50sma=65.0,
            spy_above_200sma=True,
            spy_50_200_slope_positive=True,
            vix_level=15.0,
            score=8.0,
        )
    if history is None:
        history = StrategyHistory.empty()
    return ScanContext(
        symbol="AAPL",
        horizon=Horizon.MEDIUM,
        now=datetime.now(UTC),
        bars={"1d": bars},
        indicators={"1d": daily_indicators},
        benchmark_bars=bars.copy(),
        benchmark_indicators=daily_indicators.copy(),
        regime=regime,
        strategy_history=history,
        latest_market_price=float(daily_indicators["close"].iloc[-1]),
        data_age_minutes=5,
        data_source="alpaca",
    )


# ---------------------------------------------------------------------------
# trend_alignment
# ---------------------------------------------------------------------------


def test_trend_alignment_bullish_higher_than_flat():
    bull = _make_ctx(_bull_indicators())
    flat = _make_ctx(_flat_indicators())
    assert compute_trend_alignment(bull) > compute_trend_alignment(flat)


def test_trend_alignment_within_bounds():
    ctx = _make_ctx(_bull_indicators())
    assert 0 <= compute_trend_alignment(ctx) <= MAX_TREND_ALIGNMENT


# ---------------------------------------------------------------------------
# volume_confirmation
# ---------------------------------------------------------------------------


def test_volume_confirmation_responds_to_rel_volume():
    """Volume score must increase when the latest bar has elevated relative volume."""
    base = _bull_indicators()
    # Manually bump the latest bar's volume so rel_volume jumps.
    spike = base.copy()
    spike.loc[spike.index[-1], "volume"] *= 4
    spike.loc[spike.index[-1], "relative_volume"] = (
        spike.loc[spike.index[-1], "volume"] / spike.loc[spike.index[-1], "avg_volume_20"]
    )

    base_score = compute_volume_confirmation(_make_ctx(base))
    spike_score = compute_volume_confirmation(_make_ctx(spike))
    assert spike_score > base_score


def test_volume_confirmation_bounds():
    ctx = _make_ctx(_bull_indicators())
    assert 0 <= compute_volume_confirmation(ctx) <= MAX_VOLUME_CONFIRMATION


# ---------------------------------------------------------------------------
# risk_reward
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "rr1,expected_min,expected_max",
    [
        (0.5, 0, 2),    # below 1.0 → 0
        (1.2, 4, 6),    # 1.0..1.5 → 5
        (1.7, 7, 10),   # 1.5..2.0 → 9
        (2.5, 11, 14),  # 2.0..3.0 → 13
        (3.5, 13, 15),  # > 3.0 → 15
    ],
)
def test_risk_reward_buckets(rr1, expected_min, expected_max):
    entry = 100
    stop = 99
    target1 = entry + rr1 * (entry - stop)
    score = compute_risk_reward(entry, stop, target1, None)
    assert expected_min <= score <= expected_max


def test_risk_reward_zero_for_inverted_stop():
    assert compute_risk_reward(100, 101, 102, None) == 0.0


def test_risk_reward_atr_penalties():
    """Stop too tight relative to ATR should penalize."""
    base = compute_risk_reward(100, 99.95, 102, None, atr=2.0)  # risk = 0.05, atr% = 0.02 → too tight
    healthy = compute_risk_reward(100, 99, 102, None, atr=1.0)
    assert base < healthy


# ---------------------------------------------------------------------------
# recent_bias
# ---------------------------------------------------------------------------


def test_recent_bias_higher_for_uptrend():
    bull = _make_ctx(_bull_indicators())
    flat = _make_ctx(_flat_indicators())
    assert compute_recent_bias(bull) >= compute_recent_bias(flat)
    assert 0 <= compute_recent_bias(bull) <= MAX_RECENT_BIAS


# ---------------------------------------------------------------------------
# market_context
# ---------------------------------------------------------------------------


def test_market_context_bull_low_vol_high():
    regime = MarketRegime(
        trend=TrendRegime.BULL,
        volatility=VolatilityRegime.LOW,
        breadth_pct_above_50sma=70.0,
        spy_above_200sma=True,
        spy_50_200_slope_positive=True,
        vix_level=14.0,
        score=10.0,
    )
    score = compute_market_context(regime)
    assert score >= 8.0


def test_market_context_bear_shock_zero():
    regime = MarketRegime(
        trend=TrendRegime.BEAR,
        volatility=VolatilityRegime.SHOCK,
        breadth_pct_above_50sma=20.0,
        spy_above_200sma=False,
        spy_50_200_slope_positive=False,
        vix_level=45.0,
        score=0.0,
    )
    assert compute_market_context(regime) == 0.0


# ---------------------------------------------------------------------------
# historical_strategy_performance
# ---------------------------------------------------------------------------


def test_historical_strategy_performance_shrinks_with_small_sample():
    big_sample = StrategyHistory(sample_size=100, win_rate=70, avg_gain=2, avg_loss=-1, expectancy=0.5)
    small_sample = StrategyHistory(sample_size=4, win_rate=70, avg_gain=2, avg_loss=-1, expectancy=0.5)
    big = compute_historical_strategy_performance(big_sample)
    small = compute_historical_strategy_performance(small_sample)
    assert big > small  # shrinkage applied for small sample


def test_historical_strategy_performance_zero_for_empty():
    assert compute_historical_strategy_performance(StrategyHistory.empty()) == 0.0


# ---------------------------------------------------------------------------
# compute_all_metrics: invariant sanity
# ---------------------------------------------------------------------------


def test_compute_all_metrics_returns_complete_dict_with_in_range_values():
    ctx = _make_ctx(_bull_indicators())
    metrics = compute_all_metrics(ctx, setup_quality=12, entry=140, stop=138, target1=144, target2=146)

    expected_keys = {
        "trend_alignment", "volume_confirmation", "setup_quality",
        "risk_reward", "recent_bias", "market_context",
        "historical_strategy_performance",
    }
    assert set(metrics.keys()) == expected_keys
    assert 0 <= metrics["trend_alignment"] <= MAX_TREND_ALIGNMENT
    assert 0 <= metrics["volume_confirmation"] <= MAX_VOLUME_CONFIRMATION
    assert 0 <= metrics["setup_quality"] <= MAX_SETUP_QUALITY
    assert 0 <= metrics["risk_reward"] <= MAX_RISK_REWARD
    assert 0 <= metrics["recent_bias"] <= MAX_RECENT_BIAS
    assert 0 <= metrics["market_context"] <= MAX_MARKET_CONTEXT
    assert 0 <= metrics["historical_strategy_performance"] <= MAX_HISTORICAL_STRATEGY_PERFORMANCE


def test_setup_quality_clamped():
    ctx = _make_ctx(_bull_indicators())
    metrics = compute_all_metrics(ctx, setup_quality=999, entry=140, stop=138, target1=144, target2=None)
    assert metrics["setup_quality"] == MAX_SETUP_QUALITY
    metrics2 = compute_all_metrics(ctx, setup_quality=-5, entry=140, stop=138, target1=144, target2=None)
    assert metrics2["setup_quality"] == 0
