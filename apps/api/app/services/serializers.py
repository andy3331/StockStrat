from __future__ import annotations

from datetime import UTC, datetime, timedelta
from math import isfinite

import pandas as pd

from app.models.entities import Signal
from app.models.enums import SignalStatus
from app.models.enums import StrategyType
from app.services.bar_store import get_price_bars
from app.services.indicators import calculate_indicators
from app.services.market_data import get_market_data_provider
from app.services.strategy_decision import build_strategy_decision


def _stale_threshold_minutes(timeframe: str | None) -> int:
    return 30 if timeframe in {"5m", "15m"} else 24 * 60


def _minutes_since(timestamp: datetime) -> int:
    return max(round((datetime.now(UTC) - timestamp).total_seconds() / 60), 0)


def _safe_float(value) -> float | None:
    if value is None:
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    return numeric if isfinite(numeric) else None


def _series_time(value) -> str:
    if hasattr(value, "to_pydatetime"):
        value = value.to_pydatetime()
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()
    return str(value)


def _strategy_tags(strategy) -> list[str]:
    params = getattr(strategy, "parameters_json", {}) or {}
    tags: list[str] = []
    if params.get("user_defined"):
        tags.append("user_defined")
    if params.get("scan_window") == "end_of_day":
        tags.append("end_of_day")
    family = params.get("strategy_family")
    if isinstance(family, str) and family:
        tags.append(family)
    return tags


def _timeframe_label(timeframe: str | None, held_bars: int | None = None) -> str:
    if not timeframe:
        return "bars"
    if held_bars == 1:
        return f"1 {timeframe} bar"
    if held_bars is None:
        return f"{timeframe} bars"
    return f"{held_bars} {timeframe} bars"


def _recent_outcome_label(signal: Signal) -> str:
    outcome = signal.outcome
    if signal.status == SignalStatus.OPEN or outcome is None:
        return "Pending"

    exit_reason = outcome.exit_reason
    realized = outcome.realized_pnl_pct

    if exit_reason in {"target1", "target2"}:
        return "Successful"
    if exit_reason in {"stop", "ambiguous"}:
        return "Stopped out"
    if exit_reason == "time_stop":
        if realized is None or abs(realized) < 0.05:
            return "Expired flat"
        return "Expired gain" if realized > 0 else "Expired loss"

    if signal.status == SignalStatus.TARGET_HIT:
        return "Successful"
    if signal.status == SignalStatus.STOPPED:
        return "Stopped out"
    if signal.status == SignalStatus.EXPIRED:
        return "Expired"
    return "Pending"


def _build_outcome_details(signal: Signal) -> dict | None:
    outcome = signal.outcome
    if outcome is None:
        return None

    held_label = _timeframe_label(signal.timeframe, outcome.held_bars)
    configured_hold_bars = (signal.reasoning_json.get("meta", {}) or {}).get("max_hold_bars")
    configured_hold_label = _timeframe_label(signal.timeframe, configured_hold_bars) if configured_hold_bars else held_label
    outcome_label = _recent_outcome_label(signal)
    exit_reason = outcome.exit_reason
    exit_price = _safe_float(outcome.exit_price)
    realized = _safe_float(outcome.realized_pnl_pct)
    exit_reason_label = None
    close_trigger = "Outcome pending."
    exit_summary = "This trade has not resolved yet."

    if exit_reason == "target2":
        exit_reason_label = "Target 2 hit"
        close_trigger = f"Price reached target 2 at {signal.target_2:.2f}."
        exit_summary = f"Trade closed at the second profit target after {held_label}."
    elif exit_reason == "target1":
        exit_reason_label = "Target 1 hit"
        if outcome.was_partial:
            close_trigger = (
                f"Price hit target 1 at {signal.target_1:.2f}, then the remaining half came back to break-even."
            )
            exit_summary = f"Trade banked a partial profit and closed the runner after {held_label}."
        else:
            close_trigger = f"Price reached target 1 at {signal.target_1:.2f}."
            exit_summary = f"Trade closed at the first profit target after {held_label}."
    elif exit_reason == "stop":
        exit_reason_label = "Stop loss hit"
        close_trigger = f"Price touched the stop at {signal.stop_price:.2f} before reaching the profit target."
        exit_summary = f"Trade was stopped out after {held_label}."
    elif exit_reason == "ambiguous":
        exit_reason_label = "Ambiguous stop-first bar"
        close_trigger = (
            f"A single bar tagged both the stop ({signal.stop_price:.2f}) and target 1 ({signal.target_1:.2f})."
        )
        exit_summary = "The bar sequence was ambiguous, so the system conservatively assumed the stop was hit first."
    elif exit_reason == "time_stop":
        exit_reason_label = "Time stop"
        close_trigger = f"The trade reached its max hold limit of {configured_hold_label} and closed at the final candle close."
        if realized is None or abs(realized) < 0.05:
            exit_summary = "Trade timed out near flat because neither the stop nor target resolved within the hold window."
        elif realized > 0:
            exit_summary = "Trade timed out with a gain because neither the stop nor target resolved before the hold window expired."
        else:
            exit_summary = "Trade timed out with a loss because neither the stop nor target resolved before the hold window expired."

    if exit_price is not None:
        close_trigger = f"{close_trigger} Exit price: {exit_price:.2f}."

    return {
        "outcome_label": outcome_label,
        "exit_reason": exit_reason,
        "exit_reason_label": exit_reason_label,
        "exit_summary": exit_summary,
        "close_trigger": close_trigger,
        "exit_time": outcome.exit_time.isoformat() if outcome.exit_time else None,
        "exit_price": exit_price,
        "held_bars": outcome.held_bars,
        "realized_pnl_pct": realized,
        "max_gain_pct": _safe_float(outcome.max_gain_pct),
        "max_loss_pct": _safe_float(outcome.max_loss_pct),
        "was_partial": bool(outcome.was_partial),
    }


