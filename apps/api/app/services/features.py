"""Centralized feature pipeline.

Every score component is computed here from chart data — strategies cannot
override these. The single exception is `setup_quality`, which is genuinely
strategy-specific (a "good VWAP reclaim" looks different from a "good
consolidation breakout") and is supplied by the strategy itself.

Each function returns a value in the documented range. The scoring module then
multiplies by the strategy's weight and divides by the max value to produce a
0..weight contribution.

These ranges are deliberate:
- trend_alignment: 0..25
- volume_confirmation: 0..20
- setup_quality: 0..15  (provided by strategy)
- risk_reward: 0..15
- recent_bias: 0..10
- market_context: 0..10
- historical_strategy_performance: 0..10
Sum of maxes: 105 (intentional headroom — total score is capped at 95 for
display so the model never claims certainty).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from app.services.strategy_types import (
    MarketRegime,
    ScanContext,
    StrategyHistory,
    TrendRegime,
    VolatilityRegime,
)


# Component max values. Mirrored in scoring.py — DO NOT diverge.
MAX_TREND_ALIGNMENT = 25
MAX_VOLUME_CONFIRMATION = 20
MAX_SETUP_QUALITY = 15
MAX_RISK_REWARD = 15
MAX_RECENT_BIAS = 10
MAX_MARKET_CONTEXT = 10
MAX_HISTORICAL_STRATEGY_PERFORMANCE = 10


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _safe_float(value, default: float = 0.0) -> float:
    """Coerce a value to float, mapping NaN / None to a default."""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return default
    return f if np.isfinite(f) else default


def _last_row(df: pd.DataFrame) -> pd.Series:
    """Return the last row of a frame as a Series, or an empty Series."""
    if df is None or df.empty:
        return pd.Series(dtype="float64")
    return df.iloc[-1]


def _slope(series: pd.Series, window: int = 20) -> float:
    """Linear-regression slope of the last `window` points (price units per bar)."""
    s = series.dropna().tail(window)
    if len(s) < 3:
        return 0.0
    x = np.arange(len(s), dtype=float)
    y = s.to_numpy(dtype=float)
    slope, _ = np.polyfit(x, y, 1)
    return float(slope)


# ---------------------------------------------------------------------------
# Component 1: Trend alignment (0..25)
# ---------------------------------------------------------------------------


def compute_trend_alignment(ctx: ScanContext, primary_tf: str | None = None) -> float:
    """Reward signals whose chart structure is aligned with the dominant trend.

    Variance is intentional — five tests, each contributing 3-6 points. A
    setup with all five aligned scores 25; a setup with none scores 0.
    """
    ind = ctx.indicators.get(primary_tf) if primary_tf else None
    if ind is None or ind.empty:
        ind = ctx.indicators.get("1d")
    if ind is None or ind.empty:
        # Fall back to whichever frame exists.
        ind = next((d for d in ctx.indicators.values() if not d.empty), pd.DataFrame())
    if ind.empty:
        return 0.0

    row = _last_row(ind)
    close = _safe_float(row.get("close"))
    ema_20 = _safe_float(row.get("ema_20"))
    ema_50 = _safe_float(row.get("ema_50"))
    sma_200 = _safe_float(row.get("sma_200"))
    adx = _safe_float(row.get("adx_14"))

    score = 0.0
    if close > ema_20 > 0:
        score += 6
    if ema_20 > ema_50 > 0:
        score += 6
    if ema_50 > sma_200 > 0:
        score += 6
    if 18 <= adx <= 40:
        # Trending but not exhausted. ADX > 40 is climactic and statistically
        # underperforms continuation setups.
        score += 4
    elif 14 <= adx < 18:
        score += 2

    # Higher-timeframe confirmation bonus (only counts if the daily is also up).
    htf = ctx.indicators.get("1d") if primary_tf and primary_tf != "1d" else None
    if htf is not None and not htf.empty:
        htf_row = _last_row(htf)
        if _safe_float(htf_row.get("close")) > _safe_float(htf_row.get("ema_50")) > 0:
            score += 3

    return float(min(score, MAX_TREND_ALIGNMENT))


# ---------------------------------------------------------------------------
# Component 2: Volume confirmation (0..20)
# ---------------------------------------------------------------------------


def compute_volume_confirmation(ctx: ScanContext, primary_tf: str | None = None) -> float:
    """Volume is the cleanest evidence that someone real is on the other side
    of the trade. We reward elevated rel_vol and bonus structure (close in upper
    third of range, dollar-volume percentile).
    """
    ind_key = primary_tf or _detect_primary_tf(ctx)
    ind = ctx.indicators.get(ind_key)
    if ind is None or ind.empty:
        return 0.0
    row = _last_row(ind)

    rel_vol = _safe_float(row.get("relative_volume"))
    base = float(np.clip(rel_vol * 8, 0, 16))

    # Up-bar with close in top third of range (commitment from buyers).
    high = _safe_float(row.get("high"))
    low = _safe_float(row.get("low"))
    close = _safe_float(row.get("close"))
    rng = max(high - low, 1e-6)
    close_loc = (close - low) / rng
    open_ = _safe_float(row.get("open"))
    if close > open_ and close_loc >= 2.0 / 3.0:
        base += 2

    # 5-bar dollar-volume vs 30-bar median dollar-volume — picks out genuine
    # institutional interest, not just rel-vol against a sleepy 20-bar avg.
    if "close" in ind.columns and "volume" in ind.columns:
        dv = (ind["close"] * ind["volume"]).dropna()
        if len(dv) >= 30:
            recent = dv.tail(5).mean()
            base_med = dv.tail(30).median()
            if base_med > 0 and recent / base_med > 1.5:
                base += 2

    return float(min(base, MAX_VOLUME_CONFIRMATION))


# ---------------------------------------------------------------------------
# Component 3: Risk/reward (0..15)
# ---------------------------------------------------------------------------


def compute_risk_reward(
    entry: float,
    stop: float,
    target1: float,
    target2: float | None,
    atr: float | None = None,
) -> float:
    """Score the planned R-multiples + sanity-check the stop distance.

    Stops too tight (< 0.3×ATR) get whipsawed; stops too wide (> 2×ATR) make
    target1 unrealistic relative to typical bar travel.
    """
    risk = entry - stop
    if risk <= 0 or entry <= 0:
        return 0.0

    rr1 = (target1 - entry) / risk
    rr2 = (target2 - entry) / risk if target2 is not None else rr1
    effective_rr = 0.5 * rr1 + 0.5 * rr2

    # Map effective_rr → base points.
    if effective_rr < 1.0:
        base = 0.0
    elif effective_rr < 1.5:
        base = 5.0
    elif effective_rr < 2.0:
        base = 9.0
    elif effective_rr < 3.0:
        base = 13.0
    else:
        base = 15.0

    # Stop-distance sanity check vs ATR.
    if atr is not None and atr > 0:
        atr_pct = atr / entry
        risk_pct = risk / entry
        if risk_pct < 0.3 * atr_pct:
            base -= 3   # too tight, will get noised out
        if risk > 2 * atr:
            base -= 2   # too wide, R is unrealistic

    return float(max(0.0, min(base, MAX_RISK_REWARD)))


# ---------------------------------------------------------------------------
# Component 4: Recent bias (0..10)
# ---------------------------------------------------------------------------


def compute_recent_bias(ctx: ScanContext, primary_tf: str | None = None, lookback: int = 10) -> float:
    """How clean was the lead-in to the trigger? Reward steady momentum without
    extension or recent shocks."""
    ind_key = primary_tf or _detect_primary_tf(ctx)
    ind = ctx.indicators.get(ind_key)
    if ind is None or len(ind) < lookback + 5:
        return 0.0

    recent = ind.tail(lookback)
    score = 0.0

    # +3 if 10-bar slope of close is positive
    slope = _slope(recent["close"], window=lookback)
    if slope > 0:
        score += 3.0

    # +2 if RSI in (45, 65) — momentum, not extension
    rsi = _safe_float(recent.iloc[-1].get("rsi_14"))
    if 45 < rsi < 65:
        score += 2.0
    elif 40 < rsi <= 45 or 65 <= rsi < 70:
        score += 1.0

    # +2 if close > 10-bar mean (price actively above the recent baseline)
    if recent["close"].iloc[-1] > recent["close"].mean():
        score += 2.0

    # +3 if no >2×ATR adverse move in last 5 bars
    last5 = ind.tail(5)
    if not last5.empty:
        atr = _safe_float(last5.iloc[-1].get("atr_14"))
        max_adverse = (last5["close"].cummax() - last5["close"]).max()
        if atr > 0 and max_adverse < 2 * atr:
            score += 3.0

    return float(min(score, MAX_RECENT_BIAS))


# ---------------------------------------------------------------------------
# Component 5: Market context (0..10)
# ---------------------------------------------------------------------------


def compute_market_context(regime: MarketRegime) -> float:
    """Convert the global MarketRegime snapshot into a 0..10 contribution."""
    score = 0.0

    if regime.spy_above_200sma:
        score += 4
    if regime.spy_50_200_slope_positive:
        score += 3

    # Volatility regime — we want benign vol for long-side strategies.
    if regime.volatility == VolatilityRegime.LOW:
        score += 2
    elif regime.volatility == VolatilityRegime.NORMAL:
        score += 1
    elif regime.volatility == VolatilityRegime.HIGH:
        score -= 1
    elif regime.volatility == VolatilityRegime.SHOCK:
        score -= 3

    # Breadth (% of universe above 50 SMA): healthy market participation.
    if regime.breadth_pct_above_50sma >= 60:
        score += 1

    return float(max(0.0, min(score, MAX_MARKET_CONTEXT)))


# ---------------------------------------------------------------------------
# Component 6: Historical strategy performance (0..10)
# ---------------------------------------------------------------------------


def compute_historical_strategy_performance(history: StrategyHistory) -> float:
    """Map a strategy's historical win rate to a 0..10 contribution, but shrink
    it when sample size is small so we don't reward 80% over 4 trades.
    """
    if history.sample_size <= 0:
        return 0.0
    sample_factor = min(history.sample_size / 50.0, 1.0)

    # win_rate=50% → 0 points. win_rate=75% → 10 points before shrinkage.
    raw = (history.win_rate - 50.0) * 0.4
    score = raw * sample_factor
    return float(max(0.0, min(score, MAX_HISTORICAL_STRATEGY_PERFORMANCE)))


# ---------------------------------------------------------------------------
# Detect primary timeframe heuristically
# ---------------------------------------------------------------------------


def _detect_primary_tf(ctx: ScanContext) -> str:
    """Return the smallest available timeframe in ctx (the trigger tf for most
    strategies).
    """
    order = ["1m", "5m", "15m", "30m", "1h", "1d", "1w"]
    for tf in order:
        if tf in ctx.indicators and not ctx.indicators[tf].empty:
            return tf
    # Last resort: whichever key exists.
    if ctx.indicators:
        return next(iter(ctx.indicators))
    return "1d"


# ---------------------------------------------------------------------------
# Top-level: compute all metric inputs in one pass
# ---------------------------------------------------------------------------


def compute_all_metrics(
    ctx: ScanContext,
    *,
    setup_quality: float,
    entry: float,
    stop: float,
    target1: float,
    target2: float | None,
) -> dict[str, float]:
    """Return the full metric_inputs dict the scorer expects. The strategy only
    has to provide setup_quality and the entry/stop/target levels — everything
    else flows from chart data + regime + history.
    """
    primary_tf = _detect_primary_tf(ctx)
    primary_ind = ctx.indicators.get(primary_tf, pd.DataFrame())
    last_row = _last_row(primary_ind)
    atr = _safe_float(last_row.get("atr_14")) if not last_row.empty else 0.0

    return {
        "trend_alignment": compute_trend_alignment(ctx, primary_tf),
        "volume_confirmation": compute_volume_confirmation(ctx, primary_tf),
        "setup_quality": float(max(0.0, min(setup_quality, MAX_SETUP_QUALITY))),
        "risk_reward": compute_risk_reward(entry, stop, target1, target2, atr=atr or None),
        "recent_bias": compute_recent_bias(ctx, primary_tf),
        "market_context": compute_market_context(ctx.regime),
        "historical_strategy_performance": compute_historical_strategy_performance(ctx.strategy_history),
    }
