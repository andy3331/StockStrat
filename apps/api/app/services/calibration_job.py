"""Calibration job: refit per-strategy isotonic calibration nightly.

Runs from the scheduler. Reads completed signals (target_hit OR stopped OR
expired with a numeric outcome_score), fits one calibration per strategy +
weights_version, persists into `strategy_calibrations`.

The scanner reads from this table at score time; until a fit exists for a
strategy, `apply_calibration_for(strategy_id, weights_version, raw_score)`
returns the raw score unchanged (and `is_calibrated=False`).
"""
from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.models.entities import (
    Signal,
    SignalOutcome,
    StrategyCalibration,
    StrategyDefinition,
)
from app.services.calibration import (
    CompletedSignal,
    compute_brier_score,
    compute_bucket_accuracy,
    fit_isotonic,
    reliability_diagram,
)

logger = logging.getLogger(__name__)


def _completed_signals_for(db: Session, strategy_id: int, weights_version: int) -> list[CompletedSignal]:
    """Pull completed signals for one strategy + weights_version cohort."""
    rows = (
        db.query(Signal, SignalOutcome)
        .join(SignalOutcome, SignalOutcome.signal_id == Signal.id)
        .filter(Signal.strategy_id == strategy_id)
        .filter(Signal.strategy_version == weights_version)
        .filter(SignalOutcome.outcome_score.isnot(None))
        .all()
    )
    out: list[CompletedSignal] = []
    for signal, outcome in rows:
        # Use stored raw_score from reasoning_json meta when present; fall back to
        # confidence_score for legacy rows where raw == calibrated.
        meta = signal.reasoning_json.get("meta", {}) if signal.reasoning_json else {}
        raw = float(meta.get("raw_score", signal.confidence_score))
        # Favorable outcome now means a positive realized result, not only a
        # clean target hit. This keeps calibration aligned with live trade quality.
        target_hit = (outcome.realized_pnl_pct or 0.0) > 0
        realized = outcome.realized_pnl_pct or 0.0
        out.append(
            CompletedSignal(
                raw_score=raw,
                target_hit=target_hit,
                realized_pnl_pct=realized,
                weights_version=weights_version,
            )
        )
    return out


def fit_and_persist_calibration(db: Session, strategy_id: int, weights_version: int) -> StrategyCalibration:
    completed = _completed_signals_for(db, strategy_id, weights_version)
    iso = fit_isotonic(completed, weights_version=weights_version)
    buckets = compute_bucket_accuracy(completed)
    brier = compute_brier_score(completed)
    reliability = reliability_diagram(completed)

    existing = (
        db.query(StrategyCalibration)
        .filter(
            StrategyCalibration.strategy_id == strategy_id,
            StrategyCalibration.weights_version == weights_version,
        )
        .one_or_none()
    )
    record = existing or StrategyCalibration(
        strategy_id=strategy_id,
        weights_version=weights_version,
    )
    record.sample_size = iso.sample_size
    record.brier_score = brier
    record.x_breaks_json = list(iso.x_breaks)
    record.y_values_json = list(iso.y_values)
    record.bucket_accuracy_json = [
        {
            "bucket": b.bucket,
            "lo": b.lo,
            "hi": b.hi,
            "samples": b.samples,
            "accuracy": b.accuracy,
            "avg_gain": b.avg_gain,
            "avg_loss": b.avg_loss,
        }
        for b in buckets
    ]
    record.reliability_diagram_json = reliability
    record.is_valid = iso.is_valid()
    db.add(record)
    db.commit()
    return record


def run_calibration_job(db: Session) -> list[StrategyCalibration]:
    """Refit calibration for every (strategy, weights_version) cohort that has
    at least one completed signal."""
    pairs = (
        db.query(Signal.strategy_id, Signal.strategy_version)
        .join(SignalOutcome, SignalOutcome.signal_id == Signal.id)
        .filter(SignalOutcome.outcome_score.isnot(None))
        .distinct()
        .all()
    )
    out: list[StrategyCalibration] = []
    for strategy_id, weights_version in pairs:
        try:
            rec = fit_and_persist_calibration(db, strategy_id, weights_version)
            out.append(rec)
            logger.info(
                "Calibration fitted strategy_id=%s version=%s n=%s brier=%s valid=%s",
                strategy_id, weights_version, rec.sample_size, rec.brier_score, rec.is_valid,
            )
        except Exception:
            logger.exception("Calibration fit failed for strategy=%s version=%s", strategy_id, weights_version)
    return out


def get_calibration(db: Session, strategy_id: int, weights_version: int) -> StrategyCalibration | None:
    return (
        db.query(StrategyCalibration)
        .filter(
            StrategyCalibration.strategy_id == strategy_id,
            StrategyCalibration.weights_version == weights_version,
        )
        .one_or_none()
    )