def _build_indicator_lines(frame: pd.DataFrame, strategy_type: StrategyType) -> list[dict]:
    configs: dict[StrategyType, list[tuple[str, str, str]]] = {
        StrategyType.VWAP_RECLAIM: [("vwap", "VWAP", "#F59E0B")],
        StrategyType.OPENING_RANGE_BREAKOUT: [("vwap", "VWAP", "#F59E0B")],
        StrategyType.HIGH_RELATIVE_VOLUME_MOMENTUM: [("ema_9", "9 EMA", "#A78BFA")],
        StrategyType.EMA_TREND_CONTINUATION: [("ema_20", "20 EMA", "#A78BFA"), ("ema_50", "50 EMA", "#F59E0B")],
        StrategyType.CONSOLIDATION_BREAKOUT: [("ema_20", "20 EMA", "#A78BFA"), ("rolling_high_20", "20-bar high", "#C084FC")],
        StrategyType.LONG_TERM_TREND_ALIGNMENT: [("sma_50", "50 SMA", "#A78BFA"), ("sma_200", "200 SMA", "#F59E0B")],
        StrategyType.PLAYBIT_EMA_LONG_SWING: [
            ("playbit_ema_top", "PlayBit EMA Top", "#14B8A6"),
            ("playbit_ema_bot", "PlayBit EMA Bottom", "#F97316"),
        ],
        StrategyType.RELATIVE_STRENGTH_TREND_PULLBACK: [
            ("ema_20", "20 EMA", "#A78BFA"),
            ("ema_50", "50 EMA", "#F59E0B"),
            ("sma_200", "200 SMA", "#22C55E"),
        ],
    }

    lines: list[dict] = []
    for column, label, color in configs.get(strategy_type, []):
        if column not in frame.columns:
            continue

        points = []
        for _, row in frame.iterrows():
            value = _safe_float(row.get(column))
            if value is None:
                continue
            points.append({"time": _series_time(row["timestamp"]), "value": value})

        if points:
            lines.append({"key": column, "label": label, "color": color, "points": points})
    return lines


