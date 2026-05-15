from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session, joinedload

from app.models.entities import Signal, SignalOutcome, StrategyDefinition
from app.models.enums import SignalStatus
from app.services.bar_store import get_price_bars
from app.services.market_data import get_market_data_provider
from app.services.outcome_walker import (
    EXIT_AMBIGUOUS,
    EXIT_OPEN,
    EXIT_STOP,
    EXIT_TARGET1,
    EXIT_TARGET2,
    EXIT_TIME_STOP,
    walk_long_trade,
)

MIN_MEANINGFUL_SAMPLES = 20
TARGET_WIN_RATE_FLOOR = 55.0


# How many bars (in the signal's own timeframe) to walk past signal_time when
# resolving an outcome. The strategy's `parameters_json["max_hold_bars"]` overrides
# these defaults at the per-signal level — these are only fallbacks for legacy
# signals lacking that key.
DEFAULT_MAX_HOLD_BARS_BY_TIMEFRAME = {
    "5m": 78,    # ≈ 1 RTH session
    "15m": 130,  # ≈ 5 RTH sessions
    "1d": 20,    # 4 weeks
}

# Approximate seconds per timeframe bar (regular hours equivalent), used to bound
# the bars-fetch window so we don't pull a year of data per signal.
SECONDS_PER_BAR = {
    "5m": 5 * 60,
    "15m": 15 * 60,
    "1h": 60 * 60,
    "1d": 24 * 60 * 60,
}


