from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.models.enums import Horizon, SignalStatus, StrategyType


@dataclass(frozen=True)
class ConfidenceCapRecord:
    cap: int
    reason: str
    triggered: bool = True


def _safe_float(value: Any) -> float | None:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    return numeric


def _normalize_score(value: float, max_value: float) -> float:
    if max_value <= 0:
        return 0.0
    return round(max(0.0, min((value / max_value) * 100, 100.0)), 2)


def map_trade_state(
    *,
    status: SignalStatus,
    management_state: str,
    action_state: str,
    signal_active: bool,
    is_too_late: bool,
) -> str:
    if status in {SignalStatus.STOPPED, SignalStatus.EXPIRED, SignalStatus.INVALIDATED}:
        return "invalidated"
    if status == SignalStatus.TARGET_HIT:
        return "take_profit_zone"
    if management_state == "invalidated":
        return "invalidated"
    if management_state == "at_risk":
        return "thesis_at_risk"
    if management_state == "extended" or is_too_late:
        return "active_but_not_addable"
    if management_state == "stale":
        return "watchlist"
    if action_state == "watchlist":
        return "watchlist"
    if action_state == "actionable" and signal_active:
        return "fresh_trigger"
    if management_state in {"healthy", "monitor"}:
        return "active_valid"
    return "watchlist"


def map_suggested_action(
    *,
    recommended_action: str,
    trade_state: str,
    action_state: str,
    entry_quality: str | None,
) -> str:
    if trade_state in {"invalidated"}:
        return "exit"
    if entry_quality == "chasing":
        return "avoid"
    if entry_quality == "late" or action_state == "too_late" or trade_state == "active_but_not_addable":
        return "late_do_not_chase"
    if recommended_action == "tighten_stop":
        return "active_tighten_stop"
    if recommended_action == "trim":
        return "take_partial"
    if recommended_action == "exit":
        return "exit"
    if trade_state == "fresh_trigger":
        return "actionable_entry"
    if trade_state == "watchlist":
        return "watch"
    if trade_state == "thesis_at_risk":
        return "watch"
    if not recommended_action or recommended_action == "review":
        return "wait_for_trigger" if trade_state == "watchlist" else "watch"
    return "active_hold"


def infer_entry_quality(
    *,
    entry_price: float,
    latest_market_price: float | None,
    atr: float | None,
) -> str | None:
    if latest_market_price is None or atr is None or atr <= 0 or entry_price <= 0:
        return None
    distance_atr = (latest_market_price - entry_price) / atr
    if distance_atr <= -0.25:
        return "early"
    if distance_atr <= 0.15:
        return "ideal"
    if distance_atr <= 0.5:
        return "acceptable"
    if distance_atr <= 1.0:
        return "late"
    return "chasing"


def evaluate_confidence_caps(
    *,
    horizon: Horizon,
    regime: dict[str, Any],
    risk_reward_to_target1: float | None,
    entry_quality: str | None,
    avg_dollar_volume: float | None,
    is_too_late: bool,
) -> tuple[list[dict[str, Any]], int | None]:
    caps: list[ConfidenceCapRecord] = []

    trend = str(regime.get("trend", "")) if isinstance(regime, dict) else ""
    breadth = _safe_float(regime.get("breadth_pct_above_50sma")) if isinstance(regime, dict) else None

    if horizon in {Horizon.MEDIUM, Horizon.LONG} and trend == "bear":
        caps.append(ConfidenceCapRecord(cap=59, reason="Long-side setup is running in a bearish market regime."))
    elif horizon in {Horizon.MEDIUM, Horizon.LONG} and (trend == "neutral" or (breadth is not None and breadth < 50)):
        caps.append(ConfidenceCapRecord(cap=74, reason="Market alignment is incomplete for a long continuation setup."))

    if risk_reward_to_target1 is not None:
        if risk_reward_to_target1 < 1.2:
            caps.append(ConfidenceCapRecord(cap=59, reason="Risk/reward to the first target is below 1.2R."))
        elif risk_reward_to_target1 < 1.5:
            caps.append(ConfidenceCapRecord(cap=69, reason="Risk/reward to the first target is below 1.5R."))

    if entry_quality == "late":
        caps.append(ConfidenceCapRecord(cap=69, reason="Entry is extended beyond the preferred trigger zone."))
    elif entry_quality == "chasing":
        caps.append(ConfidenceCapRecord(cap=59, reason="Current price is chasing more than 1 ATR above the trigger."))

    if avg_dollar_volume is not None and avg_dollar_volume < 25_000_000:
        caps.append(ConfidenceCapRecord(cap=59, reason="Average dollar volume is below the preferred liquidity floor."))

    if is_too_late:
        caps.append(ConfidenceCapRecord(cap=69, reason="The setup is no longer addable at the current price."))

    effective_cap = min((cap.cap for cap in caps), default=None)
    return ([cap.__dict__ for cap in caps], effective_cap)


