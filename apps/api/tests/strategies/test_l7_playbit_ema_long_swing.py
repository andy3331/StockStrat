"""Tests for L7 - PlayBit EMA Long-Term Swing strategy."""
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
from app.services.seed import INITIAL_STRATEGIES
from app.services.strategies import STRATEGY_REGISTRY
from app.services.strategies.l7_playbit_ema_long_swing import PlayBitEmaLongSwingStrategy
from app.models.enums import Horizon, StrategyType
from app.services.strategy_types import TrendRegime, VolatilityRegime, MarketRegime

from .conftest import make_scan_context, synth_uptrending_daily


def _playbit_bars(*, setup: str = "fresh_turn") -> pd.DataFrame:
    rows = []
    price = 100.0
    start = datetime(2024, 1, 1, tzinfo=UTC)
    for i in range(255):
        open_ = price
        low = open_ - 0.7
        high = open_ + 0.95
        close = open_ + 0.16
        rows.append(
            {
                "timestamp": start + timedelta(days=i),
                "open": open_,
                "high": max(high, close + 0.05),
                "low": min(low, open_ - 0.05),
                "close": close,
                "volume": 1_200_000 + (i % 6) * 45_000,
            }
        )
        price = close + 0.04

    bars = pd.DataFrame(rows)
    tail_index = bars.index[-5:]
    if setup == "fresh_turn":
        replacement = [
            (136.0, 136.6, 132.4, 132.9),
            (132.8, 133.4, 131.1, 131.8),
            (131.9, 132.8, 131.2, 132.2),
            (132.1, 133.0, 131.8, 132.4),
            (132.5, 140.2, 132.2, 139.4),
        ]
    elif setup == "reclaim":
        replacement = [
            (136.0, 136.8, 133.1, 133.8),
            (133.7, 134.2, 131.9, 132.3),
            (132.2, 133.0, 131.8, 132.0),
            (132.1, 138.5, 131.9, 138.1),
            (138.2, 139.8, 137.7, 139.2),
        ]
    elif setup == "neutral":
        replacement = [
            (135.8, 137.4, 135.1, 136.6),
            (136.5, 136.9, 133.7, 134.4),
            (134.4, 134.8, 133.0, 133.2),
            (133.2, 133.6, 132.0, 132.4),
            (132.4, 132.9, 131.9, 132.1),
        ]
    else:  # extended
        replacement = [
            (136.0, 136.6, 132.4, 132.9),
            (132.8, 133.4, 131.1, 131.8),
            (131.9, 133.2, 131.2, 132.6),
            (132.7, 141.5, 132.1, 140.9),
            (141.0, 151.8, 140.4, 150.7),
        ]

    bars.loc[tail_index, ["open", "high", "low", "close"]] = replacement
    bars.loc[bars.index[-20:-5], "volume"] = 1_050_000
    bars.loc[bars.index[-5:-1], "volume"] = [980_000, 920_000, 900_000, 1_050_000]
    bars.loc[bars.index[-1], "volume"] = 1_850_000
    return bars


def _playbit_ctx(setup: str):
    benchmark = synth_uptrending_daily(n=280, start_price=95.0, drift=0.001)
    qqq = synth_uptrending_daily(n=280, start_price=110.0, drift=0.002)
    return make_scan_context(
        bars_by_tf={"1d": _playbit_bars(setup=setup)},
        benchmark_bars=benchmark,
        benchmark_frames={"SPY": benchmark, "QQQ": qqq},
    )


def test_playbit_strategy_triggers_on_fresh_bullish_turn():
    result = PlayBitEmaLongSwingStrategy().evaluate(_playbit_ctx("fresh_turn"))

    assert result.triggered is True
    assert result.stop < result.entry
    assert result.target1 > result.entry
    assert result.target2 > result.target1
    assert result.features["playbit_state"] == "bullish"
    assert result.features["setup_type"] == "fresh_bullish_turn"
    assert result.features["trigger_status"] == "waiting"
    assert result.features["signal_mode"] == "pre_trigger"
    assert result.features["playbit_filtered_actionable"] == 0.0


def test_playbit_strategy_detects_bullish_reclaim_after_shakeout():
    result = PlayBitEmaLongSwingStrategy().evaluate(_playbit_ctx("reclaim"))

    assert result.triggered is True
    assert result.features["setup_type"] == "bullish_reclaim_after_shakeout"
    assert result.features["playbit_state"] == "bullish"


