"""Tests for the closed-loop weight learner.

We're guarding against:
1. The learner refusing to refit when sample size is below threshold.
2. EWMA blend behaving correctly (not whipsawing).
3. The renormalization producing valid weights (sum, floor, ceiling).
4. Auto-disable firing only above the sample-size gate AND when win rate < floor.
"""
from __future__ import annotations

import numpy as np
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models.entities import (
    Signal,
    SignalFeature,
    SignalOutcome,
    StrategyDefinition,
    Symbol,
)
from app.models.enums import Horizon, SignalStatus, StrategyType
from app.services.weight_learner import (
    EWMA_ALPHA,
    METRIC_COLUMNS,
    MIN_SAMPLES_TO_FIT,
    WEIGHT_CEIL,
    WEIGHT_FLOOR,
    WEIGHT_TOTAL,
    _coefficients_to_weights,
    _ewma_blend,
    auto_disable_underperformers,
    fit_strategy_weights,
)


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _seed(db: Session, *, weights: dict[str, float] | None = None, weights_version: int = 1):
    sym = Symbol(ticker="AAPL", sector="Technology", active=True)
    db.add(sym)
    strat = StrategyDefinition(
        name="Test Strategy",
        horizon=Horizon.MEDIUM,
        strategy_type=StrategyType.EMA_TREND_CONTINUATION,
        description="t",
        parameters_json={"timeframe": "1d", "max_hold_bars": 5},
        weights_json=weights or {k: 15.0 for k in METRIC_COLUMNS},
        weights_version=weights_version,
        enabled=True,
    )
    db.add(strat)
    db.commit()
    return sym, strat


def _make_signal_outcome(
    db: Session,
    sym: Symbol,
    strat: StrategyDefinition,
    *,
    signal_id_seed: int,
    metric_values: dict[str, float],
    target_hit: bool,
    weights_version: int = 1,
):
    sig = Signal(
        symbol_id=sym.id,
        strategy_id=strat.id,
        scan_batch_id=f"b{signal_id_seed}",
        strategy_version=weights_version,
        data_source="alpaca",
        timeframe="1d",
        horizon=Horizon.MEDIUM,
        signal_time=__import__("datetime").datetime.now(__import__("datetime").UTC),
        entry_price=100,
        stop_price=99,
        target_1=102,
        target_2=104,
        confidence_score=70,
        reasoning_json={"meta": {}},
        score_breakdown_json={},
        warnings_json=[],
        invalidation_json=[],
        status=SignalStatus.TARGET_HIT if target_hit else SignalStatus.STOPPED,
    )
    db.add(sig)
    db.flush()
    feat = SignalFeature(
        signal_id=sig.id,
        feature_snapshot_json={},
    )
    for key, val in metric_values.items():
        setattr(feat, f"metric_{key}", float(val))
    db.add(feat)
    out = SignalOutcome(
        signal_id=sig.id,
        target_hit=target_hit,
        stop_hit=not target_hit,
        max_gain_pct=2.0 if target_hit else 0.5,
        max_loss_pct=-0.5 if target_hit else -1.0,
        outcome_score=1.0 if target_hit else 0.0,
        exit_reason="target1" if target_hit else "stop",
        exit_price=102 if target_hit else 99,
        held_bars=3,
        realized_pnl_pct=2.0 if target_hit else -1.0,
        was_partial=False,
    )
    db.add(out)
    db.commit()


def test_learner_refuses_below_threshold(db):
    sym, strat = _seed(db)
    # Add only 10 signals — below threshold (50).
    for i in range(10):
        _make_signal_outcome(
            db, sym, strat,
            signal_id_seed=i,
            metric_values={k: 10.0 for k in METRIC_COLUMNS},
            target_hit=(i % 2 == 0),
        )
    result = fit_strategy_weights(db, strat)
    assert result.refit is False
    assert result.weights_before == result.weights_after
    assert result.sample_size == 10


def test_learner_refits_above_threshold_and_ewma_blends(db):
    sym, strat = _seed(db, weights={k: 15.0 for k in METRIC_COLUMNS})
    rng = np.random.default_rng(42)
    # Generate 60 samples where trend_alignment strongly predicts wins.
    for i in range(60):
        ta = float(rng.uniform(0, 25))
        # Wins biased by trend_alignment.
        win = rng.random() < (ta / 25.0) * 0.8 + 0.1
        metrics = {k: float(rng.uniform(0, 10)) for k in METRIC_COLUMNS}
        metrics["trend_alignment"] = ta
        _make_signal_outcome(
            db, sym, strat,
            signal_id_seed=i,
            metric_values=metrics,
            target_hit=win,
        )
    result = fit_strategy_weights(db, strat)
    assert result.refit is True
    assert result.sample_size >= MIN_SAMPLES_TO_FIT

    # Weights should still sum to ~WEIGHT_TOTAL after EWMA + clip.
    total = sum(result.weights_after.values())
    assert abs(total - WEIGHT_TOTAL) < 0.5

    # All weights are between FLOOR and CEIL.
    for v in result.weights_after.values():
        assert WEIGHT_FLOOR <= v <= WEIGHT_CEIL + 1e-6

    # EWMA: changes should be at most ~ alpha × (max possible delta).
    # With weights starting at 15 and EWMA at 0.15, no single weight should
    # have moved by more than ~ alpha × WEIGHT_TOTAL.
    for k in METRIC_COLUMNS:
        delta = abs(result.weights_after[k] - result.weights_before[k])
        assert delta <= EWMA_ALPHA * WEIGHT_TOTAL + 1.0


def test_ewma_blend_preserves_total():
    current = {k: 15.0 for k in METRIC_COLUMNS}
    proposed = {k: 5.0 for k in METRIC_COLUMNS[:3]} | {k: 25.0 for k in METRIC_COLUMNS[3:]}
    blended = _ewma_blend(current, proposed)
    total = sum(blended.values())
    assert abs(total - WEIGHT_TOTAL) < 0.5


def test_coefficients_to_weights_handles_negatives():
    """Negative coefficients should not produce negative weights."""
    coeffs = np.array([-1.0, -0.5, 0.0, 0.5, 1.0, 2.0, 3.0])
    weights = _coefficients_to_weights(coeffs, {k: 15.0 for k in METRIC_COLUMNS})
    for v in weights.values():
        assert v >= WEIGHT_FLOOR
        assert v <= WEIGHT_CEIL


def test_auto_disable_fires_for_underperformers(db):
    sym, strat = _seed(db)
    # 50 outcomes, only 10 wins → 20% win rate, well below 40% floor.
    for i in range(50):
        _make_signal_outcome(
            db, sym, strat,
            signal_id_seed=i,
            metric_values={k: 10.0 for k in METRIC_COLUMNS},
            target_hit=(i < 10),
        )
    disabled = auto_disable_underperformers(db)
    db.commit()
    assert len(disabled) == 1
    assert disabled[0].id == strat.id
    db.refresh(strat)
    assert strat.enabled is False
    assert "Auto-disabled" in (strat.disabled_reason or "")


def test_auto_disable_does_not_fire_for_small_samples(db):
    sym, strat = _seed(db)
    # Only 30 outcomes — below DISABLE_SAMPLE_SIZE (50).
    for i in range(30):
        _make_signal_outcome(
            db, sym, strat,
            signal_id_seed=i,
            metric_values={k: 10.0 for k in METRIC_COLUMNS},
            target_hit=(i < 5),    # 5/30 = 17%, very bad — but sample too small
        )
    disabled = auto_disable_underperformers(db)
    assert len(disabled) == 0
    db.refresh(strat)
    assert strat.enabled is True