def _entry_quality_score(entry_quality: str | None) -> float:
    mapping = {
        "early": 72.0,
        "ideal": 100.0,
        "acceptable": 86.0,
        "late": 58.0,
        "chasing": 34.0,
    }
    return mapping.get(entry_quality, 70.0)


def _target_shape(
    *,
    index: int,
    price: float | None,
    signal: Any,
    feature_snapshot: dict[str, Any],
) -> dict[str, Any] | None:
    if price is None:
        return None

    strategy_type = signal.strategy.strategy_type
    risk = max(signal.entry_price - signal.stop_price, 0.01)
    r_multiple = round((price - signal.entry_price) / risk, 2)

    target_type = str(feature_snapshot.get(f"target{index}_type") or "r_multiple")
    reason = str(feature_snapshot.get(f"target{index}_reason") or f"Target {index} is set from the current trade plan.")

    if strategy_type in {StrategyType.VWAP_RECLAIM, StrategyType.PRIOR_DAY_LEVEL_REACTION}:
        target_type = "mean_reversion" if index == 1 else "liquidity_level"
        reason = "Target follows the expected mean-reversion path after the reclaim."
    elif strategy_type in {
        StrategyType.OPENING_RANGE_BREAKOUT,
        StrategyType.BULL_FLAG_5M,
        StrategyType.DAILY_BULL_FLAG,
        StrategyType.STAGE_2_BREAKOUT,
    }:
        target_type = "measured_move" if index == 2 else "r_multiple"
        reason = "Target follows the expansion profile of the breakout pattern."
    elif strategy_type in {
        StrategyType.EMA_TREND_CONTINUATION,
        StrategyType.RSI_RESET,
        StrategyType.RELATIVE_STRENGTH_PULLBACK,
        StrategyType.RELATIVE_STRENGTH_TREND_PULLBACK,
        StrategyType.MAJOR_SUPPORT_RETEST,
        StrategyType.LONG_TERM_TREND_ALIGNMENT,
        StrategyType.DAILY_DEMAND_ZONE,
        StrategyType.WEEKLY_DEMAND_ZONE,
        StrategyType.DEMAND_ZONE_5M,
        StrategyType.PLAYBIT_EMA_LONG_SWING,
    }:
        target_type = "structure_based" if index == 1 else "trailing_exit"
        reason = "Target is tied to expected trend continuation or resistance structure."

    explicit_type = feature_snapshot.get(f"target{index}_type")
    explicit_reason = feature_snapshot.get(f"target{index}_reason")
    if explicit_type:
        target_type = str(explicit_type)
    if explicit_reason:
        reason = str(explicit_reason)

    return {
        "price": round(price, 2),
        "type": target_type,
        "r_multiple": r_multiple,
        "reason": reason,
        "confidence": 0.75 if index == 1 else 0.62,
    }


