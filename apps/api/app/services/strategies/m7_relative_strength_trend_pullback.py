"""M7 - Relative Strength Trend Pullback.

User-defined daily swing strategy meant for end-of-day review and next-day
execution. It looks for leadership names in broad-market uptrends that pull
back constructively into support, then print a momentum resumption candle.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from app.models.enums import Horizon, StrategyType
from app.services.strategies import register
from app.services.strategies.base import (
    StrategyBaseV2,
    candle_close_location,
    safe_float,
    time_stop_rule,
)
from app.services.strategy_types import (
    InvalidationRule,
    Reason,
    ScanContext,
    StrategyResult,
    TrendRegime,
)


def _return_over(series: pd.Series, bars: int) -> float:
    if len(series) <= bars:
        return 0.0
    start = safe_float(series.iloc[-bars - 1], default=0.0)
    end = safe_float(series.iloc[-1], default=0.0)
    if start <= 0:
        return 0.0
    return (end / start) - 1


def _slope(series: pd.Series, window: int) -> float:
    values = series.dropna().tail(window)
    if len(values) < max(5, window // 2):
        return 0.0
    x = np.arange(len(values), dtype=float)
    y = values.to_numpy(dtype=float)
    slope, _ = np.polyfit(x, y, 1)
    return float(slope)


def _higher_highs_higher_lows(frame: pd.DataFrame) -> bool:
    if len(frame) < 18:
        return False
    closes = frame["close"]
    highs = frame["high"]
    lows = frame["low"]
    recent_high = float(highs.tail(5).max())
    prior_high = float(highs.iloc[-10:-5].max())
    older_high = float(highs.iloc[-15:-10].max())
    recent_low = float(lows.tail(5).min())
    prior_low = float(lows.iloc[-10:-5].min())
    older_low = float(lows.iloc[-15:-10].min())
    return recent_high > prior_high > older_high and recent_low > prior_low > older_low and closes.iloc[-1] > closes.iloc[-10]


def _bullish_engulfing(row: pd.Series, prev: pd.Series) -> bool:
    row_open = safe_float(row.get("open"))
    row_close = safe_float(row.get("close"))
    prev_open = safe_float(prev.get("open"))
    prev_close = safe_float(prev.get("close"))
    prev_red = prev_close < prev_open
    current_green = row_close > row_open
    return prev_red and current_green and row_open <= prev_close and row_close >= prev_open


class RelativeStrengthTrendPullbackStrategy(StrategyBaseV2):
    name = "Relative Strength Trend Pullback"
    horizon = Horizon.MEDIUM
    strategy_type = StrategyType.RELATIVE_STRENGTH_TREND_PULLBACK
    required_timeframes = ["1d"]
    primary_timeframe = "1d"
    benchmark_required = True

    MAX_HOLD_BARS = 10
    MIN_DOLLAR_VOLUME = 25_000_000
    ENTRY_BUFFER_PCT = 0.001

    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        ind = ctx.indicators.get(self.primary_timeframe)
        bench = ctx.benchmark_indicators
        if ind is None or len(ind) < 260:
            return self.empty_result("Need 260+ daily bars")
        if bench is None or len(bench) < 260:
            return self.empty_result("SPY benchmark history insufficient")

        daily = ind.copy()
        benchmark = bench.copy()
        daily["ema_10"] = daily["close"].ewm(span=10, adjust=False).mean()
        daily["ema_21"] = daily["close"].ewm(span=21, adjust=False).mean()
        daily["ema_200"] = daily["close"].ewm(span=200, adjust=False).mean()
        benchmark["ema_50_local"] = benchmark["close"].ewm(span=50, adjust=False).mean()
        benchmark["ema_200_local"] = benchmark["close"].ewm(span=200, adjust=False).mean()

        row = daily.iloc[-1]
        prev = daily.iloc[-2]
        close = safe_float(row.get("close"))
        high = safe_float(row.get("high"))
        atr = safe_float(row.get("atr_14"))
        avg_volume = safe_float(row.get("avg_volume_20"))
        rsi = safe_float(row.get("rsi_14"))
        macd_hist = safe_float(row.get("macd_hist"))
        prev_macd_hist = safe_float(prev.get("macd_hist"))
        ema_10 = safe_float(row.get("ema_10"))
        ema_21 = safe_float(row.get("ema_21"))
        ema_50 = safe_float(row.get("ema_50"))
        ema_200 = safe_float(row.get("ema_200"))
        if min(close, high, atr, ema_10, ema_21, ema_50, ema_200) <= 0:
            return self.empty_result("Indicators incomplete")

        avg_dollar_volume = close * avg_volume
        if avg_dollar_volume < self.MIN_DOLLAR_VOLUME:
            return self.empty_result("Average dollar volume below liquidity floor")

        # Explicit SPY + QQQ market regime gate for this user-defined strategy.
        benchmark_frames = ctx.benchmark_indicator_frames or {}
        spy_frame = benchmark_frames.get("SPY")
        qqq_frame = benchmark_frames.get("QQQ")
        if spy_frame is None or qqq_frame is None or spy_frame.empty or qqq_frame.empty:
            return self.empty_result("SPY/QQQ benchmark history insufficient")

        spy_row = spy_frame.iloc[-1]
        qqq_row = qqq_frame.iloc[-1]
        spy_close = safe_float(spy_row.get("close"))
        spy_ema_50 = safe_float(spy_row.get("ema_50"))
        spy_ema_200 = safe_float(spy_row.get("sma_200") or spy_row.get("ema_200_local"))
        qqq_close = safe_float(qqq_row.get("close"))
        qqq_ema_50 = safe_float(qqq_row.get("ema_50"))
        qqq_ema_200 = safe_float(qqq_row.get("sma_200"))
        market_score = 0.0
        market_notes: list[str] = []
        if spy_close > spy_ema_50:
            market_score += 5
            market_notes.append("SPY is above its 50 EMA.")
        if spy_ema_50 > spy_ema_200:
            market_score += 5
            market_notes.append("SPY 50 EMA remains above its 200 EMA.")
        if qqq_close > qqq_ema_50:
            market_score += 5
            market_notes.append("QQQ is above its 50 EMA.")
        if qqq_ema_50 > qqq_ema_200:
            market_score += 5
            market_notes.append("QQQ 50 EMA remains above its 200 EMA.")
        if ctx.regime.breadth_pct_above_50sma >= 60:
            market_score += 2
            market_notes.append("Breadth remains supportive across the active universe.")

        spy_structure_ok = spy_close > spy_ema_50 and spy_ema_50 > spy_ema_200
        qqq_structure_ok = qqq_close > qqq_ema_50 and qqq_ema_50 > qqq_ema_200
        market_regime = "bullish" if market_score >= 18 else "neutral" if market_score >= 10 else "bearish"
        if not spy_structure_ok or not qqq_structure_ok:
            return self.empty_result("Market regime is bearish because SPY/QQQ are not both above their 50 and 200 EMA structure")

        # Stock trend filter.
        trend_score = 0.0
        if close > ema_21:
            trend_score += 4
        if close > ema_50:
            trend_score += 4
        if ema_50 > ema_200:
            trend_score += 4
        ema_21_slope = _slope(daily["ema_21"], 10)
        ema_50_slope = _slope(daily["ema_50"], 20)
        if ema_21_slope > 0:
            trend_score += 4
        if ema_50_slope > 0:
            trend_score += 2
        has_hhhl = _higher_highs_higher_lows(daily.iloc[-25:])
        if has_hhhl:
            trend_score += 2

        if trend_score >= 17:
            trend_state = "strong_uptrend"
        elif trend_score >= 12:
            trend_state = "weak_uptrend"
        elif trend_score >= 8:
            trend_state = "sideways"
        else:
            trend_state = "downtrend"
        if trend_state not in {"strong_uptrend", "weak_uptrend"}:
            return self.empty_result("Trend structure is not strong enough")

        # Relative strength versus SPY.
        stock_ret_1m = _return_over(daily["close"], 21)
        stock_ret_3m = _return_over(daily["close"], 63)
        stock_ret_6m = _return_over(daily["close"], 126)
        spy_ret_1m = _return_over(benchmark["close"], 21)
        spy_ret_3m = _return_over(benchmark["close"], 63)
        spy_ret_6m = _return_over(benchmark["close"], 126)
        rs_1m = stock_ret_1m - spy_ret_1m
        rs_3m = stock_ret_3m - spy_ret_3m
        rs_6m = stock_ret_6m - spy_ret_6m
        if rs_3m < 0.05:
            return self.empty_result(f"3-month RS excess {rs_3m:+.1%} is below the 5% floor")

        rs_score = 0.0
        if rs_1m > 0:
            rs_score += 4
        if rs_3m >= 0.10:
            rs_score += 10
        elif rs_3m >= 0.05:
            rs_score += 8
        elif rs_3m > 0:
            rs_score += 4
        if rs_6m > 0.10:
            rs_score += 4
        elif rs_6m > 0:
            rs_score += 2
        if safe_float(row.get("percent_from_52w_high")) >= -12:
            rs_score += 2

        if rs_score >= 17:
            rs_label = "elite"
        elif rs_score >= 13:
            rs_label = "strong"
        elif rs_score >= 8:
            rs_label = "average"
        else:
            rs_label = "weak"

        # Pullback detection.
        pullback_window = daily.iloc[-8:-1]
        if len(pullback_window) < 2:
            return self.empty_result("Not enough pullback bars")

        recent_high = float(daily["high"].iloc[-28:-1].max())
        pullback_low = float(pullback_window["low"].min())
        pullback_duration = len(pullback_window)
        pullback_depth_pct = ((recent_high - pullback_low) / max(recent_high, 0.01)) * 100
        volume_before_pullback = float(daily["volume"].iloc[-15:-8].mean()) if len(daily) >= 15 else float(daily["volume"].iloc[:-8].mean() or 0)
        pullback_volume = float(pullback_window["volume"].mean())
        volume_contraction_pct = (
            ((volume_before_pullback - pullback_volume) / volume_before_pullback) * 100
            if volume_before_pullback > 0
            else 0.0
        )

        low_bar = pullback_window.loc[pullback_window["low"].idxmin()]
        low_ema_10 = safe_float(low_bar.get("ema_10"))
        low_ema_21 = safe_float(low_bar.get("ema_21"))
        low_ema_50 = safe_float(low_bar.get("ema_50"))
        nearest_map = {
            "shallow_10ema": abs(pullback_low - low_ema_10) / max(low_ema_10, 0.01),
            "normal_21ema": abs(pullback_low - low_ema_21) / max(low_ema_21, 0.01),
            "deep_50ema": abs(pullback_low - low_ema_50) / max(low_ema_50, 0.01),
        }
        pullback_type = min(nearest_map, key=nearest_map.get)
        if pullback_depth_pct > 12 or (pullback_window["close"] < pullback_window["ema_50"] * 0.99).any():
            pullback_type = "extended_or_broken"
        elif nearest_map["deep_50ema"] <= 0.02 and pullback_depth_pct >= 7:
            pullback_type = "deep_50ema"
        elif nearest_map["normal_21ema"] <= 0.018:
            pullback_type = "normal_21ema"
        elif nearest_map["shallow_10ema"] <= 0.015:
            pullback_type = "shallow_10ema"

        major_breakdown = (
            (pullback_window["close"] < pullback_window["open"])
            & (pullback_window["volume"] > pullback_window["avg_volume_20"] * 1.5)
            & (pullback_window["close"] < pullback_window["ema_50"] * 0.99)
        ).any()
        structural_break = (
            pullback_window["low"] < (pullback_window["ema_50"] - pullback_window["atr_14"])
        ).any()
        structural_close_break = (
            pullback_window["close"] < (pullback_window["ema_21"] - (pullback_window["atr_14"] * 0.5))
        ).any()
        if major_breakdown or structural_break or structural_close_break or pullback_type == "extended_or_broken":
            return self.empty_result("Pullback broke trend support instead of resetting cleanly")

        pullback_score = 0.0
        if 2 <= pullback_duration <= 5:
            pullback_score += 4
        elif pullback_duration <= 7:
            pullback_score += 2
        if 3 <= pullback_depth_pct <= 12:
            pullback_score += 4
        elif 2 <= pullback_depth_pct < 3:
            pullback_score += 2
        if volume_contraction_pct >= 20:
            pullback_score += 3
        elif volume_contraction_pct > 0:
            pullback_score += 1
        if (pullback_window["close"] >= pullback_window["ema_50"]).all():
            pullback_score += 2
        if not major_breakdown and not structural_break and not structural_close_break:
            pullback_score += 2
        pullback_score = min(pullback_score, 15.0)

        # Entry trigger: today's bar confirms momentum resumption; order is for tomorrow.
        break_above_prior_high = close > safe_float(prev.get("high"))
        engulfing = _bullish_engulfing(row, prev)
        close_top_quarter = candle_close_location(row) >= 0.75
        volume_above_average = safe_float(row.get("volume")) > avg_volume
        rsi_supportive = rsi >= 50 or (safe_float(prev.get("rsi_14")) < 50 <= rsi)
        macd_improving = macd_hist >= prev_macd_hist

        trigger_score = 0.0
        if break_above_prior_high:
            trigger_score += 5
        if engulfing:
            trigger_score += 3
        if close_top_quarter:
            trigger_score += 3
        if volume_above_average:
            trigger_score += 2
        if rsi_supportive:
            trigger_score += 1
        if macd_improving:
            trigger_score += 1

        if not ((break_above_prior_high or engulfing) and close_top_quarter and rsi_supportive and trigger_score >= 10):
            return self.empty_result("Momentum has not resumed cleanly enough for a next-day stop entry")

        suggested_entry = round(high * (1 + self.ENTRY_BUFFER_PCT), 2)
        stop_below_pullback = pullback_low - (0.1 * atr)
        one_atr_stop = suggested_entry - atr
        stop = round(min(stop_below_pullback, one_atr_stop), 2)
        if stop >= suggested_entry:
            return self.empty_result("Stop would be above entry")

        target1, target2 = self.r_targets(suggested_entry, stop, rr1=2.0, rr2=3.0)
        invalidation_level = round(ema_50 if pullback_type == "deep_50ema" else pullback_low, 2)
        reference_label = {
            "shallow_10ema": "10 EMA support zone",
            "normal_21ema": "21 EMA support zone",
            "deep_50ema": "50 EMA support zone",
        }.get(pullback_type, "Pullback support zone")
        reference_value = {
            "shallow_10ema": round(ema_10, 2),
            "normal_21ema": round(ema_21, 2),
            "deep_50ema": round(ema_50, 2),
        }.get(pullback_type, round(pullback_low, 2))

        setup_quality = min(15.0, max(0.0, round((pullback_score * 0.55) + (trigger_score * 0.25) + min(rs_score, 10) * 0.2, 2)))

        reasoning = [
            Reason(
                factor="market",
                detail=f"Market regime is {market_regime}; both SPY and QQQ remain above their 50 EMA and 50/200 trend structure.",
                value=market_score,
            ),
            Reason(
                factor="trend",
                detail=f"{ctx.symbol} remains in a {trend_state.replace('_', ' ')} with price above the 21 and 50 EMAs.",
                value=trend_score,
            ),
            Reason(
                factor="relative_strength",
                detail=f"3-month relative strength versus SPY is {rs_3m:+.1%}, which qualifies as {rs_label}.",
                value=rs_score,
            ),
            Reason(
                factor="pullback",
                detail=(
                    f"The pullback lasted {pullback_duration} bars, retraced {pullback_depth_pct:.1f}%, "
                    f"and contracted volume by {max(volume_contraction_pct, 0):.1f}% into the {reference_label.lower()}."
                ),
                value=pullback_score,
            ),
            Reason(
                factor="trigger",
                detail=(
                    f"Momentum resumed with a signal candle closing in the top quartile of its range. "
                    f"Suggested next-day stop entry is {suggested_entry:.2f}."
                ),
                value=trigger_score,
            ),
        ]

        rules: list[InvalidationRule] = [
            InvalidationRule(
                rule=f"Daily close below {reference_label} ({invalidation_level:.2f})",
                is_time_based=False,
            ),
            InvalidationRule(
                rule="Exit if a high-volume distribution candle appears after entry",
                is_time_based=False,
            ),
            InvalidationRule(
                rule="Exit if the broad market regime turns bearish",
                is_time_based=False,
            ),
            time_stop_rule(self.MAX_HOLD_BARS, "1d"),
        ]

        features = {
            "market_score": round(market_score, 2),
            "trend_score": round(trend_score, 2),
            "relative_strength_score": round(rs_score, 2),
            "pullback_score": round(pullback_score, 2),
            "trigger_score": round(trigger_score, 2),
            "market_regime_label": market_regime,
            "trend_state_label": trend_state,
            "relative_strength_label": rs_label,
            "pullback_type_label": pullback_type,
            "pullback_depth_pct": round(pullback_depth_pct, 2),
            "volume_contraction_pct": round(max(volume_contraction_pct, 0.0), 2),
            "suggested_entry": suggested_entry,
            "first_target": target1,
            "second_target": target2 or 0.0,
            "invalidation_level": invalidation_level,
            "avg_dollar_volume": round(avg_dollar_volume, 2),
            "rs_excess_1m": round(rs_1m, 4),
            "rs_excess_3m": round(rs_3m, 4),
            "rs_excess_6m": round(rs_6m, 4),
            "ema_10": round(ema_10, 2),
            "ema_21": round(ema_21, 2),
            "ema_50": round(ema_50, 2),
            "ema_200": round(ema_200, 2),
            "atr": round(atr, 2),
            "rsi": round(rsi, 2),
            "trigger_status": "triggered",
            "pullback_reference_label": reference_label,
            "pullback_reference_value": reference_value,
            "user_defined": 1.0,
        }
        return StrategyResult(
            triggered=True,
            entry=suggested_entry,
            stop=stop,
            target1=target1,
            target2=target2,
            max_hold_bars=self.MAX_HOLD_BARS,
            reasoning=reasoning,
            invalidation_rules=rules,
            features=features,
            setup_quality=setup_quality,
        )


register(RelativeStrengthTrendPullbackStrategy())
