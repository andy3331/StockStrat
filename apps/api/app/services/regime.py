"""Compute the global MarketRegime once per scan.

Single source of truth for SPY trend / vol / breadth so scoring is deterministic
across strategies in one batch.

Phase 1 of regime: SPY-only (trend + realized vol + above-200 flag).
VIX integration is gated on a second data provider — until then `vix_level` is
None and the volatility regime is inferred from realized vol.

Universe breadth is computed from the active Symbol set: percent of symbols
whose latest close > sma_50. With only 10 names this is noisy, but it scales
naturally when we expand to S&P 500.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
import logging

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.models.entities import Symbol
from app.services.bar_store import get_price_bars
from app.services.indicators import calculate_indicators
from app.services.market_data import MarketDataProvider, get_market_data_provider
from app.services.strategy_types import MarketRegime, TrendRegime, VolatilityRegime

logger = logging.getLogger(__name__)

BENCHMARK_SYMBOL = "SPY"
BENCHMARK_SYMBOLS = ("SPY", "QQQ")


def _slope_per_bar(series: pd.Series, window: int = 60) -> float:
    s = series.dropna().tail(window)
    if len(s) < 5:
        return 0.0
    x = np.arange(len(s), dtype=float)
    y = s.to_numpy(dtype=float)
    slope, _ = np.polyfit(x, y, 1)
    return float(slope)


def _classify_volatility(daily_returns: pd.Series, window: int = 252) -> VolatilityRegime:
    """Map realized volatility (annualized) percentile vs 1y history to a regime."""
    if len(daily_returns) < 30:
        return VolatilityRegime.NORMAL
    rolling_std = daily_returns.rolling(20).std()
    history = rolling_std.tail(window).dropna()
    if history.empty:
        return VolatilityRegime.NORMAL
    latest = float(history.iloc[-1])
    p33 = float(history.quantile(0.33))
    p66 = float(history.quantile(0.66))
    p95 = float(history.quantile(0.95))
    if latest >= p95:
        return VolatilityRegime.SHOCK
    if latest >= p66:
        return VolatilityRegime.HIGH
    if latest <= p33:
        return VolatilityRegime.LOW
    return VolatilityRegime.NORMAL


def _classify_trend(spy_indicators: pd.DataFrame) -> TrendRegime:
    if spy_indicators.empty:
        return TrendRegime.NEUTRAL
    row = spy_indicators.iloc[-1]
    close = float(row.get("close", 0))
    sma_50 = float(row.get("sma_50", 0)) if pd.notna(row.get("sma_50")) else 0
    sma_200 = float(row.get("sma_200", 0)) if pd.notna(row.get("sma_200")) else 0

    if close > sma_50 > sma_200 > 0:
        return TrendRegime.BULL
    if close < sma_50 < sma_200 and sma_50 > 0:
        return TrendRegime.BEAR
    return TrendRegime.NEUTRAL


def _breadth_pct_above_50sma(db: Session, provider: MarketDataProvider, end: datetime) -> float:
    """Universe breadth: % of active symbols whose latest close > their 50 SMA.

    Uses prefer_cache so this is fast after bars have been pre-fetched by the
    scanner. Only needs close and a 50-period rolling mean — avoids the full
    indicator pipeline (RSI, MACD, Bollinger, etc.) which is expensive.
    """
    symbols = db.query(Symbol).filter(Symbol.active.is_(True)).all()
    if not symbols:
        return 50.0

    start = end - timedelta(days=90)
    above = 0
    counted = 0
    for sym in symbols:
        try:
            bars = get_price_bars(db, sym, "1d", start, end, provider=provider, min_rows=50, prefer_cache=True)
        except Exception:
            continue
        if bars.empty or len(bars) < 50:
            continue
        # Only compute what we need: close vs 50-period SMA. Avoids the full
        # calculate_indicators pipeline which is the #1 CPU cost in the scan.
        close_series = bars["close"]
        sma_50 = float(close_series.rolling(50).mean().iloc[-1])
        close = float(close_series.iloc[-1])
        if close > 0 and sma_50 > 0:
            counted += 1
            if close > sma_50:
                above += 1

    if counted == 0:
        return 50.0
    return round(100.0 * above / counted, 2)


def _regime_score(
    trend: TrendRegime,
    volatility: VolatilityRegime,
    breadth: float,
    spy_above_200: bool,
    spy_50_200_slope_positive: bool,
) -> float:
    score = 0.0
    if trend == TrendRegime.BULL:
        score += 4
    elif trend == TrendRegime.NEUTRAL:
        score += 2
    if spy_above_200:
        score += 2
    if spy_50_200_slope_positive:
        score += 1
    if volatility == VolatilityRegime.LOW:
        score += 2
    elif volatility == VolatilityRegime.NORMAL:
        score += 1
    elif volatility == VolatilityRegime.HIGH:
        score -= 1
    elif volatility == VolatilityRegime.SHOCK:
        score -= 3
    if breadth >= 60:
        score += 1
    return float(max(0.0, min(score, 10.0)))


_regime_cache: dict[str, tuple[datetime, MarketRegime, pd.DataFrame, pd.DataFrame]] = {}
_REGIME_CACHE_TTL_SECONDS = 300  # 5 minutes


def compute_market_regime(db: Session, provider: MarketDataProvider | None = None) -> tuple[MarketRegime, pd.DataFrame, pd.DataFrame]:
    """Compute the regime + return the SPY benchmark frames so the scanner can
    pass them into ScanContext without re-fetching.

    Results are cached for 5 minutes — regime doesn't change intra-day, so
    refreshing a single signal should reuse the last computed regime.
    """
    now = datetime.now(UTC)
    cache_key = "regime"
    if cache_key in _regime_cache:
        cached_at, regime, bars, indicators = _regime_cache[cache_key]
        age = (now - cached_at).total_seconds()
        if age < _REGIME_CACHE_TTL_SECONDS:
            logger.debug("Regime cache hit (age=%.0fs)", age)
            return regime, bars, indicators

    provider = provider or get_market_data_provider()
    end = now
    start = end - timedelta(days=400)

    spy = db.query(Symbol).filter(Symbol.ticker == BENCHMARK_SYMBOL).one_or_none()
    if spy is None:
        logger.warning("Benchmark %s not in symbols table; regime degraded", BENCHMARK_SYMBOL)
        return _empty_regime(), pd.DataFrame(), pd.DataFrame()

    try:
        bars = get_price_bars(db, spy, "1d", start, end, provider=provider, min_rows=200, prefer_cache=True)
    except Exception:
        logger.exception("Failed to fetch SPY bars for regime")
        return _empty_regime(), pd.DataFrame(), pd.DataFrame()

    if bars.empty or len(bars) < 200:
        return _empty_regime(), bars, pd.DataFrame()

    indicators = calculate_indicators(bars, timeframe="1d")
    daily_returns = indicators["close"].pct_change().dropna()

    trend = _classify_trend(indicators)
    volatility = _classify_volatility(daily_returns)
    spy_above_200 = bool(indicators["close"].iloc[-1] > indicators["sma_200"].iloc[-1])
    slope_50 = _slope_per_bar(indicators["sma_50"], window=60)
    slope_200 = _slope_per_bar(indicators["sma_200"], window=60)
    spy_50_200_slope_positive = slope_50 > 0 and slope_200 >= 0
    breadth = _breadth_pct_above_50sma(db, provider, end)
    score = _regime_score(trend, volatility, breadth, spy_above_200, spy_50_200_slope_positive)

    regime = MarketRegime(
        trend=trend,
        volatility=volatility,
        breadth_pct_above_50sma=breadth,
        spy_above_200sma=spy_above_200,
        spy_50_200_slope_positive=spy_50_200_slope_positive,
        vix_level=None,  # populated when extended provider arrives
        score=score,
    )
    _regime_cache[cache_key] = (now, regime, bars, indicators)
    return regime, bars, indicators


def fetch_benchmark_frames(
    db: Session,
    provider: MarketDataProvider | None = None,
    *,
    timeframe: str = "1d",
    lookback_days: int = 400,
) -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame]]:
    provider = provider or get_market_data_provider()
    end = datetime.now(UTC)
    start = end - timedelta(days=lookback_days)
    bars_map: dict[str, pd.DataFrame] = {}
    indicator_map: dict[str, pd.DataFrame] = {}

    symbols = {
        symbol.ticker: symbol
        for symbol in db.query(Symbol).filter(Symbol.ticker.in_(BENCHMARK_SYMBOLS)).all()
    }
    for ticker in BENCHMARK_SYMBOLS:
        symbol = symbols.get(ticker)
        if symbol is None:
            continue
        try:
            bars = get_price_bars(db, symbol, timeframe, start, end, provider=provider, min_rows=200, prefer_cache=True)
        except Exception:
            logger.exception("Failed to fetch %s bars for benchmark context", ticker)
            continue
        if bars.empty:
            continue
        bars_map[ticker] = bars
        indicator_map[ticker] = calculate_indicators(bars, timeframe=timeframe)

    return bars_map, indicator_map


def _empty_regime() -> MarketRegime:
    return MarketRegime(
        trend=TrendRegime.NEUTRAL,
        volatility=VolatilityRegime.NORMAL,
        breadth_pct_above_50sma=50.0,
        spy_above_200sma=False,
        spy_50_200_slope_positive=False,
        vix_level=None,
        score=5.0,
    )