def build_strategy_decision(signal: Any, payload: dict[str, Any]) -> dict[str, Any]:
    feature_snapshot = payload.get("feature_snapshot", {}) or {}
    score_breakdown = payload.get("score_breakdown", {}) or {}
    trade_plan = payload.get("trade_plan", {}) or {}
    meta = (signal.reasoning_json or {}).get("meta", {}) or {}
    regime = meta.get("regime", {}) if isinstance(meta.get("regime", {}), dict) else {}

    atr = _safe_float(feature_snapshot.get("atr"))
    latest_market_price = _safe_float(payload.get("latest_market_price"))
    entry_quality = infer_entry_quality(
        entry_price=signal.entry_price,
        latest_market_price=latest_market_price,
        atr=atr,
    )

    trade_state = map_trade_state(
        status=signal.status,
        management_state=payload.get("management_state", "monitor"),
        action_state=payload.get("action_state", "actionable"),
        signal_active=bool(payload.get("signal_active", False)),
        is_too_late=bool(payload.get("is_too_late", False)),
    )
    suggested_action = map_suggested_action(
        recommended_action=payload.get("recommended_action", "hold"),
        trade_state=trade_state,
        action_state=payload.get("action_state", "actionable"),
        entry_quality=entry_quality,
    )
    trigger_status = str(feature_snapshot.get("trigger_status") or "")
    setup_gate_failures = feature_snapshot.get("setup_gate_failures") or []
    if trigger_status == "waiting" and suggested_action in {"watch", "actionable_entry"}:
        suggested_action = "watch" if setup_gate_failures else "wait_for_trigger"
    elif trigger_status == "waiting":
        suggested_action = "wait_for_trigger"
    elif trigger_status == "failed":
        suggested_action = "avoid"

    setup_component_total = sum(
        float(score_breakdown.get(key, 0.0))
        for key in (
            "trend_alignment",
            "volume_confirmation",
            "setup_quality",
            "recent_bias",
            "market_context",
            "historical_strategy_performance",
        )
    )
    setup_quality_score = _normalize_score(setup_component_total, 90.0)

    rr_component = _normalize_score(float(score_breakdown.get("risk_reward", 0.0)), 15.0)
    trade_quality_score = round((rr_component * 0.65) + (_entry_quality_score(entry_quality) * 0.35), 2)

    avg_dollar_volume = _safe_float(feature_snapshot.get("avg_dollar_volume"))
    caps, effective_cap = evaluate_confidence_caps(
        horizon=signal.horizon,
        regime=regime,
        risk_reward_to_target1=_safe_float(payload.get("risk_reward")),
        entry_quality=entry_quality,
        avg_dollar_volume=avg_dollar_volume,
        is_too_late=bool(payload.get("is_too_late", False)),
    )

    legacy_confidence = float(payload.get("confidence", signal.confidence_score))
    confidence_score = round(min(legacy_confidence, effective_cap), 2) if effective_cap is not None else round(legacy_confidence, 2)

    if confidence_score >= 90:
        confidence_label = "elite"
    elif confidence_score >= 75:
        confidence_label = "strong"
    elif confidence_score >= 60:
        confidence_label = "acceptable"
    elif confidence_score >= 40:
        confidence_label = "weak"
    else:
        confidence_label = "avoid"

    targets = [
        target
        for target in (
            _target_shape(index=1, price=_safe_float(signal.target_1), signal=signal, feature_snapshot=feature_snapshot),
            _target_shape(index=2, price=_safe_float(signal.target_2), signal=signal, feature_snapshot=feature_snapshot),
        )
        if target is not None
    ]

    risk_per_share = max(signal.entry_price - signal.stop_price, 0.01)
    risk_reward_summary = {
        "risk_per_share": round(risk_per_share, 2),
        "stop_distance_percent": round((risk_per_share / signal.entry_price) * 100, 2) if signal.entry_price > 0 else 0.0,
        "target1_r": round((signal.target_1 - signal.entry_price) / risk_per_share, 2),
        "target2_r": round((signal.target_2 - signal.entry_price) / risk_per_share, 2) if signal.target_2 else None,
        "is_acceptable": (_safe_float(payload.get("risk_reward")) or 0.0) >= 1.5,
    }

    why_actionable = [
        payload.get("management_summary", ""),
        f"Preferred action right now: {suggested_action.replace('_', ' ')}.",
    ]
    if caps:
        why_actionable.append("Confidence is capped by one or more trade-quality constraints.")

    invalidation_explanation = "; ".join((payload.get("invalidation_conditions") or [])[:3]) or "No invalidation rules available."
    explanation = {
        "summary": payload.get("management_summary") or "Normalized decision summary unavailable.",
        "why_setup_exists": list((payload.get("reasoning") or [])[:4]),
        "why_actionable_or_not": [item for item in why_actionable if item],
        "risk_explanation": (
            f"Risk per share is {risk_reward_summary['risk_per_share']:.2f} with "
            f"{risk_reward_summary['target1_r']:.2f}R to the first target."
        ),
        "invalidation_explanation": invalidation_explanation,
        "management_explanation": payload.get("management_summary") or "No management explanation available.",
    }

    return {
        "trade_state": trade_state,
        "suggested_action": suggested_action,
        "entry_quality": entry_quality,
        "setup_quality_score": setup_quality_score,
        "trade_quality_score": trade_quality_score,
        "confidence_score": confidence_score,
        "confidence_label": confidence_label,
        "legacy_confidence_score": round(legacy_confidence, 2),
        "confidence_caps": caps,
        "targets": targets,
        "risk_reward_summary": risk_reward_summary,
        "explanation": explanation,
    }
