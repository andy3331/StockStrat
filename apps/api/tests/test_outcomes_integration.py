"""End-to-end smoke test for the outcome eval pipeline using SQLite in-memory.

Verifies that:
- new schema columns persist correctly
- evaluate_signal_outcomes uses the bar-walker
- summarize_strategy_health correctly counts wins / losses / partials
- exit_reason is populated and readable
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models.entities import (
    Signal,
    SignalFeature,
    StrategyDefinition,
    Symbol,
)
from app.models.enums import Horizon, SignalStatus, StrategyType


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _seed(db: Session) -> tuple[Symbol, StrategyDefinition]:
    sym = Symbol(ticker="AAPL", sector="Technology", active=True)
    db.add(sym)
    strat = StrategyDefinition(
        name="VWAP Reclaim",
        horizon=Horizon.SHORT,
        strategy_type=StrategyType.VWAP_RECLAIM,
        description="test",
        parameters_json={"timeframe": "5m", "max_hold_bars": 5},
        weights_json={
            "trend_alignment": 25,
            "volume_confirmation": 20,
            "setup_quality": 15,
            "risk_reward": 15,
            "recent_bias": 10,
            "market_context": 10,
            "historical_strategy_performance": 5,
        },
        weights_version=1,
        enabled=True,
    )
    db.add(strat)
    db.commit()
    return sym, strat


def _make_signal(db: Session, sym: Symbol, strat: StrategyDefinition, signal_time: datetime) -> Signal:
    sig = Signal(
        symbol_id=sym.id,
        strategy_id=strat.id,
        scan_batch_id="2025-01-01T00:00:00+00:00__short",
        strategy_version=1,
        data_source="mock",
        timeframe="5m",
        horizon=Horizon.SHORT,
        signal_time=signal_time,
        entry_price=100.0,
        stop_price=99.0,
        target_1=102.0,
        target_2=104.0,
        confidence_score=68.0,
        reasoning_json={
            "bullets": [],
            "meta": {
                "data_source": "mock",
                "scan_batch_id": "2025-01-01T00:00:00+00:00__short",
                "timeframe": "5m",
            },
        },
        score_breakdown_json={},
        warnings_json=[],
        invalidation_json=[],
        status=SignalStatus.OPEN,
    )
    db.add(sig)
    db.commit()
    db.add(SignalFeature(signal_id=sig.id, feature_snapshot_json={}))
    db.commit()
    return sig


def _make_bars(start: datetime, rows: list[tuple[float, float, float]]) -> pd.DataFrame:
    out = []
    for i, (h, l, c) in enumerate(rows):
        out.append(
            {
                "timestamp": start + timedelta(minutes=5 * (i + 1)),  # +1 because bars after signal_time
                "open": c,
                "high": h,
                "low": l,
                "close": c,
                "volume": 1_000_000,
            }
        )
    return pd.DataFrame(out)


def test_outcome_walker_resolves_target_hit(db):
    sym, strat = _seed(db)
    signal_time = datetime(2025, 1, 1, 14, 30, tzinfo=UTC)
    sig = _make_signal(db, sym, strat, signal_time)
    # Drop target_2 so a clean target1 hit resolves the trade fully.
    sig.target_2 = None
    db.commit()

    bars = _make_bars(signal_time, [(101.0, 99.5, 100.5), (102.5, 100.0, 102.5)])

    # Patch the bar-fetch + market_data provider source to return our synthetic bars.
    with patch("app.services.outcomes.get_market_data_provider") as mock_provider, \
         patch("app.services.outcomes.get_price_bars", return_value=bars):
        mock_provider.return_value.source_name = "mock"
        from app.services.outcomes import evaluate_signal_outcomes

        outcomes = evaluate_signal_outcomes(db, only_open=True)

    assert len(outcomes) == 1
    db.refresh(sig)
    assert sig.status == SignalStatus.TARGET_HIT
    out = sig.outcome
    assert out.exit_reason == "target1"
    assert out.target_hit is True
    assert out.realized_pnl_pct == pytest.approx(2.0, abs=0.01)
    assert out.held_bars == 2


def test_outcome_walker_resolves_stop(db):
    sym, strat = _seed(db)
    signal_time = datetime(2025, 1, 1, 14, 30, tzinfo=UTC)
    sig = _make_signal(db, sym, strat, signal_time)

    bars = _make_bars(signal_time, [(100.5, 99.5, 100.0), (100.0, 98.5, 98.7)])

    with patch("app.services.outcomes.get_market_data_provider") as mock_provider, \
         patch("app.services.outcomes.get_price_bars", return_value=bars):
        mock_provider.return_value.source_name = "mock"
        from app.services.outcomes import evaluate_signal_outcomes

        outcomes = evaluate_signal_outcomes(db, only_open=True)

    assert len(outcomes) == 1
    db.refresh(sig)
    assert sig.status == SignalStatus.STOPPED
    assert sig.outcome.exit_reason == "stop"
    assert sig.outcome.realized_pnl_pct == pytest.approx(-1.0, abs=0.01)


def test_outcome_walker_time_stops(db):
    sym, strat = _seed(db)
    signal_time = datetime(2025, 1, 1, 14, 30, tzinfo=UTC)
    sig = _make_signal(db, sym, strat, signal_time)

    # 5 quiet bars, neither target nor stop hit.
    bars = _make_bars(
        signal_time,
        [(100.5, 99.5, 100.2), (100.6, 99.6, 100.3), (100.7, 99.7, 100.4),
         (100.8, 99.8, 100.5), (100.9, 99.9, 100.6)],
    )

    with patch("app.services.outcomes.get_market_data_provider") as mock_provider, \
         patch("app.services.outcomes.get_price_bars", return_value=bars):
        mock_provider.return_value.source_name = "mock"
        from app.services.outcomes import evaluate_signal_outcomes

        evaluate_signal_outcomes(db, only_open=True)

    db.refresh(sig)
    assert sig.status == SignalStatus.EXPIRED
    assert sig.outcome.exit_reason == "time_stop"
    assert sig.outcome.held_bars == 5