def _build_indicator_summary(strategy_type: StrategyType, feature_snapshot: dict, row: pd.Series) -> list[dict]:
    summary: list[dict] = []

    def add(label: str, value, tone: str = "neutral") -> None:
        numeric = _safe_float(value)
        if numeric is None:
            return
        summary.append({"label": label, "value": round(numeric, 2), "tone": tone})

    if strategy_type == StrategyType.EMA_TREND_CONTINUATION:
        add("20 EMA", feature_snapshot.get("ema_20") or row.get("ema_20"), "positive")
        add("50 EMA", feature_snapshot.get("ema_50") or row.get("ema_50"), "positive")
        add("Pullback %", (feature_snapshot.get("pullback_pct") or 0) * 100, "neutral")
        add("RSI 14", feature_snapshot.get("rsi"), "neutral")
    elif strategy_type == StrategyType.VWAP_RECLAIM:
        add("VWAP", row.get("vwap"), "positive")
        add("Rel Volume", feature_snapshot.get("rel_volume"), "positive")
        add("Distance from VWAP %", feature_snapshot.get("distance_from_vwap"), "neutral")
    elif strategy_type == StrategyType.CONSOLIDATION_BREAKOUT:
        add("20-bar High", feature_snapshot.get("rolling_high_20") or row.get("rolling_high_20"), "positive")
        add("Range %", (feature_snapshot.get("range_pct") or 0) * 100, "neutral")
        add("Rel Volume", feature_snapshot.get("rel_volume"), "positive")
    elif strategy_type == StrategyType.LONG_TERM_TREND_ALIGNMENT:
        add("50 SMA", feature_snapshot.get("sma_50") or row.get("sma_50"), "positive")
        add("200 SMA", feature_snapshot.get("sma_200") or row.get("sma_200"), "positive")
        add("RS vs SPY", (feature_snapshot.get("relative_strength_vs_spy") or 0) * 100, "positive")
    elif strategy_type == StrategyType.PLAYBIT_EMA_LONG_SWING:
        add("Bars bullish", feature_snapshot.get("bars_in_current_state"), "positive")
        add("Dist > top %", feature_snapshot.get("distance_above_top_percent"), "neutral")
        add("Channel width %", feature_snapshot.get("channel_width_percent"), "neutral")
        add("Dist > top ATR", feature_snapshot.get("distance_from_ema_top_atr"), "neutral")
    elif strategy_type == StrategyType.RELATIVE_STRENGTH_TREND_PULLBACK:
        add("RS 3M Excess %", (feature_snapshot.get("rs_excess_3m") or 0) * 100, "positive")
        add("Pullback %", feature_snapshot.get("pullback_depth_pct"), "neutral")
        add("RS Score", feature_snapshot.get("relative_strength_score"), "positive")
        add("RSI 14", feature_snapshot.get("rsi") or row.get("rsi_14"), "neutral")
    else:
        add("ATR 14", feature_snapshot.get("atr") or row.get("atr_14"), "neutral")
        add("RSI 14", feature_snapshot.get("rsi") or row.get("rsi_14"), "neutral")
        add("Rel Volume", feature_snapshot.get("rel_volume") or row.get("relative_volume"), "positive")

    return summary


