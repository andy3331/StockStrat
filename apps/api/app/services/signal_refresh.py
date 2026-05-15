"""Refresh a single existing signal against current market data.

Uses the same Phase 2 pipeline as the scanner: build a ScanContext, evaluate the
strategy, run the central feature pipeline, score, and persist.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
import logging

import pandas as pd
from sqlalchemy.orm import Session, joinedload

from app.models.entities import Signal
from app.models.enums import SignalStatus
from app.models.enums import StrategyType
from app.services.bar_store import get_price_bars
from app.services.features import compute_all_metrics
from app.services.indicators import calculate_indicators
from app.services.market_data import get_market_data_provider
from app.services.regime import compute_market_regime, fetch_benchmark_frames
from app.services.scanner import (
    LOOKBACK_DAYS_BY_TIMEFRAME,
    _build_scan_context,
    _build_strategy_runner,
    _persist_features,
    _stale_threshold_minutes,
    _strategy_history,
    _suggest_position_size_pct,
    _to_datetime,
)
from app.services.scoring import calculate_weighted_score
from app.services.strategy_types import ScanContext

logger = logging.getLogger(__name__)


def _confirmation_state(triggered: bool, old_confidence: float, new_confidence: float) -> tuple[str, float]:
    delta = round(new_confidence - old_confidence, 2)
    if not triggered:
        return "failed", delta
    if delta >= 3:
        return "increasing", delta
    if delta <= -3:
        return "decreasing", delta
    return "steady", delta


def _series_value(row, key: str) -> float | None:
    try:
        value = row.get(key)
    except Exception:
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    return numeric


def _timestamp_label(value) -> str:
    ts = _to_datetime(value)
    return ts.strftime("%b %-d, %Y") if hasattr(ts, "strftime") else str(value)


def _monitoring_diagnostics(signal: Signal, ctx: ScanContext, result) -> tuple[bool, list[str], list[str], str | None, str | None]:
    trigger_failures = [reason.detail for reason in result.reasoning] if not result.triggered else []
    invalidation_evidence: list[str] = []
    management_directive: str | None = None
    management_directive_reason: str | None = None
    primary = ctx.indicators.get(signal.timeframe or "")
    if primary is None or primary.empty:
        return False, trigger_failures, invalidation_evidence, management_directive, management_directive_reason

    row = primary.iloc[-1]
    close = _series_value(row, "close")
    bar_date = _timestamp_label(row.get("timestamp"))

    if signal.strategy.strategy_type == StrategyType.EMA_TREND_CONTINUATION and close is not None:
        ema_20 = _series_value(row, "ema_20")
        atr = _series_value(row, "atr_14")
        if ema_20 is not None and close < ema_20:
            invalidation_evidence.append(
                f"Close {close:.2f} on {bar_date} finished below the 20 EMA support line at {ema_20:.2f}."
            )

        ema20_series = primary["ema_20"].dropna().tail(3) if "ema_20" in primary.columns else pd.Series(dtype=float)
        if len(ema20_series) >= 2 and float(ema20_series.iloc[-1]) <= float(ema20_series.iloc[0]):
            invalidation_evidence.append(
                f"The 20 EMA slope has flattened or rolled over by {bar_date}, which breaks the trend-continuation thesis."
            )

        if not invalidation_evidence:
            previous_row = primary.iloc[-2] if len(primary) >= 2 else None
            previous_low = _series_value(previous_row, "low") if previous_row is not None else None
            if previous_low is not None and close < previous_low:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} lost the prior day's low {previous_low:.2f} after the pullback trigger."
                )
            elif signal.target_1 and close >= signal.target_1 * 0.97:
                management_directive = "take_partial"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is within 3% of target 1 at {signal.target_1:.2f}."
                )
            elif atr is not None and ema_20 is not None and close - ema_20 <= 0.25 * atr:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is only {close - ema_20:.2f} above the 20 EMA support at {ema_20:.2f}."
                )

    if signal.strategy.strategy_type == StrategyType.OPENING_RANGE_BREAKOUT and close is not None:
        feature_snapshot = getattr(getattr(signal, "features", None), "feature_snapshot_json", {}) or {}
        or_high = _series_value(feature_snapshot, "or_high") or _series_value(getattr(result, "features", {}), "or_high")
        or_low = _series_value(feature_snapshot, "or_low") or _series_value(getattr(result, "features", {}), "or_low")
        atr = _series_value(row, "atr_14")

        if or_low is not None and close < or_low:
            invalidation_evidence.append(
                f"Close {close:.2f} on {bar_date} fell below the opening-range low {or_low:.2f}."
            )
        elif or_high is not None and close < or_high:
            invalidation_evidence.append(
                f"Close {close:.2f} on {bar_date} failed back below the opening-range high {or_high:.2f}."
            )

        if not invalidation_evidence:
            if signal.target_1 and close >= signal.target_1 * 0.97:
                management_directive = "take_partial"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is within 3% of target 1 at {signal.target_1:.2f}."
                )
            elif or_high is not None and atr is not None and close - or_high <= 0.2 * atr:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is only {close - or_high:.2f} above the OR-high pivot {or_high:.2f}."
                )

    if signal.strategy.strategy_type == StrategyType.VWAP_RECLAIM and close is not None:
        feature_snapshot = getattr(getattr(signal, "features", None), "feature_snapshot_json", {}) or {}
        vwap = _series_value(feature_snapshot, "vwap") or _series_value(getattr(result, "features", {}), "vwap")
        reclaim_low = _series_value(feature_snapshot, "reclaim_low")
        atr = _series_value(row, "atr_14")

        if vwap is not None and len(primary) >= 2:
            last_two = primary["close"].astype(float).tail(2)
            if len(last_two) == 2 and bool((last_two < vwap).all()):
                invalidation_evidence.append(
                    f"Two consecutive 5m closes into {bar_date} finished below VWAP {vwap:.2f}."
                )

        if reclaim_low is not None and len(primary) >= 3:
            last_three = primary["close"].astype(float).tail(3)
            if len(last_three) == 3 and bool((last_three < reclaim_low).all()):
                invalidation_evidence.append(
                    f"Three consecutive 5m closes into {bar_date} finished below the reclaim low {reclaim_low:.2f}."
                )

        if not invalidation_evidence:
            if signal.target_1 and close >= signal.target_1 * 0.97:
                management_directive = "take_partial"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is within 3% of target 1 at {signal.target_1:.2f}."
                )
            elif vwap is not None and atr is not None and close - vwap <= 0.2 * atr:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is only {close - vwap:.2f} above VWAP support at {vwap:.2f}."
                )

    if signal.strategy.strategy_type == StrategyType.RELATIVE_STRENGTH_PULLBACK and close is not None:
        feature_snapshot = getattr(getattr(signal, "features", None), "feature_snapshot_json", {}) or {}
        sma_50 = _series_value(feature_snapshot, "sma_50") or _series_value(row, "sma_50")
        atr = _series_value(row, "atr_14")
        if sma_50 is not None and close < sma_50:
            invalidation_evidence.append(
                f"Close {close:.2f} on {bar_date} finished below the 50 SMA support line at {sma_50:.2f}."
            )

        bench = ctx.benchmark_indicators
        if not invalidation_evidence and bench is not None and len(primary) >= 31 and len(bench) >= 31:
            stock_window = primary["close"].tail(31).astype(float).reset_index(drop=True)
            bench_window = bench["close"].tail(31).astype(float).reset_index(drop=True)
            rs_diff = stock_window.pct_change().iloc[1:] - bench_window.pct_change().iloc[1:]
            consecutive_negative = 0
            for value in reversed(rs_diff.tolist()):
                if value < 0:
                    consecutive_negative += 1
                else:
                    break
            if consecutive_negative >= 30:
                invalidation_evidence.append(
                    f"Relative strength versus SPY has been negative for {consecutive_negative} straight daily bars as of {bar_date}."
                )

        if not invalidation_evidence:
            previous_row = primary.iloc[-2] if len(primary) >= 2 else None
            previous_low = _series_value(previous_row, "low") if previous_row is not None else None
            if previous_low is not None and close < previous_low:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} lost the prior day's low {previous_low:.2f} after the 50 SMA pullback trigger."
                )
            elif signal.target_1 and close >= signal.target_1 * 0.97:
                management_directive = "take_partial"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is within 3% of target 1 at {signal.target_1:.2f}."
                )
            elif sma_50 is not None and atr is not None and close - sma_50 <= 0.25 * atr:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is only {close - sma_50:.2f} above the 50 SMA support at {sma_50:.2f}."
                )

    if signal.strategy.strategy_type == StrategyType.DAILY_DEMAND_ZONE and close is not None:
        feature_snapshot = getattr(getattr(signal, "features", None), "feature_snapshot_json", {}) or {}
        zone_high = _series_value(feature_snapshot, "zone_high")
        zone_low = _series_value(feature_snapshot, "zone_low")
        atr = _series_value(row, "atr_14")

        if zone_low is not None and close < zone_low:
            invalidation_evidence.append(
                f"Close {close:.2f} on {bar_date} finished below the demand-zone low {zone_low:.2f}."
            )
        elif zone_high is not None and len(primary) >= 2:
            last_two = primary["close"].astype(float).tail(2)
            if len(last_two) == 2 and bool((last_two < zone_high).all()):
                invalidation_evidence.append(
                    f"Two consecutive daily closes into {bar_date} finished back inside the demand zone below {zone_high:.2f}."
                )

        if not invalidation_evidence:
            if signal.target_1 and close >= signal.target_1 * 0.97:
                management_directive = "take_partial"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is within 3% of target 1 at {signal.target_1:.2f}."
                )
            elif zone_high is not None and atr is not None and close - zone_high <= 0.25 * atr:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is only {close - zone_high:.2f} above the demand-zone top {zone_high:.2f}."
                )

    if signal.strategy.strategy_type == StrategyType.LONG_TERM_TREND_ALIGNMENT and close is not None:
        feature_snapshot = getattr(getattr(signal, "features", None), "feature_snapshot_json", {}) or {}
        sma_50 = _series_value(feature_snapshot, "sma_50") or _series_value(row, "sma_50")
        atr = _series_value(row, "atr_14")
        trigger_level = _series_value(feature_snapshot, "trigger_level")
        if sma_50 is not None and atr is not None:
            threshold = sma_50 - atr
            if close < threshold:
                invalidation_evidence.append(
                    f"Close {close:.2f} on {bar_date} fell below the 50 SMA invalidation threshold {threshold:.2f} "
                    f"(50 SMA {sma_50:.2f} minus 1x ATR {atr:.2f})."
                )

        bench = ctx.benchmark_indicators
        if bench is not None and len(primary) >= 31 and len(bench) >= 31:
            stock_window = primary["close"].tail(31).astype(float).reset_index(drop=True)
            bench_window = bench["close"].tail(31).astype(float).reset_index(drop=True)
            if len(stock_window) == 31 and len(bench_window) == 31:
                stock_rets = stock_window.pct_change().iloc[1:]
                bench_rets = bench_window.pct_change().iloc[1:]
                rs_diff = stock_rets - bench_rets
                consecutive_negative = 0
                for value in reversed(rs_diff.tolist()):
                    if value < 0:
                        consecutive_negative += 1
                    else:
                        break
                if consecutive_negative >= 30:
                    invalidation_evidence.append(
                        f"Relative strength versus SPY has been negative for {consecutive_negative} straight daily bars as of {bar_date}."
                    )

        if not invalidation_evidence:
            if signal.target_1 and close >= signal.target_1 * 0.97:
                management_directive = "take_partial"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is within 3% of target 1 at {signal.target_1:.2f}."
                )
            elif sma_50 is not None and atr is not None and close - sma_50 <= 0.5 * atr:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is only {close - sma_50:.2f} above 50 SMA support at {sma_50:.2f}."
                )
            elif trigger_level is not None and close < trigger_level:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} fell back below the original breakout trigger at {trigger_level:.2f}."
                )

    if signal.strategy.strategy_type == StrategyType.PLAYBIT_EMA_LONG_SWING and close is not None:
        feature_snapshot = getattr(getattr(signal, "features", None), "feature_snapshot_json", {}) or {}
        ema_top = _series_value(feature_snapshot, "ema_top") or _series_value(row, "playbit_ema_top")
        ema_bot = _series_value(feature_snapshot, "ema_bot") or _series_value(row, "playbit_ema_bot")
        atr = _series_value(row, "atr_14")
        playbit_state = str(row.get("playbit_state") or "")
        recent_states = primary["playbit_state"].tail(2).tolist() if "playbit_state" in primary.columns else [playbit_state]

        if playbit_state == "bearish" or (ema_bot is not None and close < ema_bot):
            invalidation_evidence.append(
                f"PlayBit state turned bearish on {bar_date}: close {close:.2f} finished below emaBot {ema_bot:.2f}."
            )
        elif playbit_state == "neutral" and len(recent_states) == 2 and recent_states[-1] == "neutral" and recent_states[-2] == "neutral":
            management_directive = "tighten_stop"
            management_directive_reason = (
                f"Two consecutive neutral PlayBit closes into {bar_date} moved price back inside the channel between emaBot {ema_bot:.2f} and emaTop {ema_top:.2f}."
            )
        elif playbit_state == "neutral":
            management_directive = "tighten_stop"
            management_directive_reason = (
                f"PlayBit state shifted from green to neutral on {bar_date}; close {close:.2f} is back inside the channel below emaTop {ema_top:.2f}."
            )
        elif signal.target_1 and close >= signal.target_1 * 0.97:
            management_directive = "take_partial"
            management_directive_reason = (
                f"Close {close:.2f} on {bar_date} is within 3% of target 1 at {signal.target_1:.2f}."
            )
        elif ema_top is not None and atr is not None and close - ema_top <= 0.35 * atr:
            management_directive = "tighten_stop"
            management_directive_reason = (
                f"Close {close:.2f} on {bar_date} is only {close - ema_top:.2f} above the PlayBit emaTop support at {ema_top:.2f}."
            )

    if signal.strategy.strategy_type == StrategyType.PRIOR_DAY_LEVEL_REACTION and close is not None:
        feature_snapshot = getattr(getattr(signal, "features", None), "feature_snapshot_json", {}) or {}
        pdl = _series_value(feature_snapshot, "pdl")
        vwap = _series_value(feature_snapshot, "vwap") or _series_value(row, "vwap")
        atr = _series_value(row, "atr_14")
        pdl_stop = _series_value(feature_snapshot, "invalidation_level")

        if pdl is not None and close < pdl:
            invalidation_evidence.append(
                f"Close {close:.2f} on {bar_date} lost the prior-day low reclaim at {pdl:.2f}."
            )
        elif pdl_stop is not None and close < pdl_stop:
            invalidation_evidence.append(
                f"Close {close:.2f} on {bar_date} broke the hard PDL invalidation level at {pdl_stop:.2f}."
            )

        if not invalidation_evidence:
            if signal.target_1 and close >= signal.target_1 * 0.97:
                management_directive = "take_partial"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is within 3% of target 1 at {signal.target_1:.2f}."
                )
            elif vwap is not None and close < vwap:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} slipped back below VWAP at {vwap:.2f} after the reclaim."
                )
            elif pdl is not None and atr is not None and close - pdl <= 0.25 * atr:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is only {close - pdl:.2f} above the prior-day low {pdl:.2f}."
                )

    if signal.strategy.strategy_type == StrategyType.STAGE_2_BREAKOUT and close is not None:
        feature_snapshot = getattr(getattr(signal, "features", None), "feature_snapshot_json", {}) or {}
        base_high = _series_value(feature_snapshot, "base_high")
        base_mid = _series_value(feature_snapshot, "base_mid") or _series_value(feature_snapshot, "invalidation_level")
        sma_150 = _series_value(feature_snapshot, "sma_150")
        atr = _series_value(row, "atr_14")

        if base_mid is not None and close < base_mid:
            invalidation_evidence.append(
                f"Close {close:.2f} on {bar_date} failed below the base midpoint invalidation level at {base_mid:.2f}."
            )
        elif sma_150 is not None and close < sma_150:
            invalidation_evidence.append(
                f"Close {close:.2f} on {bar_date} lost the 150-day SMA trend floor at {sma_150:.2f}."
            )

        if not invalidation_evidence:
            if signal.target_1 and close >= signal.target_1 * 0.97:
                management_directive = "take_partial"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is within 3% of target 1 at {signal.target_1:.2f}."
                )
            elif base_high is not None and close < base_high:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} fell back below the breakout pivot at {base_high:.2f}."
                )
            elif base_mid is not None and atr is not None and close - base_mid <= 0.35 * atr:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is only {close - base_mid:.2f} above the base midpoint support at {base_mid:.2f}."
                )

    if signal.strategy.strategy_type == StrategyType.VOLATILITY_CONTRACTION_BREAKOUT and close is not None:
        feature_snapshot = getattr(getattr(signal, "features", None), "feature_snapshot_json", {}) or {}
        breakout_pivot = _series_value(feature_snapshot, "prior_7_high")
        seven_bar_low = _series_value(feature_snapshot, "seven_bar_low") or _series_value(feature_snapshot, "invalidation_level")
        atr = _series_value(row, "atr_14")

        if seven_bar_low is not None and close < seven_bar_low:
            invalidation_evidence.append(
                f"Close {close:.2f} on {bar_date} broke below the 7-bar support low at {seven_bar_low:.2f}."
            )

        if not invalidation_evidence:
            if signal.target_1 and close >= signal.target_1 * 0.97:
                management_directive = "take_partial"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is within 3% of target 1 at {signal.target_1:.2f}."
                )
            elif breakout_pivot is not None and close < breakout_pivot:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} slipped back inside the breakout range below {breakout_pivot:.2f}."
                )
            elif seven_bar_low is not None and atr is not None and close - seven_bar_low <= 0.35 * atr:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is only {close - seven_bar_low:.2f} above the 7-bar support low {seven_bar_low:.2f}."
                )

    if signal.strategy.strategy_type == StrategyType.RSI_RESET and close is not None:
        feature_snapshot = getattr(getattr(signal, "features", None), "feature_snapshot_json", {}) or {}
        sma_50 = _series_value(feature_snapshot, "sma_50") or _series_value(row, "sma_50")
        reset_low = _series_value(feature_snapshot, "reset_low")
        atr = _series_value(row, "atr_14")
        rsi = _series_value(row, "rsi_14")

        if sma_50 is not None and close < sma_50:
            invalidation_evidence.append(
                f"Close {close:.2f} on {bar_date} finished below the 50 SMA trend floor at {sma_50:.2f}."
            )

        if not invalidation_evidence:
            if signal.target_1 and close >= signal.target_1 * 0.97:
                management_directive = "take_partial"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is within 3% of target 1 at {signal.target_1:.2f}."
                )
            elif reset_low is not None and close < reset_low:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} lost the reset-zone low at {reset_low:.2f}."
                )
            elif rsi is not None and rsi < 50:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"RSI cooled back below 50 to {rsi:.1f} on {bar_date}, which weakens the reset continuation."
                )
            elif sma_50 is not None and atr is not None and close - sma_50 <= 0.35 * atr:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is only {close - sma_50:.2f} above 50 SMA support at {sma_50:.2f}."
                )

    if signal.strategy.strategy_type == StrategyType.DAILY_BULL_FLAG and close is not None:
        feature_snapshot = getattr(getattr(signal, "features", None), "feature_snapshot_json", {}) or {}
        flag_high = _series_value(feature_snapshot, "flag_high")
        flag_low = _series_value(feature_snapshot, "flag_low")
        pole_38_2 = _series_value(feature_snapshot, "pole_38_2")
        atr = _series_value(row, "atr_14")

        if flag_low is not None and close < flag_low:
            invalidation_evidence.append(
                f"Close {close:.2f} on {bar_date} failed below the flag low at {flag_low:.2f}."
            )
        elif pole_38_2 is not None and close < pole_38_2:
            invalidation_evidence.append(
                f"Close {close:.2f} on {bar_date} lost the 38.2% pole retrace support at {pole_38_2:.2f}."
            )

        if not invalidation_evidence:
            if signal.target_1 and close >= signal.target_1 * 0.97:
                management_directive = "take_partial"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is within 3% of target 1 at {signal.target_1:.2f}."
                )
            elif flag_high is not None and close < flag_high:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} fell back below the flag breakout pivot at {flag_high:.2f}."
                )
            elif flag_low is not None and atr is not None and close - flag_low <= 0.35 * atr:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is only {close - flag_low:.2f} above the flag low {flag_low:.2f}."
                )

    if signal.strategy.strategy_type == StrategyType.MAJOR_SUPPORT_RETEST and close is not None:
        feature_snapshot = getattr(getattr(signal, "features", None), "feature_snapshot_json", {}) or {}
        sma_200 = _series_value(feature_snapshot, "sma_200") or _series_value(row, "sma_200")
        atr = _series_value(row, "atr_14")
        midpoint_3 = _series_value(feature_snapshot, "midpoint_3")

        if sma_200 is not None and atr is not None and close < sma_200 - atr:
            invalidation_evidence.append(
                f"Close {close:.2f} on {bar_date} fell below the 200 SMA invalidation threshold {sma_200 - atr:.2f}."
            )

        if not invalidation_evidence:
            if signal.target_1 and close >= signal.target_1 * 0.97:
                management_directive = "take_partial"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is within 3% of target 1 at {signal.target_1:.2f}."
                )
            elif midpoint_3 is not None and close < midpoint_3:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} fell back below the reversal trigger midpoint at {midpoint_3:.2f}."
                )
            elif sma_200 is not None and atr is not None and close - sma_200 <= 0.35 * atr:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is only {close - sma_200:.2f} above 200 SMA support at {sma_200:.2f}."
                )

    if signal.strategy.strategy_type == StrategyType.WEEKLY_DEMAND_ZONE and close is not None:
        feature_snapshot = getattr(getattr(signal, "features", None), "feature_snapshot_json", {}) or {}
        zone_high = _series_value(feature_snapshot, "zone_high")
        zone_low = _series_value(feature_snapshot, "zone_low")
        atr = _series_value(row, "atr_14")

        if zone_low is not None and close < zone_low:
            invalidation_evidence.append(
                f"Close {close:.2f} on {bar_date} finished below the weekly demand-zone low {zone_low:.2f}."
            )
        elif zone_high is not None and len(primary) >= 2:
            last_two = primary["close"].astype(float).tail(2)
            if len(last_two) == 2 and bool((last_two < zone_high).all()):
                invalidation_evidence.append(
                    f"Two consecutive daily closes into {bar_date} finished back inside the weekly demand zone below {zone_high:.2f}."
                )

        if not invalidation_evidence:
            if signal.target_1 and close >= signal.target_1 * 0.97:
                management_directive = "take_partial"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is within 3% of target 1 at {signal.target_1:.2f}."
                )
            elif zone_high is not None and close < zone_high:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} fell back below the weekly zone top at {zone_high:.2f}."
                )
            elif zone_low is not None and atr is not None and close - zone_low <= 0.35 * atr:
                management_directive = "tighten_stop"
                management_directive_reason = (
                    f"Close {close:.2f} on {bar_date} is only {close - zone_low:.2f} above the weekly demand-zone low {zone_low:.2f}."
                )

    return bool(invalidation_evidence), trigger_failures, invalidation_evidence, management_directive, management_directive_reason


def _fallback_invalidation_rules(signal: Signal, ctx: ScanContext) -> list[str]:
    primary = ctx.indicators.get(signal.timeframe or "")
    max_hold_bars = (
        (signal.reasoning_json.get("meta", {}) or {}).get("max_hold_bars")
        or (signal.strategy.parameters_json or {}).get("max_hold_bars")
        or getattr(_build_strategy_runner(signal.strategy), "MAX_HOLD_BARS", 0)
        or 0
    )
    rules: list[str] = []
    if primary is None or primary.empty:
        return signal.invalidation_json or rules

    row = primary.iloc[-1]
    if signal.strategy.strategy_type == StrategyType.LONG_TERM_TREND_ALIGNMENT:
        sma_50 = _series_value(row, "sma_50")
        if sma_50 is not None:
            rules.append(f"Close below 50 SMA ({sma_50:.2f}) by 1x ATR")
        rules.append("Relative strength turns negative vs SPY for 30+ bars")
        if max_hold_bars:
            rules.append(f"Time stop after {max_hold_bars} 1d bars without target hit")
    return signal.invalidation_json or rules


def refresh_signal(db: Session, signal_id: int) -> Signal | None:
    signal = (
        db.query(Signal)
        .options(joinedload(Signal.symbol), joinedload(Signal.strategy), joinedload(Signal.features))
        .filter(Signal.id == signal_id)
        .first()
    )
    if signal is None:
        return None

    provider = get_market_data_provider()
    strategy_def = signal.strategy
    runner = _build_strategy_runner(strategy_def)
    if runner is None:
        return signal

    primary_tf = runner.primary_timeframe
    end = datetime.now(UTC)

    # Build per-timeframe data for ScanContext.
    # Use prefer_cache=True so we read from DB cache when bars were recently
    # fetched by a scan, avoiding redundant API calls for a single-ticker refresh.
    bars_map = {}
    indicators_map = {}
    for tf in runner.required_timeframes:
        days = LOOKBACK_DAYS_BY_TIMEFRAME.get(tf, 365)
        start = end - timedelta(days=days)
        try:
            bars = get_price_bars(db, signal.symbol, tf, start, end, provider=provider, min_rows=30, prefer_cache=True)
        except Exception:
            logger.exception("Failed to refresh bars for %s tf=%s", signal.symbol.ticker, tf)
            continue
        if bars.empty or len(bars) < 30:
            continue
        bars_map[tf] = bars
        indicators_map[tf] = calculate_indicators(bars, timeframe=tf)

    if primary_tf not in bars_map:
        return signal

    try:
        snapshot = provider.get_symbol_snapshot(signal.symbol.ticker)
    except Exception:
        logger.exception("Snapshot failed for %s", signal.symbol.ticker)
        snapshot = {}

    regime, benchmark_bars, benchmark_indicators = compute_market_regime(db, provider)
    benchmark_frames, benchmark_indicator_frames = fetch_benchmark_frames(db, provider)
    history = _strategy_history(db, strategy_def.id)

    ctx: ScanContext = _build_scan_context(
        symbol=signal.symbol,
        horizon=strategy_def.horizon,
        bars=bars_map,
        indicators=indicators_map,
        benchmark_bars=benchmark_bars,
        benchmark_indicators=benchmark_indicators,
        benchmark_frames=benchmark_frames,
        benchmark_indicator_frames=benchmark_indicator_frames,
        regime=regime,
        history=history,
        snapshot=snapshot,
        primary_tf=primary_tf,
        end=end,
    )

    try:
        result = runner.evaluate(ctx)
    except Exception:
        logger.exception("Strategy evaluate failed during refresh: %s", strategy_def.name)
        return signal

    # Preserve the original trade definition while re-evaluating the thesis.
    # A refresh is for monitoring an existing signal, not rewriting its entry.
    live_entry = signal.entry_price
    live_stop = signal.stop_price
    live_target1 = signal.target_1
    live_target2 = signal.target_2

    metrics = compute_all_metrics(
        ctx,
        setup_quality=result.setup_quality,
        entry=live_entry,
        stop=live_stop,
        target1=live_target1,
        target2=live_target2,
    )
    metrics_with_meta = {
        **metrics,
        "data_age_minutes": ctx.data_age_minutes,
        "sample_size": history.sample_size,
    }
    score = calculate_weighted_score(
        metrics_with_meta,
        strategy_def.weights_json,
        [r.rule for r in result.invalidation_rules],
    )

    primary_bars = ctx.bars[primary_tf]
    latest_bar_time = _to_datetime(primary_bars.iloc[-1]["timestamp"])
    is_stale = ctx.data_age_minutes > _stale_threshold_minutes(primary_tf)
    hard_invalidated, trigger_failures, invalidation_evidence, management_directive, management_directive_reason = _monitoring_diagnostics(signal, ctx, result)
    confirmation_state, confidence_delta = _confirmation_state(
        result.triggered, signal.confidence_score, score.total_score
    )
    if hard_invalidated:
        confirmation_state = "failed"
    elif not result.triggered and confirmation_state == "failed":
        confirmation_state = "decreasing"

    source_warnings = []
    if provider.source_name == "mock":
        source_warnings.append("Mock market data is active. Set Alpaca API keys to switch to live data.")
    if is_stale:
        source_warnings.append(
            f"Signal data is stale for {primary_tf} (latest source bar is {ctx.data_age_minutes} minutes old)."
        )
    if not result.triggered:
        source_warnings.append("The original trigger conditions are no longer fully confirmed on the latest refresh.")
    if invalidation_evidence:
        source_warnings.append("A strategy-specific invalidation condition has fired on refresh.")

    bullets = [r.detail for r in result.reasoning] + score.explanation_bullets

    signal.data_source = provider.source_name
    signal.timeframe = primary_tf
    signal.confidence_score = score.total_score
    preserved_max_hold_bars = (
        result.max_hold_bars
        or signal.reasoning_json.get("meta", {}).get("max_hold_bars")
        or (signal.strategy.parameters_json or {}).get("max_hold_bars")
        or getattr(runner, "MAX_HOLD_BARS", 0)
        or 0
    )

    signal.reasoning_json = {
        "bullets": bullets,
        "meta": {
            "data_source": provider.source_name,
            "scan_batch_id": signal.reasoning_json.get("meta", {}).get("scan_batch_id"),
            "timeframe": primary_tf,
            "source_bar_time": latest_bar_time.isoformat(),
            "latest_market_price": ctx.latest_market_price,
            "price_gap_pct": None,
            "data_age_minutes": ctx.data_age_minutes,
            "is_stale": is_stale,
            "signal_active": result.triggered,
            "hard_invalidation": hard_invalidated,
            "trigger_failures": trigger_failures,
            "invalidation_evidence": invalidation_evidence,
            "management_directive": management_directive,
            "management_directive_reason": management_directive_reason,
            "confirmation_state": confirmation_state,
            "confidence_delta": confidence_delta,
            "last_refreshed_at": end.isoformat(),
            "regime": regime.as_dict(),
            "raw_score": score.raw_score,
            "is_calibrated": score.is_calibrated,
            "max_hold_bars": preserved_max_hold_bars,
        },
    }
    signal.score_breakdown_json = score.score_breakdown
    signal.warnings_json = score.warnings + source_warnings + [
        "This is not financial advice.",
        "Confidence is model-based and historical, not certainty.",
    ]
    merged_rules: list[str] = []
    for rule in (signal.invalidation_json or []) + [r.rule for r in result.invalidation_rules] + _fallback_invalidation_rules(signal, ctx):
        if rule and rule not in merged_rules:
            merged_rules.append(rule)
    signal.invalidation_json = merged_rules
    if signal.status in {SignalStatus.OPEN, SignalStatus.INVALIDATED}:
        if hard_invalidated:
            signal.status = SignalStatus.INVALIDATED
        else:
            signal.status = SignalStatus.OPEN

    _persist_features(
        db,
        signal=signal,
        metrics=metrics,
        feature_snapshot=result.features,
        regime=regime,
        primary_indicators=ctx.indicators[primary_tf],
        suggested_position_size_pct=_suggest_position_size_pct(result.entry, result.stop),
    )

    db.commit()
    db.refresh(signal)
    return signal
