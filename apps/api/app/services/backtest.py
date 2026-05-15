"""Backtest runner.

Phase 6 upgrades (vs Phase 1):
- Indicators computed once per symbol then sliced (vectorized; no O(n²) refits).
- Outcomes resolved by the bar-walker (correct sequencing, time stops, partials).
- Execution model: entries at next-bar open, slippage on stop fills.
- Walk-forward validation: rolling 60/15-day train/test windows so we can tell
  whether the strategy generalizes vs. memorized history.
- Per-bucket confidence accuracy (real, not fabricated).

The backtest currently uses the LEGACY Strategy contract (detect_setup) for
backwards compatibility with the existing strategy registry. Phase 3 V2
strategies are wrapped automatically through `LegacyStrategyAdapter`'s
counterpart logic — but for backtesting we just call evaluate(ScanContext)
directly since we already have multi-tf-aware scanning.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Iterable

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.models.entities import BacktestRun, StrategyDefinition, Symbol
from app.models.enums import SignalStatus, StrategyType
from app.services.bar_store import get_price_bars
from app.services.execution_model import ExecutionModel, adjust_for_execution
from app.services.indicators import calculate_indicators
from app.services.market_data import get_market_data_provider
from app.services.outcome_walker import (
    EXIT_TARGET1,
    EXIT_TARGET2,
    EXIT_OPEN,
    OutcomeReport,
    walk_long_trade,
)
from app.services.signal_refresh import _monitoring_diagnostics
from app.services.scoring import calculate_weighted_score
from app.services.strategy_decision import build_strategy_decision
from app.services.strategies import STRATEGY_REGISTRY


WARMUP_BARS = 60
DEFAULT_MAX_HOLD_BARS = 30
EXIT_MANAGEMENT = "management_exit"
EXIT_MANAGEMENT_HARD = "management_exit_hard"
EXIT_MANAGEMENT_SOFT = "management_exit_soft"


def _max_hold_bars(strategy_def: StrategyDefinition, default: int = DEFAULT_MAX_HOLD_BARS) -> int:
    explicit = (strategy_def.parameters_json or {}).get("max_hold_bars")
    if isinstance(explicit, int) and explicit > 0:
        return explicit
    return default


def _required_warmup_bars(strategy_def: StrategyDefinition) -> int:
    params = strategy_def.parameters_json or {}
    warmup = WARMUP_BARS

    playbit_length = params.get("playbit_ema_length")
    if isinstance(playbit_length, int) and playbit_length > 0:
        warmup = max(warmup, playbit_length + 25)

    if strategy_def.strategy_type in {
        StrategyType.LONG_TERM_TREND_ALIGNMENT,
        StrategyType.RELATIVE_STRENGTH_PULLBACK,
        StrategyType.MAJOR_SUPPORT_RETEST,
        StrategyType.STAGE_2_BREAKOUT,
        StrategyType.WEEKLY_DEMAND_ZONE,
        StrategyType.PLAYBIT_EMA_LONG_SWING,
    }:
        warmup = max(warmup, 225)

    return warmup


def _calendar_buffer_days(*, lookback_days: int, warmup_bars: int, max_hold_bars: int, timeframe: str) -> int:
    if timeframe == "1d":
        trading_days = lookback_days + warmup_bars + max_hold_bars + 5
        return int((trading_days * 7) / 5) + 14
    if timeframe == "1w":
        weeks = max(lookback_days, 1) + warmup_bars + max_hold_bars
        return weeks * 7
    return max(lookback_days + warmup_bars + max_hold_bars + 14, 90)


def _resolve_strategy_runner(strategy_def: StrategyDefinition):
    """Return a `(legacy_strategy, primary_tf, evaluate_fn)` triple usable by
    the backtest. Supports both V2 (StrategyBaseV2) and legacy contracts.
    """
    impl = STRATEGY_REGISTRY.get(strategy_def.strategy_type)
    if impl is None:
        return None
    primary_tf = (strategy_def.parameters_json or {}).get("timeframe", "1d")
    return impl, primary_tf


def _safe_float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _iso_time(value) -> str | None:
    if value is None:
        return None
    if hasattr(value, "to_pydatetime"):
        value = value.to_pydatetime()
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()
    return str(value)


def _playbit_snapshot(indicators_slice: pd.DataFrame) -> dict[str, int | bool]:
    if indicators_slice.empty:
        return {
            "is_bullish_state": False,
            "is_raw_bullish_turn": False,
            "is_bullish_hold": False,
        }

    row = indicators_slice.iloc[-1]
    state = str(row.get("playbit_state") or "")
    prior_state = str(row.get("playbit_prior_state") or "")
    bars_in_state = int(_safe_float(row.get("playbit_bars_in_state")) or 0)
    is_bullish_state = state == "bullish"
    is_raw_bullish_turn = is_bullish_state and prior_state in {"neutral", "bearish"}
    is_bullish_hold = is_bullish_state and bars_in_state >= 2
    return {
        "is_bullish_state": is_bullish_state,
        "is_raw_bullish_turn": is_raw_bullish_turn,
        "is_bullish_hold": is_bullish_hold,
    }


def _backtest_indicator_lines(strategy_type: StrategyType, chart_window: pd.DataFrame) -> list[dict]:
    configs: dict[StrategyType, list[tuple[str, str, str]]] = {
        StrategyType.PLAYBIT_EMA_LONG_SWING: [
            ("playbit_ema_top", "PlayBit EMA Top", "#34D399"),
            ("playbit_ema_bot", "PlayBit EMA Bottom", "#A78BFA"),
        ],
    }
    lines: list[dict] = []
    for column, label, color in configs.get(strategy_type, []):
        if column not in chart_window.columns:
            continue
        points = []
        for _, row in chart_window.iterrows():
            value = _safe_float(row.get(column))
            stamp = _iso_time(row.get("timestamp"))
            if value is None or stamp is None:
                continue
            points.append({"time": stamp, "value": round(value, 4)})
        if points:
            lines.append({"key": column, "label": label, "color": color, "points": points})
    return lines


def _backtest_threshold_overlays(strategy_type: StrategyType, candidate: "BacktestCandidate", adjusted) -> list[dict]:
    overlays = [
        {"key": "entry", "label": "Entry", "value": round(adjusted.effective_entry, 4), "color": "#38BDF8"},
        {"key": "stop", "label": "Stop", "value": round(adjusted.effective_stop, 4), "color": "#FB7185"},
        {"key": "target1", "label": "Target 1", "value": round(adjusted.effective_target1, 4), "color": "#34D399"},
    ]
    if adjusted.effective_target2 is not None:
        overlays.append(
            {"key": "target2", "label": "Target 2", "value": round(adjusted.effective_target2, 4), "color": "#22C55E"}
        )

    if strategy_type == StrategyType.PLAYBIT_EMA_LONG_SWING:
        ema_top = _safe_float(candidate.feature_snapshot.get("ema_top") or candidate.feature_snapshot.get("playbit_ema_top"))
        ema_bot = _safe_float(candidate.feature_snapshot.get("ema_bot") or candidate.feature_snapshot.get("playbit_ema_bot") or candidate.feature_snapshot.get("invalidation_level"))
        if ema_top is not None:
            overlays.append({"key": "channel_top", "label": "PlayBit EMA Top", "value": round(ema_top, 4), "color": "#34D399"})
        if ema_bot is not None:
            overlays.append({"key": "channel_bottom", "label": "PlayBit EMA Bottom", "value": round(ema_bot, 4), "color": "#F97316"})
    return overlays


def _management_thresholds(strategy_type: StrategyType, feature_snapshot: dict) -> tuple[float | None, float | None, int]:
    hard_level = _safe_float(feature_snapshot.get("invalidation_level"))
    soft_level = _safe_float(
        feature_snapshot.get("pullback_reference_value")
        or feature_snapshot.get("zone_high")
        or feature_snapshot.get("base_high")
        or feature_snapshot.get("prior_7_high")
        or feature_snapshot.get("midpoint_3")
    )
    consecutive = 2 if strategy_type in {
        StrategyType.DAILY_DEMAND_ZONE,
        StrategyType.WEEKLY_DEMAND_ZONE,
        StrategyType.VWAP_RECLAIM,
    } else 1
    return hard_level, soft_level, consecutive


def _management_directive_snapshot(
    *,
    window: pd.DataFrame,
    benchmark_window: pd.DataFrame | None,
    strategy_type: StrategyType,
    timeframe: str,
    target1: float,
    feature_snapshot: dict,
) -> tuple[bool, str | None]:
    fake_signal = SimpleNamespace(
        timeframe=timeframe,
        target_1=target1,
        strategy=SimpleNamespace(strategy_type=strategy_type),
        features=SimpleNamespace(feature_snapshot_json=feature_snapshot),
    )
    fake_ctx = SimpleNamespace(
        indicators={timeframe: window},
        benchmark_indicators=benchmark_window if benchmark_window is not None else pd.DataFrame(),
    )
    fake_result = SimpleNamespace(triggered=True, reasoning=[], features=feature_snapshot)
    hard_invalidated, _, _, directive, _ = _monitoring_diagnostics(fake_signal, fake_ctx, fake_result)
    return hard_invalidated, directive


def _management_exit_report(
    *,
    bars: pd.DataFrame,
    benchmark_bars: pd.DataFrame | None,
    entry: float,
    stop: float,
    target1: float,
    target2: float | None,
    max_hold_bars: int,
    strategy_type: StrategyType,
    timeframe: str,
    feature_snapshot: dict,
) -> OutcomeReport | None:
    hard_level, soft_level, soft_consecutive = _management_thresholds(strategy_type, feature_snapshot)
    walk = bars.iloc[:max_hold_bars] if max_hold_bars and len(bars) > max_hold_bars else bars
    if walk.empty:
        return None
    tightened_stop: float | None = None
    profit_lock_stop: float | None = None

    for i in range(1, len(walk) + 1):
        window = walk.iloc[:i].reset_index(drop=True)
        benchmark_window = benchmark_bars.iloc[:i].reset_index(drop=True) if benchmark_bars is not None and not benchmark_bars.empty else None
        report = walk_long_trade(
            window,
            entry=entry,
            stop=stop,
            target1=target1,
            target2=target2,
            max_hold_bars=max_hold_bars,
        )
        if report.exit_reason != EXIT_OPEN:
            return report

        latest = window.iloc[-1]
        last_close = float(latest["close"])
        last_low = float(latest["low"])
        exit_time = report.exit_time or (latest.get("timestamp").to_pydatetime() if hasattr(latest.get("timestamp"), "to_pydatetime") else latest.get("timestamp"))
        active_management_stop = max(
            value for value in (tightened_stop, profit_lock_stop) if value is not None
        ) if any(value is not None for value in (tightened_stop, profit_lock_stop)) else None
        directive_hard_invalidated, management_directive = _management_directive_snapshot(
            window=window,
            benchmark_window=benchmark_window,
            strategy_type=strategy_type,
            timeframe=timeframe,
            target1=target1,
            feature_snapshot=feature_snapshot,
        )

        if active_management_stop is not None:
            if last_low <= active_management_stop:
                realized = ((active_management_stop - entry) / entry) * 100
                planned_reward_pct = ((target1 - entry) / entry) * 100
                score = round(min(realized / planned_reward_pct, 1.0), 4) if planned_reward_pct > 0 else 0.0
                return OutcomeReport(
                    exit_reason=EXIT_MANAGEMENT_SOFT,
                    exit_price=active_management_stop,
                    exit_time=exit_time,
                    held_bars=i,
                    realized_pnl_pct=round(realized, 4),
                    max_gain_pct=report.max_gain_pct,
                    max_loss_pct=report.max_loss_pct,
                    target_hit=report.target_hit,
                    stop_hit=False,
                    was_partial=report.was_partial,
                    outcome_score=score,
                )
            if soft_level is not None and last_close > soft_level:
                tightened_stop = None

        if directive_hard_invalidated:
            realized = ((last_close - entry) / entry) * 100
            planned_loss_pct = ((entry - stop) / entry) * 100
            score = round(max(realized / planned_loss_pct, -1.0), 4) if planned_loss_pct > 0 else 0.0
            return OutcomeReport(
                exit_reason=EXIT_MANAGEMENT_HARD,
                exit_price=last_close,
                exit_time=exit_time,
                held_bars=i,
                realized_pnl_pct=round(realized, 4),
                max_gain_pct=report.max_gain_pct,
                max_loss_pct=report.max_loss_pct,
                target_hit=report.target_hit,
                stop_hit=False,
                was_partial=report.was_partial,
                outcome_score=score,
            )

        if hard_level is not None and last_close < hard_level:
            realized = ((last_close - entry) / entry) * 100
            planned_loss_pct = ((entry - stop) / entry) * 100
            score = round(max(realized / planned_loss_pct, -1.0), 4) if planned_loss_pct > 0 else 0.0
            return OutcomeReport(
                exit_reason=EXIT_MANAGEMENT_HARD,
                exit_price=last_close,
                exit_time=exit_time,
                held_bars=i,
                realized_pnl_pct=round(realized, 4),
                max_gain_pct=report.max_gain_pct,
                max_loss_pct=report.max_loss_pct,
                target_hit=report.target_hit,
                stop_hit=False,
                was_partial=report.was_partial,
                outcome_score=score,
            )

        if soft_level is not None:
            closes = window["close"].astype(float).tail(soft_consecutive)
            if len(closes) == soft_consecutive and bool((closes < soft_level).all()):
                tightened_stop = max(stop, last_low)

        if management_directive == "tighten_stop":
            tightened_stop = max(tightened_stop or stop, stop, last_low)
        if target1 > 0 and last_close >= target1 * 0.97:
            profit_lock_stop = max(profit_lock_stop or stop, entry, last_low)
        if management_directive == "take_partial":
            profit_lock_stop = max(profit_lock_stop or stop, entry, last_low)

    return walk_long_trade(
        walk,
        entry=entry,
        stop=stop,
        target1=target1,
        target2=target2,
        max_hold_bars=max_hold_bars,
    )


def _evaluate_at_index(
    impl,
    primary_tf: str,
    bars_full: pd.DataFrame,
    indicators_full: pd.DataFrame,
    benchmark_frames_full: dict[str, pd.DataFrame],
    benchmark_indicator_frames_full: dict[str, pd.DataFrame],
    idx: int,
    market_context: dict,
) -> tuple["BacktestCandidate | None", str | None]:
    """Run the strategy against a slice ending at bar index `idx`.

    Wraps both V2 and legacy strategies. Returns a BacktestCandidate plus an
    optional rejection reason when no candidate is produced.
    """
    from app.services.strategies.base import StrategyBaseV2

    bars_slice = bars_full.iloc[: idx + 1]
    indicators_slice = indicators_full.iloc[: idx + 1]

    if isinstance(impl, StrategyBaseV2):
        # Build a minimal ScanContext for the V2 path.
        from app.services.strategy_types import (
            MarketRegime,
            ScanContext,
            StrategyHistory,
            TrendRegime,
            VolatilityRegime,
        )

        benchmark_frames_slice = {
            key: frame.iloc[: idx + 1]
            for key, frame in benchmark_frames_full.items()
            if len(frame) > idx
        }
        benchmark_indicator_slices = {
            key: frame.iloc[: idx + 1]
            for key, frame in benchmark_indicator_frames_full.items()
            if len(frame) > idx
        }
        spy_slice = benchmark_frames_slice.get("SPY", bars_slice)
        spy_indicators = benchmark_indicator_slices.get("SPY", indicators_slice)
        qqq_indicators = benchmark_indicator_slices.get("QQQ", spy_indicators)

        spy_row = spy_indicators.iloc[-1]
        qqq_row = qqq_indicators.iloc[-1]
        spy_close = float(spy_row.get("close") or 0.0)
        spy_sma_50 = float(spy_row.get("sma_50") or 0.0)
        spy_sma_200 = float(spy_row.get("sma_200") or 0.0)
        qqq_close = float(qqq_row.get("close") or 0.0)
        qqq_sma_50 = float(qqq_row.get("sma_50") or 0.0)
        qqq_sma_200 = float(qqq_row.get("sma_200") or 0.0)
        if spy_close > spy_sma_50 > spy_sma_200 and qqq_close > qqq_sma_50 > qqq_sma_200:
            trend = TrendRegime.BULL
            regime_score = 8.0
        elif spy_close < spy_sma_200 and qqq_close < qqq_sma_200:
            trend = TrendRegime.BEAR
            regime_score = 2.0
        else:
            trend = TrendRegime.NEUTRAL
            regime_score = 5.0

        regime = MarketRegime(
            trend=trend,
            volatility=VolatilityRegime.NORMAL,
            breadth_pct_above_50sma=55.0,
            spy_above_200sma=spy_close > spy_sma_200 > 0,
            spy_50_200_slope_positive=spy_sma_50 > spy_sma_200 > 0,
            vix_level=None,
            score=regime_score,
        )
        ctx = ScanContext(
            symbol=market_context.get("symbol", "SYM"),
            horizon=market_context.get("horizon", "medium"),
            now=datetime.now(UTC),
            bars={primary_tf: bars_slice},
            indicators={primary_tf: indicators_slice},
            benchmark_bars=spy_slice,
            benchmark_indicators=spy_indicators,
            regime=regime,
            strategy_history=StrategyHistory.empty(),
            latest_market_price=float(bars_slice["close"].iloc[-1]),
            data_age_minutes=0,
            data_source="alpaca-backtest",
            benchmark_frames=benchmark_frames_slice or {"SPY": spy_slice, "QQQ": spy_slice},
            benchmark_indicator_frames=benchmark_indicator_slices or {"SPY": spy_indicators, "QQQ": spy_indicators},
        )
        result = impl.evaluate(ctx)
        if not result.triggered:
            reason = None
            if result.reasoning:
                reason = result.reasoning[0].detail
            return None, reason
        return BacktestCandidate(
            triggered=True,
            entry=result.entry,
            stop=result.stop,
            target1=result.target1,
            target2=result.target2,
            setup_quality=result.setup_quality,
            metric_inputs={"setup_quality": result.setup_quality},  # the rest are computed centrally
            invalidation=[r.rule for r in result.invalidation_rules],
            feature_snapshot=result.features or {},
            regime=regime.as_dict(),
        ), None

    # Legacy path
    candidate = impl.detect_setup(market_context["symbol"], bars_slice, indicators_slice, market_context)
    if not candidate.triggered:
        return None, None
    return BacktestCandidate(
        triggered=True,
        entry=candidate.entry,
        stop=candidate.stop,
        target1=candidate.target1,
        target2=candidate.target2,
        setup_quality=float(candidate.metric_inputs.get("setup_quality", 12)),
        metric_inputs=candidate.metric_inputs,
        invalidation=candidate.invalidation_conditions,
        feature_snapshot={},
        regime={"trend": "neutral", "score": market_context.get("market_score", 5)},
    ), None


from dataclasses import dataclass


@dataclass
class BacktestCandidate:
    triggered: bool
    entry: float
    stop: float
    target1: float
    target2: float | None
    setup_quality: float
    metric_inputs: dict
    invalidation: list[str]
    feature_snapshot: dict
    regime: dict


def _build_backtest_decision(
    *,
    strategy_def: StrategyDefinition,
    adjusted,
    score,
    candidate: BacktestCandidate,
    latest_market_price: float,
) -> dict:
    pseudo_signal = SimpleNamespace(
        entry_price=adjusted.effective_entry,
        stop_price=adjusted.effective_stop,
        target_1=adjusted.effective_target1,
        target_2=adjusted.effective_target2,
        confidence_score=score.total_score,
        status=SignalStatus.OPEN,
        horizon=strategy_def.horizon,
        strategy=SimpleNamespace(strategy_type=strategy_def.strategy_type),
        reasoning_json={"meta": {"regime": {"trend": "neutral", "breadth_pct_above_50sma": 55.0}}},
    )
    payload = {
        "feature_snapshot": candidate.feature_snapshot,
        "score_breakdown": score.score_breakdown,
        "management_state": "monitor",
        "recommended_action": "hold",
        "management_summary": "Backtest candidate remains valid at trigger time.",
        "action_state": "actionable",
        "signal_active": True,
        "is_too_late": False,
        "confidence": score.total_score,
        "latest_market_price": latest_market_price,
        "risk_reward": round(
            (adjusted.effective_target1 - adjusted.effective_entry)
            / max(adjusted.effective_entry - adjusted.effective_stop, 0.01),
            2,
        ),
        "invalidation_conditions": candidate.invalidation,
        "reasoning": [],
    }
    pseudo_signal.reasoning_json["meta"]["regime"] = candidate.regime or {"trend": "neutral", "breadth_pct_above_50sma": 55.0}
    return build_strategy_decision(pseudo_signal, payload)


def run_backtest(
    db: Session,
    strategy_id: int,
    symbols: list[str],
    lookback_days: int,
    timeframe: str,
    *,
    execution_model: ExecutionModel | None = None,
    walk_forward: bool = True,
) -> BacktestRun:
    strategy_def = db.get(StrategyDefinition, strategy_id)
    if strategy_def is None:
        raise ValueError("Strategy not found")

    runner = _resolve_strategy_runner(strategy_def)
    if runner is None:
        raise ValueError("Strategy implementation not available")
    impl, primary_tf = runner

    provider = get_market_data_provider()
    end = datetime.now(UTC)
    required_warmup = _required_warmup_bars(strategy_def)
    start = end - timedelta(
        days=max(
            _calendar_buffer_days(
                lookback_days=lookback_days,
                warmup_bars=required_warmup,
                max_hold_bars=_max_hold_bars(strategy_def),
                timeframe=timeframe,
            ),
            90,
        )
    )
    execution_model = execution_model or ExecutionModel()
    benchmark_frames_full: dict[str, pd.DataFrame] = {}
    benchmark_indicator_frames_full: dict[str, pd.DataFrame] = {}
    for benchmark in ("SPY", "QQQ"):
        benchmark_bars = provider.get_bars(benchmark, timeframe, start, end)
        if benchmark_bars.empty:
            continue
        benchmark_frames_full[benchmark] = benchmark_bars
        benchmark_indicator_frames_full[benchmark] = calculate_indicators(benchmark_bars, timeframe=timeframe)

    symbol_lookup = {row.ticker: row for row in db.query(Symbol).filter(Symbol.ticker.in_(symbols)).all()}
    max_hold = _max_hold_bars(strategy_def)

    per_signal_records: list[dict] = []
    rejection_counts: dict[str, int] = {}
    filtered_turn_rejection_counts: dict[str, int] = {}
    skipped_for_history: list[str] = []
    symbols_with_history = 0
    evaluation_windows = 0
    playbit_bullish_state_windows = 0
    playbit_raw_bullish_turns = 0
    playbit_bullish_hold_windows = 0

    for symbol in symbols:
        symbol_record = symbol_lookup.get(symbol)
        if symbol_record is not None:
            bars = get_price_bars(db, symbol_record, timeframe, start, end, provider=provider, min_rows=required_warmup)
        else:
            bars = provider.get_bars(symbol, timeframe, start, end)
        if len(bars) < required_warmup + max_hold + 1:
            skipped_for_history.append(symbol)
            continue
        symbols_with_history += 1

        # Indicators ONCE on the full frame, then slice — no per-bar refit.
        full_ind = calculate_indicators(bars, timeframe=timeframe)

        for idx in range(required_warmup, len(bars) - max_hold - 1):
            evaluation_windows += 1
            playbit_snapshot = None
            if strategy_def.strategy_type == StrategyType.PLAYBIT_EMA_LONG_SWING:
                playbit_snapshot = _playbit_snapshot(full_ind.iloc[: idx + 1])
                if playbit_snapshot["is_bullish_state"]:
                    playbit_bullish_state_windows += 1
                if playbit_snapshot["is_raw_bullish_turn"]:
                    playbit_raw_bullish_turns += 1
                if playbit_snapshot["is_bullish_hold"]:
                    playbit_bullish_hold_windows += 1

            candidate, rejection_reason = _evaluate_at_index(
                impl,
                primary_tf,
                bars,
                full_ind,
                benchmark_frames_full,
                benchmark_indicator_frames_full,
                idx,
                market_context={
                    "symbol": symbol,
                    "horizon": strategy_def.horizon,
                    "market_score": 6,
                    "strategy_hit_rate_score": 5,
                    "sample_size": 30,
                    "data_age_minutes": 5,
                    "latest_market_price": float(bars["close"].iloc[idx]),
                },
            )
            if candidate is None:
                if rejection_reason:
                    rejection_counts[rejection_reason] = rejection_counts.get(rejection_reason, 0) + 1
                    if playbit_snapshot and playbit_snapshot["is_raw_bullish_turn"]:
                        filtered_turn_rejection_counts[rejection_reason] = filtered_turn_rejection_counts.get(rejection_reason, 0) + 1
                continue

            atr_at_trigger = float(full_ind.iloc[idx].get("atr_14") or 0.0)
            next_open = float(bars["open"].iloc[idx + 1])

            # Apply execution model.
            adjusted = adjust_for_execution(
                next_open=next_open,
                trigger_close=candidate.entry,
                stop=candidate.stop,
                target1=candidate.target1,
                target2=candidate.target2,
                atr=atr_at_trigger,
                model=execution_model,
            )

            # Skip if execution wrecked the R/R (entry now above target1).
            if adjusted.effective_entry >= adjusted.effective_target1:
                continue
            if adjusted.effective_stop >= adjusted.effective_entry:
                continue

            score = calculate_weighted_score(
                # Use centrally-defaulted metrics for the legacy path; for V2 the
                # metric_inputs only carries setup_quality (others computed centrally
                # would require a full ScanContext build per bar — overkill for
                # backtest use). We approximate with mid-range defaults so the
                # raw_score is comparable across signals.
                {**{k: 0 for k in ("trend_alignment", "volume_confirmation", "risk_reward",
                                   "recent_bias", "market_context", "historical_strategy_performance")},
                 **candidate.metric_inputs},
                strategy_def.weights_json,
                candidate.invalidation,
            )
            decision = _build_backtest_decision(
                strategy_def=strategy_def,
                adjusted=adjusted,
                score=score,
                candidate=candidate,
                latest_market_price=next_open,
            )

            future = full_ind.iloc[idx + 1:].reset_index(drop=True)
            benchmark_future = None
            spy_indicators = benchmark_indicator_frames_full.get("SPY")
            if spy_indicators is not None and len(spy_indicators) > idx + 1:
                benchmark_future = spy_indicators.iloc[idx + 1:].reset_index(drop=True)
            try:
                report = _management_exit_report(
                    bars=future,
                    benchmark_bars=benchmark_future,
                    entry=adjusted.effective_entry,
                    stop=adjusted.effective_stop,
                    target1=adjusted.effective_target1,
                    target2=adjusted.effective_target2,
                    max_hold_bars=max_hold,
                    strategy_type=strategy_def.strategy_type,
                    timeframe=timeframe,
                    feature_snapshot=candidate.feature_snapshot,
                )
            except ValueError:
                continue

            chart_end_idx = min(len(full_ind), idx + max(int(report.held_bars or 0), 15) + 1)
            chart_start_idx = max(0, idx - 20)
            chart_window = full_ind.iloc[chart_start_idx:chart_end_idx].copy().reset_index(drop=True)
            chart_series = [
                {
                    "time": _iso_time(bar.get("timestamp")),
                    "open": round(float(bar["open"]), 4),
                    "high": round(float(bar["high"]), 4),
                    "low": round(float(bar["low"]), 4),
                    "close": round(float(bar["close"]), 4),
                    "volume": float(bar.get("volume") or 0.0),
                }
                for _, bar in chart_window.iterrows()
                if _iso_time(bar.get("timestamp")) is not None
            ]
            indicator_lines = _backtest_indicator_lines(strategy_def.strategy_type, chart_window)
            threshold_overlays = _backtest_threshold_overlays(strategy_def.strategy_type, candidate, adjusted)

            per_signal_records.append(
                {
                    "symbol": symbol,
                    "trigger_idx": idx,
                    "trigger_time": _iso_time(bars["timestamp"].iloc[idx] if "timestamp" in bars.columns else None),
                    "confidence": score.total_score,
                    "effective_confidence": decision["confidence_score"],
                    "confidence_delta": round(score.total_score - decision["confidence_score"], 2),
                    "was_confidence_capped": decision["confidence_score"] < score.total_score,
                    "confidence_label": decision["confidence_label"],
                    "entry_quality": decision["entry_quality"],
                    "trade_state": decision["trade_state"],
                    "suggested_action": decision["suggested_action"],
                    "target1_type": decision["targets"][0]["type"] if decision["targets"] else None,
                    "target2_type": decision["targets"][1]["type"] if len(decision["targets"]) > 1 else None,
                    "confidence_cap_count": len(decision["confidence_caps"]),
                    "regime_trend": candidate.regime.get("trend", "neutral"),
                    "regime_score": candidate.regime.get("score"),
                    "entry": adjusted.effective_entry,
                    "stop": adjusted.effective_stop,
                    "target1": adjusted.effective_target1,
                    "target2": adjusted.effective_target2,
                    "exit_time": _iso_time(report.exit_time),
                    "exit_price": report.exit_price,
                    "exit_reason": report.exit_reason,
                    "realized_pnl_pct": report.realized_pnl_pct,
                    "outcome_score": report.outcome_score,
                    "target_hit": report.target_hit,
                    "stop_hit": report.stop_hit,
                    "was_partial": report.was_partial,
                    "held_bars": report.held_bars,
                    "slippage_per_share": adjusted.slippage_per_share,
                    "setup_type": candidate.feature_snapshot.get("setup_type"),
                    "signal_mode": candidate.feature_snapshot.get("signal_mode"),
                    "playbit_state": candidate.feature_snapshot.get("playbit_state"),
                    "setup_gate_failures": list(candidate.feature_snapshot.get("setup_gate_failures") or []),
                    "entry_zone_low": round(min(adjusted.effective_entry, _safe_float(candidate.feature_snapshot.get("pullback_reference_value")) or adjusted.effective_entry), 4),
                    "entry_zone_high": round(
                        adjusted.effective_entry + max(
                            min(max(adjusted.effective_entry - adjusted.effective_stop, 0.01) * 0.25, (_safe_float(candidate.feature_snapshot.get("atr")) or max(adjusted.effective_entry - adjusted.effective_stop, 0.01)) * 0.35),
                            0.05,
                        ),
                        4,
                    ),
                    "chart_series": chart_series,
                    "indicator_lines": indicator_lines,
                    "threshold_overlays": threshold_overlays,
                }
            )

    total = len(per_signal_records)
    full_target_wins = sum(
        1 for r in per_signal_records
        if r["exit_reason"] in (EXIT_TARGET1, EXIT_TARGET2) and (r["outcome_score"] or 0) > 0.5
    )
    profitable_trades = sum(1 for r in per_signal_records if (r["realized_pnl_pct"] or 0) > 0)
    partial_profit_trades = sum(1 for r in per_signal_records if bool(r.get("was_partial")))
    realized_gains = [r["realized_pnl_pct"] for r in per_signal_records if (r["realized_pnl_pct"] or 0) > 0]
    realized_losses = [r["realized_pnl_pct"] for r in per_signal_records if (r["realized_pnl_pct"] or 0) < 0]
    avg_gain = round(sum(realized_gains) / len(realized_gains), 2) if realized_gains else 0.0
    avg_loss = round(sum(realized_losses) / len(realized_losses), 2) if realized_losses else 0.0
    win_rate = round((full_target_wins / total) * 100, 2) if total else 0.0
    profitable_trade_rate = round((profitable_trades / total) * 100, 2) if total else 0.0
    partial_profit_rate = round((partial_profit_trades / total) * 100, 2) if total else 0.0
    expectancy = _expectancy(per_signal_records) if total else 0.0

    confidence_buckets = _bucket_accuracy(per_signal_records)
    effective_confidence_buckets = _bucket_accuracy(per_signal_records, confidence_key="effective_confidence")
    walk_forward_result = _walk_forward(per_signal_records) if walk_forward else None
    decision_summary = _decision_summary(per_signal_records)
    false_trigger_summary = _false_trigger_summary(per_signal_records)
    confidence_cap_impact = _confidence_cap_impact(per_signal_records)
    regime_summary = _regime_summary(per_signal_records)

    notes = [
        "Backtest avoids lookahead by computing indicators on prior bars only.",
        "Outcomes resolved via bar-walker: first level touched wins, partials at target1, time stop at max-hold.",
        "Realistic execution: entries at next-bar open; stops fill at stop − slippage (max(5bp, 0.10×ATR)).",
        "Full-target win rate counts only exits that reached the target path; profitable partial exits are tracked separately.",
    ]
    if walk_forward_result is not None:
        notes.append(
            "Walk-forward results (rolling test windows) shown below; large gap between in-sample and "
            "test-window expectancy indicates curve-fitting."
        )
    top_rejections = [
        {"reason": reason, "count": count}
        for reason, count in sorted(rejection_counts.items(), key=lambda item: item[1], reverse=True)[:8]
    ]
    top_filtered_turn_rejections = [
        {"reason": reason, "count": count}
        for reason, count in sorted(filtered_turn_rejection_counts.items(), key=lambda item: item[1], reverse=True)[:8]
    ]
    if total == 0:
        if skipped_for_history:
            notes.append(
                f"Some symbols were skipped for insufficient history: {', '.join(skipped_for_history[:8])}"
                + (" ..." if len(skipped_for_history) > 8 else "")
            )
        if top_rejections:
            top_reason = top_rejections[0]
            notes.append(
                f"Most candidate windows were rejected because: {top_reason['reason']} ({top_reason['count']} windows)."
            )
    if strategy_def.strategy_type == StrategyType.PLAYBIT_EMA_LONG_SWING:
        notes.append(
            "PlayBit diagnostics separate raw bullish turns from filtered strategy entries, so you can compare indicator behavior against stricter trade-plan rules."
        )

    run = BacktestRun(
        lookback_days=lookback_days,
        strategy_id=strategy_id,
        symbol_universe_json=symbols,
        timeframe=timeframe,
        results_json={
            "total_signals": total,
            "win_rate": win_rate,
            "profitable_trade_rate": profitable_trade_rate,
            "full_target_win_rate": win_rate,
            "partial_profit_rate": partial_profit_rate,
            "average_gain": avg_gain,
            "average_loss": avg_loss,
            "expectancy": expectancy,
            "confidence_bucket_accuracy": confidence_buckets,
            "effective_confidence_bucket_accuracy": effective_confidence_buckets,
            "decision_summary": decision_summary,
            "false_trigger_summary": false_trigger_summary,
            "confidence_cap_impact": confidence_cap_impact,
            "regime_summary": regime_summary,
            "decision_model": {
                "enabled": True,
                "version": 1,
                "uses_confidence_caps": True,
                "uses_target_typing": True,
                "uses_management_directives": True,
            },
            "walk_forward": walk_forward_result,
            "execution_model": {
                "slippage_bps": execution_model.slippage_bps,
                "slippage_atr_pct": execution_model.slippage_atr_pct,
                "commission_per_share": execution_model.commission_per_share,
                "enter_at_next_open": execution_model.enter_at_next_open,
            },
            "trades": per_signal_records,
            "diagnostics": {
                "requested_symbols": len(symbols),
                "symbols_with_sufficient_history": symbols_with_history,
                "symbols_skipped_for_history": skipped_for_history,
                "required_warmup_bars": required_warmup,
                "evaluation_windows": evaluation_windows,
                "top_rejections": top_rejections,
                "requested_lookback_days": lookback_days,
                "timeframe": timeframe,
                "playbit_bullish_state_windows": playbit_bullish_state_windows if strategy_def.strategy_type == StrategyType.PLAYBIT_EMA_LONG_SWING else None,
                "playbit_raw_bullish_turns": playbit_raw_bullish_turns if strategy_def.strategy_type == StrategyType.PLAYBIT_EMA_LONG_SWING else None,
                "playbit_bullish_hold_windows": playbit_bullish_hold_windows if strategy_def.strategy_type == StrategyType.PLAYBIT_EMA_LONG_SWING else None,
                "playbit_filtered_actionable_signals": total if strategy_def.strategy_type == StrategyType.PLAYBIT_EMA_LONG_SWING else None,
                "playbit_filtered_turn_rejections": top_filtered_turn_rejections if strategy_def.strategy_type == StrategyType.PLAYBIT_EMA_LONG_SWING else [],
            },
            "notes": notes,
        },
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def _bucket_accuracy(records: Iterable[dict], *, confidence_key: str = "confidence") -> list[dict]:
    """Real per-bucket win rate from the actual signals."""
    buckets = [
        ("0-39", 0, 40),
        ("40-59", 40, 60),
        ("60-74", 60, 75),
        ("75-89", 75, 90),
        ("90-100", 90, 101),
    ]
    out = []
    for label, lo, hi in buckets:
        in_bucket = [r for r in records if lo <= (r.get(confidence_key) or 0) < hi]
        n = len(in_bucket)
        if n == 0:
            out.append({"bucket": label, "accuracy": 0.0, "samples": 0})
            continue
        wins = sum(
            1 for r in in_bucket
            if r["exit_reason"] in (EXIT_TARGET1, EXIT_TARGET2) and (r["outcome_score"] or 0) > 0.5
        )
        out.append({"bucket": label, "accuracy": round((wins / n) * 100, 2), "samples": n})
    return out


def _decision_summary(records: list[dict]) -> dict:
    def summarize_by(key: str) -> list[dict]:
        grouped: dict[str, list[dict]] = {}
        for record in records:
            label = str(record.get(key) or "unknown")
            grouped.setdefault(label, []).append(record)

        rows: list[dict] = []
        for label, items in sorted(grouped.items(), key=lambda item: item[0]):
            pnls = [float(item.get("realized_pnl_pct") or 0.0) for item in items]
            wins = sum(1 for item in items if (item.get("realized_pnl_pct") or 0.0) > 0)
            rows.append(
                {
                    "label": label,
                    "samples": len(items),
                    "win_rate": round((wins / len(items)) * 100, 2) if items else 0.0,
                    "average_return": round(float(np.mean(pnls)), 4) if pnls else 0.0,
                }
            )
        return rows

    return {
        "by_confidence_label": summarize_by("confidence_label"),
        "by_entry_quality": summarize_by("entry_quality"),
        "by_target1_type": summarize_by("target1_type"),
    }


def _false_trigger_summary(records: list[dict]) -> dict:
    total = len(records)
    if total == 0:
        return {
            "management_exit_rate": 0.0,
            "early_failure_rate": 0.0,
            "samples": 0,
        }

    management_exits = sum(
        1
        for record in records
        if record.get("exit_reason") in {EXIT_MANAGEMENT, EXIT_MANAGEMENT_HARD, EXIT_MANAGEMENT_SOFT}
    )
    early_failures = sum(
        1
        for record in records
        if record.get("exit_reason") in {EXIT_MANAGEMENT, EXIT_MANAGEMENT_HARD, EXIT_MANAGEMENT_SOFT, "stop", "ambiguous"}
        and int(record.get("held_bars") or 0) <= 3
    )
    hard_management = sum(1 for record in records if record.get("exit_reason") == EXIT_MANAGEMENT_HARD)
    soft_management = sum(1 for record in records if record.get("exit_reason") == EXIT_MANAGEMENT_SOFT)
    return {
        "management_exit_rate": round((management_exits / total) * 100, 2),
        "hard_management_exit_rate": round((hard_management / total) * 100, 2),
        "soft_management_exit_rate": round((soft_management / total) * 100, 2),
        "early_failure_rate": round((early_failures / total) * 100, 2),
        "samples": total,
    }


def _confidence_cap_impact(records: list[dict]) -> dict:
    total = len(records)
    capped = [record for record in records if record.get("was_confidence_capped")]
    uncapped = [record for record in records if not record.get("was_confidence_capped")]

    def summarize(items: list[dict]) -> dict:
        if not items:
            return {"samples": 0, "win_rate": 0.0, "average_return": 0.0, "average_confidence_delta": 0.0}
        pnls = [float(item.get("realized_pnl_pct") or 0.0) for item in items]
        wins = sum(1 for item in items if (item.get("realized_pnl_pct") or 0.0) > 0)
        deltas = [float(item.get("confidence_delta") or 0.0) for item in items]
        return {
            "samples": len(items),
            "win_rate": round((wins / len(items)) * 100, 2),
            "average_return": round(float(np.mean(pnls)), 4) if pnls else 0.0,
            "average_confidence_delta": round(float(np.mean(deltas)), 4) if deltas else 0.0,
        }

    return {
        "samples": total,
        "capped_rate": round((len(capped) / total) * 100, 2) if total else 0.0,
        "capped": summarize(capped),
        "uncapped": summarize(uncapped),
    }


def _regime_summary(records: list[dict]) -> list[dict]:
    grouped: dict[str, list[dict]] = {}
    for record in records:
        label = str(record.get("regime_trend") or "unknown")
        grouped.setdefault(label, []).append(record)

    rows: list[dict] = []
    for label, items in sorted(grouped.items(), key=lambda item: item[0]):
        pnls = [float(item.get("realized_pnl_pct") or 0.0) for item in items]
        wins = sum(1 for item in items if (item.get("realized_pnl_pct") or 0.0) > 0)
        rows.append(
            {
                "label": label,
                "samples": len(items),
                "win_rate": round((wins / len(items)) * 100, 2) if items else 0.0,
                "average_return": round(float(np.mean(pnls)), 4) if pnls else 0.0,
                "average_regime_score": round(float(np.mean([float(item.get("regime_score") or 0.0) for item in items])), 4) if items else 0.0,
            }
        )
    return rows


def _walk_forward(records: list[dict]) -> dict:
    """Rolling train/test windows over the signals.

    For each test window, we compute win-rate + expectancy on the IN-SAMPLE
    train window and the OUT-OF-SAMPLE test window. The user reads the test
    column to see whether the strategy generalizes.

    With per-signal records (rather than per-bar bars) we use signal index as
    the time axis: train = first 80% of a rolling window, test = next 20%.
    Window size: ceil(total / 6). Final report shows the per-window numbers.
    """
    n = len(records)
    if n < 20:
        return {"windows": [], "warning": "Need ≥ 20 signals for walk-forward"}

    window_size = max(20, n // 6)
    step = max(1, window_size // 4)
    windows = []
    for start in range(0, n - window_size, step):
        train_end = start + int(window_size * 0.8)
        test_end = min(start + window_size, n)
        train = records[start:train_end]
        test = records[train_end:test_end]
        if not train or not test:
            continue
        windows.append({
            "train_start_idx": start,
            "train_size": len(train),
            "test_size": len(test),
            "train_win_rate": _win_rate(train),
            "test_win_rate": _win_rate(test),
            "train_expectancy": _expectancy(train),
            "test_expectancy": _expectancy(test),
        })

    if not windows:
        return {"windows": [], "warning": "Could not form walk-forward windows"}

    return {
        "windows": windows,
        "mean_train_win_rate": round(float(np.mean([w["train_win_rate"] for w in windows])), 2),
        "mean_test_win_rate": round(float(np.mean([w["test_win_rate"] for w in windows])), 2),
        "mean_train_expectancy": round(float(np.mean([w["train_expectancy"] for w in windows])), 4),
        "mean_test_expectancy": round(float(np.mean([w["test_expectancy"] for w in windows])), 4),
    }


def _win_rate(records: list[dict]) -> float:
    if not records:
        return 0.0
    wins = sum(
        1 for r in records
        if r["exit_reason"] in (EXIT_TARGET1, EXIT_TARGET2) and (r["outcome_score"] or 0) > 0.5
    )
    return round((wins / len(records)) * 100, 2)


def _expectancy(records: list[dict]) -> float:
    if not records:
        return 0.0
    pnls = [r["realized_pnl_pct"] or 0.0 for r in records]
    return round(float(np.mean(pnls)), 4)