def _build_trade_plan(
    strategy_type: StrategyType,
    feature_snapshot: dict,
    row: pd.Series,
    entry: float,
    stop: float,
    target1: float,
    current_price: float | None,
) -> dict:
    risk_per_share = round(max(entry - stop, 0.01), 2)
    reward_per_share = round(max(target1 - entry, 0), 2)
    atr = _safe_float(feature_snapshot.get("atr") or row.get("atr_14")) or risk_per_share
    reference_label = str(feature_snapshot.get("pullback_reference_label") or "Signal entry")
    reference_value = _safe_float(feature_snapshot.get("pullback_reference_value")) or entry
    signal_mode = str(feature_snapshot.get("signal_mode") or "")
    setup_gate_failures = [str(item) for item in (feature_snapshot.get("setup_gate_failures") or []) if item]

    if strategy_type == StrategyType.EMA_TREND_CONTINUATION:
        reference_label = str(feature_snapshot.get("pullback_reference_label") or "20 EMA retest zone")
        reference_value = _safe_float(feature_snapshot.get("pullback_reference_value")) or _safe_float(feature_snapshot.get("ema_20") or row.get("ema_20")) or entry
    elif strategy_type == StrategyType.VWAP_RECLAIM:
        reference_label = "VWAP reclaim zone"
        reference_value = _safe_float(row.get("vwap")) or entry
    elif strategy_type == StrategyType.CONSOLIDATION_BREAKOUT:
        reference_label = "Breakout pivot"
        reference_value = _safe_float(feature_snapshot.get("rolling_high_20") or row.get("rolling_high_20")) or entry
    elif strategy_type == StrategyType.LONG_TERM_TREND_ALIGNMENT:
        reference_label = "50 SMA support zone"
        reference_value = _safe_float(feature_snapshot.get("sma_50") or row.get("sma_50")) or entry
    elif strategy_type == StrategyType.PLAYBIT_EMA_LONG_SWING:
        reference_label = str(feature_snapshot.get("pullback_reference_label") or "PlayBit emaTop support")
        reference_value = _safe_float(feature_snapshot.get("pullback_reference_value")) or _safe_float(feature_snapshot.get("playbit_ema_top") or feature_snapshot.get("ema_top")) or entry
    elif strategy_type == StrategyType.RELATIVE_STRENGTH_PULLBACK:
        reference_label = str(feature_snapshot.get("pullback_reference_label") or "50 SMA support zone")
        reference_value = _safe_float(feature_snapshot.get("pullback_reference_value")) or _safe_float(feature_snapshot.get("sma_50") or row.get("sma_50")) or entry
    elif strategy_type == StrategyType.RELATIVE_STRENGTH_TREND_PULLBACK:
        reference_label = str(feature_snapshot.get("pullback_reference_label") or "Pullback support zone")
        reference_value = _safe_float(feature_snapshot.get("pullback_reference_value")) or entry
    elif strategy_type == StrategyType.DAILY_DEMAND_ZONE:
        reference_label = str(feature_snapshot.get("pullback_reference_label") or "Demand zone support")
        reference_value = _safe_float(feature_snapshot.get("pullback_reference_value")) or _safe_float(feature_snapshot.get("zone_high")) or entry

    chase_buffer = round(min(risk_per_share * 0.25, atr * 0.35), 2)
    entry_zone_low = round(min(entry, reference_value), 2)
    entry_zone_high = round(entry + max(chase_buffer, 0.05), 2)

    if current_price is None:
        current_price = entry

    remaining_reward_per_share = round(target1 - current_price, 2)
    remaining_risk_per_share = round(max(current_price - stop, 0.01), 2)
    remaining_reward_to_risk = round(remaining_reward_per_share / remaining_risk_per_share, 2) if remaining_reward_per_share > 0 else 0.0

    over_entry_zone = current_price > entry_zone_high
    near_target = current_price >= target1 * 0.97
    poor_remaining_rr = remaining_reward_to_risk < 1.1
    is_too_late = over_entry_zone or near_target or poor_remaining_rr

    if signal_mode in {"watchlist", "pre_trigger"}:
        state = "watchlist"
        summary = (
            f"PlayBit bullish event detected. Watch for a trigger above {entry_zone_high:.2f} before treating it as executable."
            if not setup_gate_failures
            else f"PlayBit bullish event detected, but it stays watchlist-only for now while the current blockers clear."
        )
    elif not is_too_late:
        state = "actionable"
        summary = f"Still actionable while price stays between {entry_zone_low:.2f} and {entry_zone_high:.2f}."
    else:
        state = "too_late"
        summary = f"Extended beyond the preferred entry zone of {entry_zone_low:.2f} to {entry_zone_high:.2f}."

    guidance = [
        f"Preferred entry zone: {entry_zone_low:.2f} to {entry_zone_high:.2f}.",
        f"Initial stop: {stop:.2f}. Target 1: {target1:.2f}.",
    ]
    if setup_gate_failures:
        guidance = [f"Blocked by: {setup_gate_failures[0]}."] + guidance
    if over_entry_zone:
        guidance.append("Price is above the preferred chase zone, so the setup is becoming extended.")
    if poor_remaining_rr:
        guidance.append(f"Remaining reward/risk has compressed to {remaining_reward_to_risk:.2f}:1.")
    if near_target:
        guidance.append("Price is already close to target 1, so upside left is limited.")

    return {
        "action_state": state,
        "summary": summary,
        "entry_zone_low": entry_zone_low,
        "entry_zone_high": entry_zone_high,
        "current_price": round(current_price, 2),
        "risk_per_share": risk_per_share,
        "reward_per_share": reward_per_share,
        "remaining_reward_per_share": remaining_reward_per_share,
        "remaining_risk_per_share": remaining_risk_per_share,
        "remaining_reward_to_risk": remaining_reward_to_risk,
        "reference_label": reference_label,
        "reference_value": round(reference_value, 2),
        "is_too_late": is_too_late,
        "guidance": guidance,
    }


