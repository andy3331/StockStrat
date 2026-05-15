"""L7 - PlayBit EMA Long-Term Swing.

User-defined long-horizon swing strategy built from the PlayBit EMA channel:
- emaTop = EMA(high, 200)
- emaBot = EMA(close, 200)

Long candidates appear when price reclaims and holds above the upper channel,
but the strategy still requires market, liquidity, extension, and trade-plan
validation before it becomes actionable.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from app.models.enums import Horizon, StrategyType
from app.services.indicators import calculate_playbit_ema_channel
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
)


def _return_over(series: pd.Series, bars: int) -> float:
    if len(series) <= bars:
        return 0.0
    start = safe_float(series.iloc[-bars - 1], default=0.0)
    end = safe_float(series.iloc[-1], default=0.0)
    if start <= 0:
        return 0.0
    return (end / start) - 1


def _structure_target(frame: pd.DataFrame, *, entry: float, risk: float) -> float | None:
    if len(frame) < 25:
        return None
    candidates = []
    prior_3m_high = safe_float(frame["high"].iloc[-63:-1].max())
    prior_6m_high = safe_float(frame["high"].iloc[-126:-1].max())
    for candidate in (prior_3m_high, prior_6m_high):
        if candidate and candidate > entry:
            r_multiple = (candidate - entry) / max(risk, 0.01)
            if 1.2 <= r_multiple <= 2.5:
                candidates.append(candidate)
    return round(min(candidates), 2) if candidates else None


def _failure_reason(label: str) -> str:
    return label.rstrip(".")


class PlayBitEmaLongSwingStrategy(StrategyBaseV2):
    name = "PlayBit EMA Long-Term Swing"
    horizon = Horizon.LONG
    strategy_type = StrategyType.PLAYBIT_EMA_LONG_SWING
    required_timeframes = ["1d"]
    primary_timeframe = "1d"
    benchmark_required = True

    PLAYBIT_EMA_LENGTH = 200
    ENTRY_MODE = "next_bar_break"
    ENTRY_BUFFER_PCT = 0.001
    MAX_HOLD_BARS = 60
    TARGET1_R = 2.0
    TARGET2_R = 3.0
    TARGET1_TRIM_PERCENT = 50
    TARGET2_TRIM_PERCENT = 25
    RUNNER_PERCENT = 25
    GRAY_WARNING_BARS = 1
    GRAY_TRIM_BARS = 2
    MIN_AVG_VOLUME_20 = 500_000
    MIN_AVG_DOLLAR_VOLUME_20 = 10_000_000
    MAX_IDEAL_EXTENSION_PCT = 3.0
    MAX_ACCEPTABLE_EXTENSION_PCT = 6.0
    MAX_CHASE_EXTENSION_PCT = 10.0
    MAX_DISTANCE_FROM_EMA_TOP_ATR = 2.5
    MAX_ACCEPTABLE_STOP_PCT = 12.0
    MAX_REJECT_STOP_PCT = 15.0
    RECLAIM_LOOKBACK_BARS = 5

    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        ind = ctx.indicators.get(self.primary_timeframe)
        if ind is None or len(ind) < self.PLAYBIT_EMA_LENGTH + 25:
            return self.empty_result("Need 225+ daily bars to calculate the PlayBit EMA channel reliably")

        daily = ind.copy()
        if "playbit_ema_top" not in daily.columns or "playbit_state" not in daily.columns:
            playbit = calculate_playbit_ema_channel(daily, length=self.PLAYBIT_EMA_LENGTH, atr_series=daily.get("atr_14"))
            for column in playbit.columns:
                daily[column] = playbit[column]

        row = daily.iloc[-1]
        prev = daily.iloc[-2]
        close = safe_float(row.get("close"))
        high = safe_float(row.get("high"))
        low = safe_float(row.get("low"))
        atr = safe_float(row.get("atr_14"))
        avg_volume = safe_float(row.get("avg_volume_20"))
        avg_dollar_volume = safe_float(row.get("avg_dollar_volume_20"))
        rel_volume = safe_float(row.get("relative_volume"))
        ema_top = safe_float(row.get("playbit_ema_top"))
        ema_bot = safe_float(row.get("playbit_ema_bot"))
        playbit_state = str(row.get("playbit_state") or "")
        prior_state = str(row.get("playbit_prior_state") or "")
        bars_in_state = int(safe_float(row.get("playbit_bars_in_state"), default=0))
        distance_above_top_pct = safe_float(row.get("playbit_distance_above_top_percent"), default=0.0)
        distance_from_top_atr = safe_float(row.get("playbit_distance_from_top_atr"), default=0.0)
        if min(close, high, low, atr, ema_top, ema_bot, avg_volume, avg_dollar_volume) <= 0:
            return self.empty_result("PlayBit EMA inputs are incomplete for the latest bar")

        if playbit_state != "bullish":
            return self.empty_result(f"Current PlayBit state is {playbit_state or 'insufficient'} rather than bullish")

        benchmark_frames = ctx.benchmark_indicator_frames or {}
        spy = benchmark_frames.get("SPY")
        qqq = benchmark_frames.get("QQQ")
        if spy is None or qqq is None or spy.empty or qqq.empty:
            return self.empty_result("SPY/QQQ benchmark history is unavailable")

        spy_row = spy.iloc[-1]
        qqq_row = qqq.iloc[-1]
        spy_close = safe_float(spy_row.get("close"))
        spy_sma_50 = safe_float(spy_row.get("sma_50"))
        spy_sma_200 = safe_float(spy_row.get("sma_200"))
        qqq_close = safe_float(qqq_row.get("close"))
        qqq_sma_50 = safe_float(qqq_row.get("sma_50"))
        qqq_sma_200 = safe_float(qqq_row.get("sma_200"))
        market_score = 0.0
        if spy_close > spy_sma_50 > spy_sma_200 > 0:
            market_score += 8
        elif spy_close > spy_sma_50 > 0:
            market_score += 4
        if qqq_close > qqq_sma_50 > qqq_sma_200 > 0:
            market_score += 7
        elif qqq_close > qqq_sma_50 > 0:
            market_score += 3
        market_regime = "bullish" if market_score >= 12 else "neutral" if market_score >= 7 else "bearish"
        rs_1m = _return_over(daily["close"], 21) - _return_over(spy["close"], 21)
        rs_3m = _return_over(daily["close"], 63) - _return_over(spy["close"], 63)
        rs_6m = _return_over(daily["close"], 126) - _return_over(spy["close"], 126)

        state_changed = bool(row.get("playbit_state_changed"))
        recent_states = daily["playbit_state"].tail(self.RECLAIM_LOOKBACK_BARS + 2).tolist()
        had_recent_neutral = "neutral" in recent_states[:-1]
        had_recent_bullish = "bullish" in recent_states[:-2]
        had_recent_bearish = "bearish" in recent_states[:-1]
        recent_window = daily.iloc[-6:]
        recent_low = float(recent_window["low"].min())
        recent_bullish_only = (recent_window["playbit_state"] == "bullish").all()
        recent_pullback_near_top = bool(
            ((recent_window["low"] - recent_window["playbit_ema_top"]).abs() <= (recent_window["atr_14"] * 0.6)).any()
        )

        if state_changed and prior_state in {"neutral", "bearish"}:
            setup_type = "fresh_bullish_turn"
            signal_bar = row
            reference_low = low
        elif had_recent_bullish and had_recent_neutral and not had_recent_bearish and bars_in_state <= 3:
            setup_type = "bullish_reclaim_after_shakeout"
            signal_bar = row
            reference_low = float(daily.iloc[-self.RECLAIM_LOOKBACK_BARS:]["low"].min())
        elif bars_in_state >= 2 and recent_bullish_only and recent_pullback_near_top:
            setup_type = "bullish_hold_continuation"
            signal_bar = row
            reference_low = recent_low
        else:
            return self.empty_result("Bullish PlayBit state is present, but no fresh turn, reclaim, or continuation setup is in force")

        signal_high = safe_float(signal_bar.get("high"))
        signal_low = safe_float(signal_bar.get("low"))
        suggested_entry = round(signal_high * (1 + self.ENTRY_BUFFER_PCT), 2)

        if setup_type == "fresh_bullish_turn":
            stop = round(min(signal_low - (0.5 * atr), ema_bot - (0.25 * atr)), 2)
        elif setup_type == "bullish_hold_continuation":
            stop = round(reference_low - (0.5 * atr), 2)
        else:
            stop = round(min(reference_low - (0.4 * atr), ema_bot - (0.25 * atr)), 2)

        if stop >= suggested_entry:
            return self.empty_result("Computed stop would be above the preferred entry")

        risk = suggested_entry - stop
        stop_distance_pct = (risk / suggested_entry) * 100

        structure_target = _structure_target(daily, entry=suggested_entry, risk=risk)
        target1 = structure_target or round(suggested_entry + (self.TARGET1_R * risk), 2)
        target2_candidate = round(suggested_entry + (self.TARGET2_R * risk), 2)
        prior_6m_high = safe_float(daily["high"].iloc[-126:-1].max(), default=0.0)
        target2 = round(max(target2_candidate, prior_6m_high), 2) if prior_6m_high > target1 else target2_candidate
        risk_reward_to_target1 = (target1 - suggested_entry) / max(risk, 0.01)

        setup_gate_failures: list[str] = []
        setup_cautions: list[str] = []
        liquidity_ok = (
            avg_volume >= self.MIN_AVG_VOLUME_20
            or avg_dollar_volume >= self.MIN_AVG_DOLLAR_VOLUME_20
        )
        if not liquidity_ok:
            setup_gate_failures.append(
                _failure_reason("Both average daily volume and average daily dollar volume are below the liquidity floor.")
            )
        if market_regime == "bearish":
            setup_gate_failures.append(
                _failure_reason("Market regime is bearish because SPY/QQQ are not holding supportive 50/200 trend structure.")
            )
        if rs_3m < 0:
            setup_cautions.append(_failure_reason("Relative strength versus SPY is negative over the last 3 months."))
        if rel_volume < 0.8:
            setup_cautions.append(_failure_reason("Volume confirmation is weak for a long-term PlayBit signal."))
        is_chasing = distance_above_top_pct > self.MAX_CHASE_EXTENSION_PCT or distance_from_top_atr > self.MAX_DISTANCE_FROM_EMA_TOP_ATR
        if is_chasing:
            setup_gate_failures.append(_failure_reason("Price is too extended above the PlayBit EMA channel to be actionable."))
        if stop_distance_pct > self.MAX_REJECT_STOP_PCT:
            setup_gate_failures.append(_failure_reason("Required stop distance is too wide for this long-term swing plan."))
        if risk_reward_to_target1 < 1.2:
            setup_gate_failures.append(_failure_reason("Risk/reward to the first target is below 1.2R."))

        signal_stage = "watchlist"
        filtered_actionable = False
        if is_chasing:
            signal_stage = "late"
        elif not setup_gate_failures:
            signal_stage = "pre_trigger" if self.ENTRY_MODE == "next_bar_break" else "actionable"
            filtered_actionable = self.ENTRY_MODE != "next_bar_break"

        entry_quality = "ideal"
        if distance_above_top_pct > self.MAX_ACCEPTABLE_EXTENSION_PCT or distance_from_top_atr > 1.5:
            entry_quality = "late"
        elif distance_above_top_pct > self.MAX_IDEAL_EXTENSION_PCT:
            entry_quality = "acceptable"

        volume_score = 0.0
        if rel_volume >= 1.3:
            volume_score += 5
        elif rel_volume >= 1.0:
            volume_score += 3
        if avg_dollar_volume >= 25_000_000:
            volume_score += 3
        if safe_float(row.get("volume")) > avg_volume:
            volume_score += 2

        state_score = 0.0
        if setup_type == "fresh_bullish_turn":
            state_score += 10
        elif setup_type == "bullish_reclaim_after_shakeout":
            state_score += 8
        else:
            state_score += 7
        if bars_in_state <= 3:
            state_score += 5
        if candle_close_location(row) >= 0.7:
            state_score += 4
        if distance_above_top_pct <= self.MAX_IDEAL_EXTENSION_PCT:
            state_score += 4
        elif distance_above_top_pct <= self.MAX_ACCEPTABLE_EXTENSION_PCT:
            state_score += 2
        if stop_distance_pct <= 8:
            state_score += 2
        elif stop_distance_pct > self.MAX_ACCEPTABLE_STOP_PCT:
            state_score -= 1

        rs_score = 0.0
        if rs_1m > 0:
            rs_score += 3
        if rs_3m > 0.10:
            rs_score += 6
        elif rs_3m > 0.05:
            rs_score += 4
        elif rs_3m > 0:
            rs_score += 2
        if rs_6m > 0.10:
            rs_score += 4
        elif rs_6m > 0:
            rs_score += 2
        if safe_float(row.get("percent_from_52w_high")) >= -15:
            rs_score += 2

        setup_quality = max(0.0, min(15.0, round((state_score * 0.45) + (volume_score * 0.2) + (rs_score * 0.2) + (market_score * 0.15), 2)))
        if signal_stage == "watchlist":
            setup_quality = round(min(setup_quality, 11.0), 2)
        elif signal_stage == "late":
            setup_quality = round(min(setup_quality, 7.0), 2)
        if setup_cautions:
            setup_quality = round(max(0.0, setup_quality - min(len(setup_cautions) * 1.5, 3.0)), 2)

        state_change_time = row.get("playbit_last_state_change_time")
        if hasattr(state_change_time, "to_pydatetime"):
            state_change_time = state_change_time.to_pydatetime().isoformat()

        target1_type = "structure_based" if structure_target is not None else "risk_multiple"
        target1_reason = (
            f"Target 1 uses the nearest realistic structure at {target1:.2f}."
            if structure_target is not None
            else f"Target 1 defaults to {self.TARGET1_R:.1f}R at {target1:.2f}."
        )

        reasoning = [
            Reason(
                factor="playbit_state",
                detail=f"PlayBit state is bullish with close {close:.2f} above emaTop {ema_top:.2f}; prior state was {prior_state or 'unknown'}.",
                value=distance_above_top_pct,
            ),
            Reason(
                factor="setup_type",
                detail=f"Setup type: {setup_type.replace('_', ' ')} with {bars_in_state} bar(s) in the current bullish state.",
            ),
            Reason(
                factor="market",
                detail=f"Market regime is {market_regime}; SPY and QQQ both remain above supportive 50/200 trend structure.",
                value=market_score,
            ),
            Reason(
                factor="relative_strength",
                detail=f"Relative strength versus SPY is {rs_1m:+.1%} / {rs_3m:+.1%} / {rs_6m:+.1%} over 1M / 3M / 6M.",
                value=rs_score,
            ),
            Reason(
                factor="entry_plan",
                detail=f"Preferred entry is a next-day buy stop above {signal_high:.2f} at {suggested_entry:.2f}; stop sits at {stop:.2f}.",
                value=risk_reward_to_target1,
            ),
        ]
        if setup_gate_failures:
            reasoning.append(
                Reason(
                    factor="watchlist",
                    detail=f"Raw PlayBit event detected, but it stays watchlist-only for now because: {setup_gate_failures[0]}.",
                )
            )
        elif signal_stage == "pre_trigger":
            reasoning.append(
                Reason(
                    factor="trigger",
                    detail=f"Raw PlayBit event is valid, but entry still waits for a break above {signal_high:.2f}.",
                )
            )
        if setup_cautions:
            reasoning.append(
                Reason(
                    factor="caution",
                    detail=f"Trade quality is capped by softer context warnings: {'; '.join(setup_cautions[:2])}.",
                )
            )
        rules: list[InvalidationRule] = [
            InvalidationRule(rule=f"Daily close below PlayBit emaBot ({ema_bot:.2f})", is_time_based=False),
            InvalidationRule(rule=f"Two consecutive closes inside the PlayBit channel below emaTop ({ema_top:.2f})", is_time_based=False),
            InvalidationRule(rule=f"Break of the initial swing stop ({stop:.2f})", is_time_based=False),
            time_stop_rule(self.MAX_HOLD_BARS, "1d"),
        ]
        features = {
            "playbit_ema_length": self.PLAYBIT_EMA_LENGTH,
            "ema_top": ema_top,
            "ema_bot": ema_bot,
            "playbit_state": playbit_state,
            "prior_playbit_state": prior_state,
            "playbit_state_changed": 1.0 if state_changed else 0.0,
            "bars_in_current_state": bars_in_state,
            "raw_playbit_event_detected": 1.0,
            "raw_playbit_event_type": setup_type,
            "playbit_filtered_actionable": 1.0 if filtered_actionable else 0.0,
            "distance_above_top_percent": distance_above_top_pct,
            "distance_below_bottom_percent": safe_float(row.get("playbit_distance_below_bottom_percent"), default=0.0),
            "channel_width_percent": safe_float(row.get("playbit_channel_width_percent"), default=0.0),
            "distance_from_ema_top_atr": distance_from_top_atr,
            "distance_from_ema_bot_atr": safe_float(row.get("playbit_distance_from_bot_atr"), default=0.0),
            "last_state_change_time": state_change_time,
            "entry_mode": self.ENTRY_MODE,
            "trigger_status": "triggered" if signal_stage == "actionable" else "waiting",
            "signal_stage": signal_stage,
            "signal_mode": signal_stage,
            "signal_active_override": 1.0 if signal_stage == "actionable" else 0.0,
            "setup_gate_failures": setup_gate_failures,
            "setup_cautions": setup_cautions,
            "liquidity_gate_passed": 1.0 if liquidity_ok else 0.0,
            "entry_buffer_percent": round(self.ENTRY_BUFFER_PCT * 100, 2),
            "signal_candle_high": signal_high,
            "signal_candle_low": signal_low,
            "signal_candle_close": close,
            "setup_type": setup_type,
            "market_regime_label": market_regime,
            "market_score": market_score,
            "avg_volume_20": avg_volume,
            "avg_dollar_volume": avg_dollar_volume,
            "rel_volume": rel_volume,
            "rs_excess_1m": rs_1m,
            "rs_excess_3m": rs_3m,
            "rs_excess_6m": rs_6m,
            "risk_reward_to_target1": risk_reward_to_target1,
            "stop_distance_percent": stop_distance_pct,
            "gray_warning_bars": self.GRAY_WARNING_BARS,
            "gray_trim_bars": self.GRAY_TRIM_BARS,
            "target1_trim_percent": self.TARGET1_TRIM_PERCENT,
            "target2_trim_percent": self.TARGET2_TRIM_PERCENT,
            "runner_percent": self.RUNNER_PERCENT,
            "trailing_stop_candidate": ema_top,
            "pullback_reference_label": "PlayBit emaTop support",
            "pullback_reference_value": ema_top,
            "invalidation_level": ema_bot,
            "target1_type": target1_type,
            "target1_reason": target1_reason,
            "target2_type": "risk_multiple",
            "target2_reason": f"Target 2 extends to {self.TARGET2_R:.1f}R at {target2:.2f}; the remaining runner stays open while the PlayBit state remains bullish.",
            "runner_exit_reason": "Exit the runner on a bearish PlayBit state or a daily close below emaBot.",
            "entry_quality_bucket": entry_quality,
            "rsi": safe_float(row.get("rsi_14")),
            "atr": atr,
            "warning_earnings_days": 0.0,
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


register(PlayBitEmaLongSwingStrategy())