def test_playbit_strategy_skips_neutral_state():
    result = PlayBitEmaLongSwingStrategy().evaluate(_playbit_ctx("neutral"))

    assert result.triggered is False
    assert any("rather than bullish" in reason.detail.lower() for reason in result.reasoning)


def test_playbit_strategy_rejects_chasing_extension():
    result = PlayBitEmaLongSwingStrategy().evaluate(_playbit_ctx("extended"))

    assert result.triggered is True
    assert result.features["signal_mode"] == "late"
    assert any("watchlist-only" in reason.detail.lower() for reason in result.reasoning)


def test_playbit_strategy_surfaces_bearish_market_turn_as_watchlist():
    ctx = _playbit_ctx("fresh_turn")
    spy = ctx.benchmark_frames["SPY"].copy()
    qqq = ctx.benchmark_frames["QQQ"].copy()
    spy_ind = calculate_indicators(spy, timeframe="1d")
    qqq_ind = calculate_indicators(qqq, timeframe="1d")
    spy_ind.loc[spy_ind.index[-1], ["close", "sma_50", "sma_200"]] = [410.0, 420.0, 435.0]
    qqq_ind.loc[qqq_ind.index[-1], ["close", "sma_50", "sma_200"]] = [350.0, 362.0, 380.0]
    ctx = ctx.__class__(
        symbol=ctx.symbol,
        horizon=ctx.horizon,
        now=ctx.now,
        bars=ctx.bars,
        indicators=ctx.indicators,
        benchmark_bars=ctx.benchmark_bars,
        benchmark_indicators=ctx.benchmark_indicators,
        regime=MarketRegime(
            trend=TrendRegime.BEAR,
            volatility=VolatilityRegime.HIGH,
            breadth_pct_above_50sma=35.0,
            spy_above_200sma=False,
            spy_50_200_slope_positive=False,
            vix_level=28.0,
            score=3.0,
        ),
        strategy_history=ctx.strategy_history,
        latest_market_price=ctx.latest_market_price,
        data_age_minutes=ctx.data_age_minutes,
        data_source=ctx.data_source,
        benchmark_frames={
            "SPY": spy,
            "QQQ": qqq,
        },
        benchmark_indicator_frames={
            "SPY": spy_ind,
            "QQQ": qqq_ind,
        },
    )

    result = PlayBitEmaLongSwingStrategy().evaluate(ctx)

    assert result.triggered is True
    assert result.features["signal_mode"] == "watchlist"
    assert any("market regime is bearish" in reason.lower() for reason in result.features["setup_gate_failures"])


def test_playbit_strategy_keeps_etf_like_turns_pre_trigger_when_only_soft_cautions_exist():
    ctx = _playbit_ctx("fresh_turn")
    ctx.indicators["1d"].loc[ctx.indicators["1d"].index[-1], "avg_volume_20"] = 100_000
    ctx.indicators["1d"].loc[ctx.indicators["1d"].index[-1], "avg_dollar_volume_20"] = 18_000_000
    ctx.indicators["1d"].loc[ctx.indicators["1d"].index[-1], "relative_volume"] = 0.35
    result = PlayBitEmaLongSwingStrategy().evaluate(ctx)

    assert result.triggered is True
    assert result.features["signal_mode"] == "pre_trigger"
    assert result.features["setup_gate_failures"] == []
    assert result.features["setup_cautions"]


def test_playbit_strategy_metrics_within_documented_ranges():
    ctx = _playbit_ctx("fresh_turn")
    result = PlayBitEmaLongSwingStrategy().evaluate(ctx)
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


def test_playbit_strategy_is_registered_and_seeded_for_long_eod_scans():
    assert StrategyType.PLAYBIT_EMA_LONG_SWING in STRATEGY_REGISTRY

    seed = next(
        strategy
        for strategy in INITIAL_STRATEGIES
        if strategy["strategy_type"] == StrategyType.PLAYBIT_EMA_LONG_SWING
    )
    assert seed["horizon"] == Horizon.LONG
    assert seed["parameters_json"]["scan_window"] == "end_of_day"
    assert seed["parameters_json"]["user_defined"] is True