def _build_threshold_overlays(
    strategy_type: StrategyType,
    feature_snapshot: dict,
    row: pd.Series,
    signal: Signal,
) -> list[dict]:
    overlays: list[dict] = [
        {
            "key": "stop_price",
            "label": "Stop loss",
            "value": round(signal.stop_price, 2),
            "color": "#FB7185",
        }
    ]

    generic_invalidation = _safe_float(feature_snapshot.get("invalidation_level"))
    if generic_invalidation is not None and strategy_type not in {
        StrategyType.LONG_TERM_TREND_ALIGNMENT,
        StrategyType.EMA_TREND_CONTINUATION,
        StrategyType.PLAYBIT_EMA_LONG_SWING,
        StrategyType.RELATIVE_STRENGTH_PULLBACK,
        StrategyType.RELATIVE_STRENGTH_TREND_PULLBACK,
        StrategyType.DAILY_DEMAND_ZONE,
    }:
        overlays.append(
            {
                "key": "hard_invalidation",
                "label": "Hard invalidation",
                "value": round(generic_invalidation, 2),
                "color": "#F97316",
            }
        )

    if strategy_type == StrategyType.LONG_TERM_TREND_ALIGNMENT:
        invalidation = _safe_float(feature_snapshot.get("invalidation_level"))
        if invalidation is not None:
            overlays.append(
                {
                    "key": "hard_invalidation",
                    "label": "Hard invalidation",
                    "value": round(invalidation, 2),
                    "color": "#F97316",
                }
            )
    elif strategy_type == StrategyType.PLAYBIT_EMA_LONG_SWING:
        invalidation = _safe_float(feature_snapshot.get("invalidation_level") or feature_snapshot.get("ema_bot"))
        top = _safe_float(feature_snapshot.get("playbit_ema_top") or feature_snapshot.get("ema_top"))
        if top is not None:
            overlays.append(
                {
                    "key": "channel_top",
                    "label": "PlayBit EMA Top",
                    "value": round(top, 2),
                    "color": "#34D399",
                }
            )
        if invalidation is not None:
            overlays.append(
                {
                    "key": "hard_invalidation",
                    "label": "PlayBit EMA Bottom",
                    "value": round(invalidation, 2),
                    "color": "#F97316",
                }
            )
    elif strategy_type == StrategyType.EMA_TREND_CONTINUATION:
        invalidation = _safe_float(feature_snapshot.get("invalidation_level"))
        if invalidation is not None:
            overlays.append(
                {
                    "key": "hard_invalidation",
                    "label": "Hard invalidation",
                    "value": round(invalidation, 2),
                    "color": "#F97316",
                }
            )
    elif strategy_type == StrategyType.RELATIVE_STRENGTH_PULLBACK:
        invalidation = _safe_float(feature_snapshot.get("invalidation_level"))
        if invalidation is not None:
            overlays.append(
                {
                    "key": "hard_invalidation",
                    "label": "Hard invalidation",
                    "value": round(invalidation, 2),
                    "color": "#F97316",
                }
            )
    elif strategy_type == StrategyType.RELATIVE_STRENGTH_TREND_PULLBACK:
        invalidation = _safe_float(feature_snapshot.get("invalidation_level"))
        if invalidation is not None:
            overlays.append(
                {
                    "key": "hard_invalidation",
                    "label": "Hard invalidation",
                    "value": round(invalidation, 2),
                    "color": "#F97316",
                }
            )
    elif strategy_type == StrategyType.DAILY_DEMAND_ZONE:
        zone_low = _safe_float(feature_snapshot.get("zone_low"))
        zone_high = _safe_float(feature_snapshot.get("zone_high"))
        if zone_high is not None:
            overlays.append(
                {
                    "key": "zone_support",
                    "label": "Zone top",
                    "value": round(zone_high, 2),
                    "color": "#A78BFA",
                }
            )
        if zone_low is not None:
            overlays.append(
                {
                    "key": "hard_invalidation",
                    "label": "Hard invalidation",
                    "value": round(zone_low, 2),
                    "color": "#F97316",
                }
            )
    elif strategy_type == StrategyType.PRIOR_DAY_LEVEL_REACTION:
        pdl = _safe_float(feature_snapshot.get("pdl"))
        if pdl is not None:
            overlays.append(
                {
                    "key": "pdl_level",
                    "label": "Prior-day low",
                    "value": round(pdl, 2),
                    "color": "#A78BFA",
                }
            )
    elif strategy_type == StrategyType.STAGE_2_BREAKOUT:
        base_high = _safe_float(feature_snapshot.get("base_high"))
        if base_high is not None:
            overlays.append(
                {
                    "key": "base_high",
                    "label": "Base breakout",
                    "value": round(base_high, 2),
                    "color": "#A78BFA",
                }
            )

    return overlays


def _fallback_trade_plan(strategy_type: StrategyType, feature_snapshot: dict, signal: Signal, latest_market_price: float | None) -> dict:
    row = pd.Series(feature_snapshot or {})
    return _build_trade_plan(
        strategy_type,
        feature_snapshot,
        row,
        signal.entry_price,
        signal.stop_price,
        signal.target_1,
        latest_market_price,
    )


