"""Shared test helpers for Phase 3 strategy tests.

Each strategy under `services/strategies/` ships a paired test module that uses
these helpers to construct a ScanContext from synthetic OHLCV data.

Why these helpers:
- Hand-crafting bars and indicators per test is repetitive.
- Strategies must demonstrate they trigger on the *intended* pattern AND skip
  near-misses (positive + negative fixtures), and that all metric inputs stay
  in their documented ranges across noisy random frames (invariant test).
- A standard ScanContext factory keeps tests focused on the chart pattern, not
  on plumbing.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from app.models.enums import Horizon
from app.services.indicators import calculate_indicators
from app.services.strategy_types import (
    MarketRegime,
    ScanContext,
    StrategyHistory,
    TrendRegime,
    VolatilityRegime,
)


def make_intraday_bars(
    rows: list[tuple[float, float, float, float]],
    *,
    start: datetime | None = None,
    interval_minutes: int = 5,
    base_volume: int = 1_000_000,
    volume_overrides: list[int] | None = None,
) -> pd.DataFrame:
    """Build a DataFrame of intraday OHLCV bars in UTC.

    `rows` is a list of (open, high, low, close) tuples in chronological order.
    `start` defaults to a winter US date (no DST) at 09:30 ET = 14:30 UTC.
    """
    start = start or datetime(2025, 1, 6, 14, 30, tzinfo=UTC)
    out = []
    for i, (o, h, l, c) in enumerate(rows):
        ts = start + timedelta(minutes=interval_minutes * i)
        vol = volume_overrides[i] if volume_overrides and i < len(volume_overrides) else base_volume
        out.append(
            {"timestamp": ts, "open": o, "high": h, "low": l, "close": c, "volume": vol}
        )
    return pd.DataFrame(out)


def make_daily_bars(
    rows: list[tuple[float, float, float, float]],
    *,
    start: datetime | None = None,
    base_volume: int = 1_000_000,
    volume_overrides: list[int] | None = None,
) -> pd.DataFrame:
    """Daily-bar version of `make_intraday_bars`."""
    start = start or datetime(2024, 6, 3, 0, 0, tzinfo=UTC)
    out = []
    for i, (o, h, l, c) in enumerate(rows):
        ts = start + timedelta(days=i)
        vol = volume_overrides[i] if volume_overrides and i < len(volume_overrides) else base_volume
        out.append(
            {"timestamp": ts, "open": o, "high": h, "low": l, "close": c, "volume": vol}
        )
    return pd.DataFrame(out)


def synth_uptrending_daily(n: int = 220, start_price: float = 100.0, drift: float = 0.5) -> pd.DataFrame:
    """A synthesized uptrending daily history of length n, deterministic."""
    rows = []
    price = start_price
    for i in range(n):
        rows.append((price, price + 1.0, price - 0.8, price + 0.3))
        price += drift
    return make_daily_bars(rows)


def make_regime(
    *,
    trend: TrendRegime = TrendRegime.BULL,
    volatility: VolatilityRegime = VolatilityRegime.NORMAL,
    breadth: float = 65.0,
    spy_above_200: bool = True,
    score: float = 8.0,
) -> MarketRegime:
    return MarketRegime(
        trend=trend,
        volatility=volatility,
        breadth_pct_above_50sma=breadth,
        spy_above_200sma=spy_above_200,
        spy_50_200_slope_positive=trend == TrendRegime.BULL,
        vix_level=15.0 if volatility == VolatilityRegime.LOW else 20.0,
        score=score,
    )


def make_history(*, sample_size: int = 0, win_rate: float = 0.0) -> StrategyHistory:
    return StrategyHistory(
        sample_size=sample_size,
        win_rate=win_rate,
        avg_gain=2.0,
        avg_loss=-1.0,
        expectancy=(win_rate / 100 * 2.0) + ((1 - win_rate / 100) * -1.0),
    )


def make_scan_context(
    *,
    symbol: str = "AAPL",
    horizon: Horizon = Horizon.SHORT,
    bars_by_tf: dict[str, pd.DataFrame],
    regime: MarketRegime | None = None,
    history: StrategyHistory | None = None,
    benchmark_bars: pd.DataFrame | None = None,
    benchmark_frames: dict[str, pd.DataFrame] | None = None,
    latest_market_price: float | None = None,
    data_age_minutes: int = 2,
    data_source: str = "alpaca",
) -> ScanContext:
    """Build a ScanContext from a dict of bars frames keyed by timeframe.

    Indicators are computed per timeframe via `calculate_indicators`, so the
    test's bar series must be long enough for the strategy's lookback windows
    (e.g. 200 daily bars for sma_200).
    """
    indicators = {tf: calculate_indicators(b, timeframe=tf) for tf, b in bars_by_tf.items()}

    if benchmark_bars is None:
        benchmark_bars = synth_uptrending_daily(n=260)
    benchmark_indicators = calculate_indicators(benchmark_bars, timeframe="1d")
    if benchmark_frames is None:
        benchmark_frames = {"SPY": benchmark_bars, "QQQ": benchmark_bars}
    benchmark_indicator_frames = {
        ticker: calculate_indicators(frame, timeframe="1d")
        for ticker, frame in benchmark_frames.items()
    }

    # Heuristic for latest_market_price: last close of the smallest-tf frame.
    if latest_market_price is None:
        order = ["1m", "5m", "15m", "30m", "1h", "1d", "1w"]
        for tf in order:
            if tf in bars_by_tf and not bars_by_tf[tf].empty:
                latest_market_price = float(bars_by_tf[tf]["close"].iloc[-1])
                break

    return ScanContext(
        symbol=symbol,
        horizon=horizon,
        now=datetime.now(UTC),
        bars=bars_by_tf,
        indicators=indicators,
        benchmark_bars=benchmark_bars,
        benchmark_indicators=benchmark_indicators,
        regime=regime or make_regime(),
        strategy_history=history or make_history(),
        latest_market_price=latest_market_price,
        data_age_minutes=data_age_minutes,
        data_source=data_source,
        benchmark_frames=benchmark_frames,
        benchmark_indicator_frames=benchmark_indicator_frames,
    )


# Reusable parametrize values for invariant testing.
INVARIANT_TRIALS = 50


@pytest.fixture(scope="module")
def rng():
    """Deterministic numpy generator so randomized invariant tests are reproducible."""
    return np.random.default_rng(seed=42)