def _aware_utc(value: datetime) -> datetime:
    """Some DB drivers (SQLite) drop tz on round-trip. Coerce to UTC-aware."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _max_hold_for(signal: Signal) -> int:
    explicit = (signal.strategy.parameters_json or {}).get("max_hold_bars")
    if isinstance(explicit, int) and explicit > 0:
        return explicit
    return DEFAULT_MAX_HOLD_BARS_BY_TIMEFRAME.get(signal.timeframe, 20)


def _walk_window_end(signal: Signal, max_hold_bars: int) -> datetime:
    seconds = SECONDS_PER_BAR.get(signal.timeframe, 24 * 60 * 60)
    # Pad by 3x to give weekends/halts headroom for daily bars.
    return _aware_utc(signal.signal_time) + timedelta(seconds=seconds * max_hold_bars * 3)


def _bars_after(signal: Signal, max_hold_bars: int, db: Session):
    provider = get_market_data_provider()
    signal_time = _aware_utc(signal.signal_time)
    end = min(_walk_window_end(signal, max_hold_bars), datetime.now(UTC))
    bars = get_price_bars(db, signal.symbol, signal.timeframe, signal_time, end,
                          provider=provider, prefer_cache=True)
    if bars.empty:
        return bars
    # Exclude the trigger bar itself; the walker should evaluate bars *after* signal_time.
    bars = bars[bars["timestamp"] > signal_time].reset_index(drop=True)
    return bars


def _prefetch_outcome_bars(db: Session, signals: list[Signal], provider) -> None:
    """Batch-fetch bars for all open signals so the walker has fresh data.

    Groups signals by timeframe, then uses get_bars_multi to fetch in bulk
    instead of making individual API calls per signal. Uses a savepoint so
    any persist failures don't roll back the caller's transaction.
    """
    from app.services.bar_store import persist_price_bars

    # Group unique (symbol_ticker, timeframe) pairs with their time ranges.
    by_tf: dict[str, dict[str, tuple[datetime, datetime]]] = {}
    for signal in signals:
        tf = signal.timeframe or "1d"
        max_hold = _max_hold_for(signal)
        signal_time = _aware_utc(signal.signal_time)
        end = min(_walk_window_end(signal, max_hold), datetime.now(UTC))
        ticker = signal.symbol.ticker
        if tf not in by_tf:
            by_tf[tf] = {}
        if ticker in by_tf[tf]:
            existing_start, existing_end = by_tf[tf][ticker]
            by_tf[tf][ticker] = (min(existing_start, signal_time), max(existing_end, end))
        else:
            by_tf[tf][ticker] = (signal_time, end)

    for tf, ticker_ranges in by_tf.items():
        tickers = list(ticker_ranges.keys())
        if not tickers:
            continue
        global_start = min(r[0] for r in ticker_ranges.values())
        global_end = max(r[1] for r in ticker_ranges.values())
        try:
            bars_map = provider.get_bars_multi(tickers, tf, global_start, global_end)
        except Exception:
            continue
        ticker_to_id = {s.symbol.ticker: s.symbol.id for s in signals if s.symbol.ticker in tickers}
        for ticker, bars_df in bars_map.items():
            if bars_df.empty:
                continue
            sym_id = ticker_to_id.get(ticker)
            if sym_id is None:
                continue
            # Use a savepoint so a single persist failure doesn't nuke the
            # caller's transaction (e.g. the scanner's committed signals).
            nested = db.begin_nested()
            try:
                persist_price_bars(db, sym_id, tf, bars_df)
                nested.commit()
            except Exception:
                nested.rollback()


def evaluate_signal_outcomes(db: Session, only_open: bool = True) -> list[SignalOutcome]:
    provider = get_market_data_provider()
    query = (
        db.query(Signal)
        .options(joinedload(Signal.symbol), joinedload(Signal.strategy), joinedload(Signal.outcome))
        .filter(Signal.data_source == provider.source_name)
    )
    if only_open:
        query = query.filter(Signal.status == SignalStatus.OPEN)

    signals = query.all()
    outcomes: list[SignalOutcome] = []

    # Batch-fetch bars for all open signals so the walker has fresh post-signal
    # data. This replaces per-signal API calls with a few batch requests.
    if signals:
        _prefetch_outcome_bars(db, signals, provider)

    for signal in signals:
        max_hold = _max_hold_for(signal)
        try:
            bars = _bars_after(signal, max_hold, db)
        except Exception:
            continue
        if bars.empty:
            # No bars yet → leave open, don't fabricate an outcome.
            continue

        try:
            report = walk_long_trade(
                bars,
                entry=signal.entry_price,
                stop=signal.stop_price,
                target1=signal.target_1,
                target2=signal.target_2,
                max_hold_bars=max_hold,
            )
        except ValueError:
            # Bad entry/stop relationship — skip but don't crash.
            continue

        if report.exit_reason == EXIT_OPEN:
            if signal.status != SignalStatus.OPEN:
                signal.status = SignalStatus.OPEN
                if signal.outcome is not None:
                    db.delete(signal.outcome)
            continue

        # Update Signal.status from walker verdict.
        if report.exit_reason in (EXIT_TARGET1, EXIT_TARGET2):
            signal.status = SignalStatus.TARGET_HIT
        elif report.exit_reason == EXIT_AMBIGUOUS:
            signal.status = SignalStatus.STOPPED  # conservative
        elif report.exit_reason == EXIT_STOP:
            signal.status = SignalStatus.STOPPED
        elif report.exit_reason == EXIT_TIME_STOP:
            signal.status = SignalStatus.EXPIRED

        outcome = signal.outcome or SignalOutcome(signal_id=signal.id)
        outcome.target_hit = report.target_hit
        outcome.stop_hit = report.stop_hit
        outcome.max_gain_pct = report.max_gain_pct
        outcome.max_loss_pct = report.max_loss_pct
        outcome.outcome_score = report.outcome_score
        outcome.exit_reason = report.exit_reason
        outcome.exit_price = report.exit_price
        outcome.exit_time = report.exit_time
        outcome.held_bars = report.held_bars
        outcome.realized_pnl_pct = report.realized_pnl_pct
        outcome.was_partial = report.was_partial
        outcome.evaluated_at = datetime.now(UTC)
        db.merge(outcome)
        outcomes.append(outcome)

    db.commit()
    return outcomes


def summarize_strategy_health(db: Session) -> list[dict]:
    # Local import to avoid circular: calibration_job → calibration → entities.
    from app.services.calibration_job import get_calibration

    rows: list[dict] = []
    strategies = db.query(StrategyDefinition).order_by(StrategyDefinition.horizon, StrategyDefinition.name).all()

    for strategy in strategies:
        signals = (
            db.query(Signal)
            .options(joinedload(Signal.outcome))
            .filter(Signal.strategy_id == strategy.id)
            .all()
        )
        completed = [signal for signal in signals if signal.outcome and signal.outcome.outcome_score is not None]
        sample_size = len(completed)
        # Favorable outcome = positive realized result, even if it came from a
        # profitable time stop or partial sequence instead of a clean target exit.
        wins = sum(
            1
            for signal in completed
            if signal.outcome
            and (signal.outcome.realized_pnl_pct or 0.0) > 0
        )
        win_rate = round((wins / sample_size) * 100, 2) if sample_size else 0.0

        # Use realized_pnl_pct (signed) for accurate gain/loss averaging.
        realized = [signal.outcome.realized_pnl_pct or 0.0 for signal in completed]
        gain_realizations = [r for r in realized if r > 0]
        loss_realizations = [r for r in realized if r < 0]
        avg_gain = round(sum(gain_realizations) / len(gain_realizations), 2) if gain_realizations else 0.0
        avg_loss = round(sum(loss_realizations) / len(loss_realizations), 2) if loss_realizations else 0.0
        meaningful = sample_size >= MIN_MEANINGFUL_SAMPLES
        below_floor = meaningful and win_rate < TARGET_WIN_RATE_FLOOR

        recommendation = "Collect more samples before changing this strategy."
        proposed_changes: dict[str, float] = {}
        if below_floor:
            recommendation = "Win rate is below threshold. Tighten weights on weak-confirmation setups and review invalidation discipline."
            proposed_changes = {
                "volume_confirmation": 2.0,
                "setup_quality": 1.5,
                "risk_reward": 1.5,
                "recent_bias": -1.0,
            }
        elif meaningful:
            recommendation = "Performance is above the minimum threshold. Keep monitoring before making changes."

        # Pull real calibration (real bucket accuracy + Brier) when available.
        calibration_rec = get_calibration(db, strategy.id, strategy.weights_version)
        calibration_payload: dict | None = None
        if calibration_rec is not None:
            calibration_payload = {
                "fitted_at": calibration_rec.fitted_at.isoformat() if calibration_rec.fitted_at else None,
                "sample_size": calibration_rec.sample_size,
                "is_valid": calibration_rec.is_valid,
                "brier_score": calibration_rec.brier_score,
                "bucket_accuracy": calibration_rec.bucket_accuracy_json,
                "reliability_diagram": calibration_rec.reliability_diagram_json,
                "weights_version": calibration_rec.weights_version,
            }

        rows.append(
            {
                "strategy_id": strategy.id,
                "strategy_name": strategy.name,
                "horizon": strategy.horizon,
                "current_weights": strategy.weights_json,
                "signals_count": len(signals),
                "sample_size": sample_size,
                "win_rate": win_rate,
                "avg_gain": avg_gain,
                "avg_loss": avg_loss,
                "below_threshold": below_floor,
                "meaningful_sample": meaningful,
                "proposed_weight_changes": proposed_changes,
                "reason": recommendation,
                "calibration": calibration_payload,
            }
        )

    return rows