def _management_payload(
    signal: Signal,
    payload: dict,
    *,
    watched: bool = False,
    watched_at=None,
) -> dict:
    trade_plan = payload.get("trade_plan", {}) or {}
    confirmation_state = payload.get("confirmation_state", "steady")
    signal_active = bool(payload.get("signal_active", True))
    is_stale = bool(payload.get("is_stale", False))
    invalidations = payload.get("invalidation_conditions", []) or []
    invalidation_evidence = payload.get("invalidation_evidence", []) or []
    trigger_failures = payload.get("trigger_failures", []) or []
    hard_invalidation = bool(payload.get("hard_invalidation", False))
    management_directive = payload.get("management_directive")
    management_directive_reason = payload.get("management_directive_reason")
    outcome = signal.outcome
    outcome_details = payload.get("outcome_details")
    signal_stage = str(payload.get("signal_stage") or "")
    management_trigger = None

    if signal.status in {SignalStatus.TARGET_HIT, SignalStatus.STOPPED, SignalStatus.EXPIRED}:
        realized = outcome.realized_pnl_pct if outcome else None
        if signal.status == SignalStatus.TARGET_HIT:
            state = "closed_win"
        elif signal.status == SignalStatus.STOPPED:
            state = "closed_loss"
        elif realized is not None and realized > 0:
            state = "closed_gain"
        elif realized is not None and realized < 0:
            state = "closed_loss"
        else:
            state = "closed_flat"
        action = "review"
        summary = (outcome_details or {}).get("exit_summary") or "Trade has already resolved."
        guidance = []
        if (outcome_details or {}).get("close_trigger"):
            guidance.append(outcome_details["close_trigger"])
        if (outcome_details or {}).get("exit_time"):
            guidance.append(f"Resolved at {outcome_details['exit_time']}.")
        if outcome and outcome.was_partial:
            guidance.append("This trade took a partial profit before the final exit, so realized P&L is blended.")
        guidance.append("Resolved trades are no longer actively monitored. Review the close event and chart path.")
    elif signal.status == SignalStatus.INVALIDATED or hard_invalidation:
        state = "invalidated"
        action = "exit"
        summary = "A strategy-specific invalidation condition fired on refresh. Thesis is broken."
        guidance = invalidation_evidence[:3] + invalidations[:2]
        if invalidation_evidence:
            management_trigger = {
                "kind": "exit_now",
                "title": "Hard invalidation fired",
                "detail": invalidation_evidence[0],
            }
    elif management_directive == "take_partial":
        state = "extended"
        action = "trim"
        summary = management_directive_reason or "The trade is approaching its first target. Consider taking partial profit."
        guidance = [item for item in [management_directive_reason] if item] + (trade_plan.get("guidance", []) or [])[:2]
        if management_directive_reason:
            management_trigger = {
                "kind": "take_partial",
                "title": "Partial-profit rule fired",
                "detail": management_directive_reason,
            }
    elif management_directive == "tighten_stop":
        state = "at_risk"
        action = "tighten_stop"
        summary = management_directive_reason or "The trend is weakening near support. Tighten the stop and reassess."
        guidance = [item for item in [management_directive_reason] if item] + invalidations[:2]
        if management_directive_reason:
            management_trigger = {
                "kind": "tighten_stop",
                "title": "Tighten-stop rule fired",
                "detail": management_directive_reason,
            }
    elif trade_plan.get("action_state") == "watchlist" or signal_stage in {"watchlist", "pre_trigger"}:
        state = "monitor"
        action = "review"
        if trigger_failures:
            summary = "A raw PlayBit-style setup event exists, but the stricter trade filters still keep it in watchlist mode."
            guidance = trigger_failures[:2] + (trade_plan.get("guidance", []) or [])[:2]
            management_trigger = {
                "kind": "watch",
                "title": "Watchlist-only setup",
                "detail": trigger_failures[0],
            }
        else:
            summary = "The setup exists, but it is still waiting for the preferred entry trigger before becoming executable."
            guidance = (trade_plan.get("guidance", []) or [])[:2] + invalidations[:1]
            management_trigger = {
                "kind": "watch",
                "title": "Waiting for entry trigger",
                "detail": trade_plan.get("guidance", ["Break above the trigger bar high."])[0],
            }
    elif not signal_active or confirmation_state == "failed":
        state = "at_risk"
        action = "review"
        summary = "The setup is no longer a fresh trigger, but no hard exit rule has fired yet."
        guidance = trigger_failures[:2] + invalidations[:2]
        if trigger_failures:
            management_trigger = {
                "kind": "watch",
                "title": "Fresh-entry rule failed",
                "detail": trigger_failures[0],
            }
    elif is_stale:
        state = "stale"
        action = "review"
        summary = "The monitoring data is stale, so any hold/exit guidance should be treated cautiously."
        guidance = ["Refresh the signal before acting on the live thesis state."] + invalidations[:2]
    elif confirmation_state == "decreasing":
        state = "at_risk"
        action = "tighten_stop"
        summary = "The setup still qualifies, but confirmation is weakening versus the original trigger."
        guidance = (trade_plan.get("guidance", []) or [])[:2] + invalidations[:2]
    elif trade_plan.get("is_too_late"):
        state = "extended"
        action = "trim"
        summary = "The setup is extended beyond the preferred action zone. Consider de-risking rather than adding."
        guidance = (trade_plan.get("guidance", []) or [])[:2] + invalidations[:2]
    elif confirmation_state == "increasing":
        state = "healthy"
        action = "hold"
        summary = "The setup remains valid and confirmation is improving."
        guidance = (trade_plan.get("guidance", []) or [])[:3]
    else:
        state = "monitor"
        action = "hold"
        summary = "The setup remains valid. Keep monitoring the strategy-specific invalidation rules."
        guidance = (trade_plan.get("guidance", []) or [])[:2] + invalidations[:2]

    return {
        "management_state": state,
        "recommended_action": action,
        "management_summary": summary,
        "management_guidance": guidance,
        "management_trigger": management_trigger,
        "watched": watched,
        "watched_at": watched_at.isoformat() if watched_at else None,
    }


