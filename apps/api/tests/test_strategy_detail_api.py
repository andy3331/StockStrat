from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import app.api as api_module
from app.db.base import Base
from app.models.entities import BacktestRun, StrategyDefinition
from app.models.enums import Horizon, StrategyType


def test_strategy_detail_api_surfaces_reliability_and_backtest_fields(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)

    with Session(bind=engine) as db:
        strategy = StrategyDefinition(
            name="EMA Trend Continuation",
            horizon=Horizon.MEDIUM,
            strategy_type=StrategyType.EMA_TREND_CONTINUATION,
            description="Trend continuation after a controlled pullback.",
            parameters_json={},
            weights_json={"trend_alignment": 18, "risk_reward": 8},
            enabled=True,
        )
        db.add(strategy)
        db.commit()
        db.refresh(strategy)

        db.add(
            BacktestRun(
                run_time=datetime(2026, 5, 8, tzinfo=UTC),
                lookback_days=120,
                strategy_id=strategy.id,
                symbol_universe_json=["AAPL", "MSFT"],
                timeframe="1d",
                results_json={
                    "total_signals": 72,
                    "win_rate": 56.5,
                    "expectancy": 0.84,
                    "false_trigger_summary": {
                        "management_exit_rate": 14.0,
                        "hard_management_exit_rate": 6.0,
                        "soft_management_exit_rate": 8.0,
                        "early_failure_rate": 18.0,
                    },
                    "confidence_cap_impact": {"capped_rate": 38.0},
                    "walk_forward": {
                        "mean_test_expectancy": 0.42,
                        "mean_test_win_rate": 53.0,
                    },
                    "decision_model": {"enabled": True},
                },
            )
        )
        db.commit()

        monkeypatch.setattr(
            api_module,
            "summarize_strategy_health",
            lambda _db: [
                {
                    "strategy_id": strategy.id,
                    "sample_size": 24,
                    "signals_count": 31,
                    "win_rate": 58.0,
                    "avg_gain": 3.2,
                    "avg_loss": -1.4,
                    "below_threshold": False,
                    "meaningful_sample": True,
                    "reason": "Healthy and within guardrails.",
                    "calibration": {"is_valid": True, "sample_size": 72, "weights_version": 2},
                }
            ],
        )
        monkeypatch.setattr(api_module, "get_market_data_source_name", lambda: "alpaca")

        payload = api_module.get_strategy_detail(strategy.id, db)

    assert payload["reliability_grade"] == "live_paper_validated"
    assert "paper-tracked outcomes" in payload["reliability_reason"]
    assert payload["backtest_engine"] == "decision_aware"
    assert payload["latest_backtest"]["mean_test_expectancy"] == 0.42
    assert payload["latest_backtest"]["mean_test_win_rate"] == 53.0


def test_strategy_list_api_surfaces_reliability_grade(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)

    with Session(bind=engine) as db:
        strategy = StrategyDefinition(
            name="EMA Trend Continuation",
            horizon=Horizon.MEDIUM,
            strategy_type=StrategyType.EMA_TREND_CONTINUATION,
            description="Trend continuation after a controlled pullback.",
            parameters_json={},
            weights_json={"trend_alignment": 18, "risk_reward": 8},
            enabled=True,
        )
        db.add(strategy)
        db.commit()
        db.refresh(strategy)

        db.add(
            BacktestRun(
                run_time=datetime(2026, 5, 8, tzinfo=UTC),
                lookback_days=120,
                strategy_id=strategy.id,
                symbol_universe_json=["AAPL", "MSFT"],
                timeframe="1d",
                results_json={
                    "total_signals": 64,
                    "win_rate": 55.0,
                    "expectancy": 0.6,
                    "false_trigger_summary": {"early_failure_rate": 19.0},
                    "walk_forward": {"mean_test_expectancy": 0.31, "mean_test_win_rate": 52.0},
                    "decision_model": {"enabled": True},
                },
            )
        )
        db.commit()

        monkeypatch.setattr(
            api_module,
            "summarize_strategy_health",
            lambda _db: [
                {
                    "strategy_id": strategy.id,
                    "sample_size": 22,
                    "signals_count": 29,
                    "win_rate": 57.0,
                    "avg_gain": 3.1,
                    "avg_loss": -1.3,
                    "below_threshold": False,
                    "meaningful_sample": True,
                    "reason": "Healthy and within guardrails.",
                    "calibration": {"is_valid": True, "sample_size": 64, "weights_version": 2},
                }
            ],
        )

        payload = api_module.get_strategies(db)

    assert len(payload) == 1
    assert payload[0]["reliability_grade"] == "live_paper_validated"
    assert payload[0]["backtest_engine"] == "decision_aware"


def test_strategy_list_api_surfaces_user_defined_playbit_strategy(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)

    with Session(bind=engine) as db:
        strategy = StrategyDefinition(
            name="PlayBit EMA Long-Term Swing",
            horizon=Horizon.LONG,
            strategy_type=StrategyType.PLAYBIT_EMA_LONG_SWING,
            description="User-defined PlayBit EMA channel reclaim strategy.",
            parameters_json={"user_defined": True, "scan_window": "end_of_day"},
            weights_json={"trend_alignment": 18, "risk_reward": 8},
            enabled=True,
        )
        db.add(strategy)
        db.commit()

        monkeypatch.setattr(api_module, "summarize_strategy_health", lambda _db: [])

        payload = api_module.get_strategies(db)

    assert len(payload) == 1
    assert payload[0]["strategy_type"] == StrategyType.PLAYBIT_EMA_LONG_SWING
    assert payload[0]["user_defined"] is True
    assert "user_defined" in payload[0]["strategy_tags"]
    assert "end_of_day" in payload[0]["strategy_tags"]
    assert payload[0]["management_coverage"] == "normalized"