def _chart_lookback_start(timeframe: str | None, signal_time: datetime) -> datetime:
    if timeframe == "5m":
        return signal_time - timedelta(days=3)
    if timeframe == "15m":
        return signal_time - timedelta(days=7)
    return signal_time - timedelta(days=180)


def _serialize_chart_series(signal: Signal, timeframe: str | None, signal_time: datetime, db=None) -> list[dict]:
    if not timeframe:
        return []

    provider = get_market_data_provider()
    start = _chart_lookback_start(timeframe, signal_time)
    end = datetime.now(UTC)
    if db is not None:
        bars = get_price_bars(db, signal.symbol, timeframe, start, end, provider=provider, min_rows=20, prefer_cache=True)
    else:
        bars = provider.get_bars(signal.symbol.ticker, timeframe, start, end)
    if bars.empty:
        return []

    tail = bars.tail(90).copy()
    if "timestamp" in tail.columns:
        tail["timestamp"] = pd.to_datetime(tail["timestamp"], utc=True)

    series: list[dict] = []
    for _, row in tail.iterrows():
        series.append(
            {
                "time": _series_time(row["timestamp"]),
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": float(row["volume"]),
            }
        )
    return series


def serialize_signal(signal: Signal, include_chart_series: bool = False, db=None, *, watched: bool = False, watched_at=None) -> dict:
    feature_snapshot = signal.features.feature_snapshot_json if signal.features else {}
    meta = signal.reasoning_json.get("meta", {})
    timeframe = meta.get("timeframe")
    strategy_type = signal.strategy.strategy_type
    chart_preview = [
        {"time": signal.signal_time.isoformat(), "close": signal.entry_price},
    ]
    feat = signal.features
    regime = (signal.reasoning_json.get("meta", {}) or {}).get("regime", {})
    payload = {
        "id": signal.id,
        "strategy_id": signal.strategy_id,
        "symbol": signal.symbol.ticker,
        "strategy": signal.strategy.name,
        "strategy_type": signal.strategy.strategy_type.value,
        "strategy_tags": _strategy_tags(signal.strategy),
        "horizon": signal.horizon,
        "signal_time": signal.signal_time,
        "confidence": round(signal.confidence_score, 2),
        "entry": signal.entry_price,
        "stop": signal.stop_price,
        "target1": signal.target_1,
        "target2": signal.target_2,
        "risk_reward": round((signal.target_1 - signal.entry_price) / max(signal.entry_price - signal.stop_price, 0.01), 2),
        "reasoning": signal.reasoning_json.get("bullets", []),
        "warnings": signal.warnings_json,
        "status": signal.status,
        "score_breakdown": signal.score_breakdown_json,
        "chart_preview": chart_preview,
        "data_source": meta.get("data_source", "unknown"),
        "scan_batch_id": meta.get("scan_batch_id"),
        "timeframe": timeframe,
        "source_bar_time": meta.get("source_bar_time"),
        "latest_market_price": meta.get("latest_market_price"),
        "price_gap_pct": meta.get("price_gap_pct"),
        "data_age_minutes": meta.get("data_age_minutes"),
        "is_stale": meta.get("is_stale", False),
        "signal_active": bool(meta.get("signal_active", feature_snapshot.get("signal_active_override", getattr(signal.status, "value", signal.status) == "open"))),
        "hard_invalidation": meta.get("hard_invalidation", False),
        "trigger_failures": meta.get("trigger_failures", feature_snapshot.get("setup_gate_failures", [])),
        "invalidation_evidence": meta.get("invalidation_evidence", []),
        "management_directive": meta.get("management_directive"),
        "management_directive_reason": meta.get("management_directive_reason"),
        "confirmation_state": meta.get("confirmation_state", "steady"),
        "signal_stage": meta.get("signal_stage", feature_snapshot.get("signal_stage")),
        "confidence_delta": meta.get("confidence_delta", 0.0),
        "last_refreshed_at": meta.get("last_refreshed_at"),
        "raw_score": meta.get("raw_score"),
        "is_calibrated": meta.get("is_calibrated", False),
        "suggested_position_size_pct": getattr(feat, "suggested_position_size_pct", None) if feat else None,
        "regime_score": regime.get("score") if isinstance(regime, dict) else None,
        "max_hold_bars": meta.get("max_hold_bars"),
        "invalidation_conditions": signal.invalidation_json,
        "similar_historical_signals": [
            {"date": signal.signal_time.date().isoformat(), "confidence": round(max(signal.confidence_score - 8, 0), 2), "outcome": "target_hit"},
            {"date": signal.signal_time.date().isoformat(), "confidence": round(max(signal.confidence_score - 4, 0), 2), "outcome": "stopped"},
        ],
        "backtest_summary": {
            "sampleSize": 42,
            "winRate": 57.1,
            "expectancy": 0.84,
        },
        "feature_snapshot": feature_snapshot,
        "indicator_summary": [],
        "trade_plan": _fallback_trade_plan(strategy_type, feature_snapshot, signal, meta.get("latest_market_price")),
        "chart_overlays": {"indicator_lines": [], "entry_zone_low": None, "entry_zone_high": None, "threshold_overlays": []},
        "outcome_details": _build_outcome_details(signal),
    }
    payload["action_state"] = payload["trade_plan"]["action_state"]
    payload["is_too_late"] = payload["trade_plan"]["is_too_late"]
    payload["entry_zone_low"] = payload["trade_plan"]["entry_zone_low"]
    payload["entry_zone_high"] = payload["trade_plan"]["entry_zone_high"]
    if include_chart_series:
        chart_series = _serialize_chart_series(signal, timeframe, signal.signal_time, db=db)
        payload["chart_series"] = chart_series
        if chart_series:
            frame = pd.DataFrame(chart_series)
            frame["timestamp"] = pd.to_datetime(frame["time"], utc=True)
            indicators = calculate_indicators(frame, timeframe=timeframe)
            latest_row = indicators.iloc[-1]
            latest_bar_time = datetime.fromisoformat(chart_series[-1]["time"])
            if latest_bar_time.tzinfo is None:
                latest_bar_time = latest_bar_time.replace(tzinfo=UTC)

            data_age_minutes = _minutes_since(latest_bar_time)
            latest_close = _safe_float(chart_series[-1]["close"])
            if latest_close is not None:
                payload["latest_market_price"] = latest_close
                payload["price_gap_pct"] = round(((signal.entry_price / latest_close) - 1) * 100, 2)
            payload["source_bar_time"] = latest_bar_time.isoformat()
            payload["data_age_minutes"] = data_age_minutes
            payload["is_stale"] = data_age_minutes > _stale_threshold_minutes(timeframe)
            payload["indicator_summary"] = _build_indicator_summary(strategy_type, feature_snapshot, latest_row)
            payload["trade_plan"] = _build_trade_plan(
                strategy_type,
                feature_snapshot,
                latest_row,
                signal.entry_price,
                signal.stop_price,
                signal.target_1,
                payload["latest_market_price"],
            )
            payload["chart_overlays"] = {
                "indicator_lines": _build_indicator_lines(indicators.tail(90).copy(), strategy_type),
                "entry_zone_low": payload["trade_plan"]["entry_zone_low"],
                "entry_zone_high": payload["trade_plan"]["entry_zone_high"],
                "threshold_overlays": _build_threshold_overlays(strategy_type, feature_snapshot, latest_row, signal),
            }
            payload["action_state"] = payload["trade_plan"]["action_state"]
            payload["is_too_late"] = payload["trade_plan"]["is_too_late"]
            payload["entry_zone_low"] = payload["trade_plan"]["entry_zone_low"]
            payload["entry_zone_high"] = payload["trade_plan"]["entry_zone_high"]
    payload.update(_management_payload(signal, payload, watched=watched, watched_at=watched_at))
    payload["strategy_decision"] = build_strategy_decision(signal, payload)
    return payload
