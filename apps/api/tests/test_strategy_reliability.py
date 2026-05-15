from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

from app.models.enums import StrategyType
from app.api import (
    RELIABILITY_BACKTESTED,
    RELIABILITY_LIVE_PAPER_VALIDATED,
    RELIABILITY_LOGIC_VALIDATED,
    RELIABILITY_UNVERIFIED,
    RELIABILITY_WALK_FORWARD_VALIDATED,
    _strategy_reliability_grade_with_backtest,
    _strategy_reliability_reason,
)


def _strategy(strategy_type: StrategyType):
    return SimpleNamespace(strategy_type=strategy_type)


def _run(results: dict):
    return SimpleNamespace(run_time=datetime(2026, 5, 8, tzinfo=UTC), results_json=results)


def test_legacy_strategy_remains_unverified_without_normalized_management():
    grade = _strategy_reliability_grade_with_backtest(
        _strategy(StrategyType.HIGH_RELATIVE_VOLUME_MOMENTUM),
        {"sample_size": 4, "meaningful_sample": False},
        None,
    )

    assert grade == RELIABILITY_UNVERIFIED


def test_normalized_strategy_without_backtest_is_logic_validated():
    grade = _strategy_reliability_grade_with_backtest(
        _strategy(StrategyType.EMA_TREND_CONTINUATION),
        {"sample_size": 18, "meaningful_sample": True},
        None,
    )

    assert grade == RELIABILITY_LOGIC_VALIDATED


def test_decision_aware_strategy_can_be_backtested():
    grade = _strategy_reliability_grade_with_backtest(
        _strategy(StrategyType.EMA_TREND_CONTINUATION),
        {
            "sample_size": 14,
            "meaningful_sample": False,
            "calibration": {"is_valid": True},
        },
        _run(
            {
                "decision_model": {"enabled": True},
                "total_signals": 36,
                "false_trigger_summary": {"early_failure_rate": 24.0},
                "walk_forward": {"mean_test_expectancy": -0.1, "mean_test_win_rate": 47.0},
            }
        ),
    )

    assert grade == RELIABILITY_BACKTESTED


def test_decision_aware_strategy_can_be_walk_forward_validated():
    grade = _strategy_reliability_grade_with_backtest(
        _strategy(StrategyType.EMA_TREND_CONTINUATION),
        {
            "sample_size": 16,
            "meaningful_sample": False,
            "calibration": {"is_valid": True},
        },
        _run(
            {
                "decision_model": {"enabled": True},
                "total_signals": 64,
                "false_trigger_summary": {"early_failure_rate": 18.0},
                "walk_forward": {"mean_test_expectancy": 0.42, "mean_test_win_rate": 53.0},
            }
        ),
    )

    assert grade == RELIABILITY_WALK_FORWARD_VALIDATED


def test_decision_aware_strategy_can_be_live_paper_validated():
    summary = {
        "sample_size": 24,
        "meaningful_sample": True,
        "calibration": {"is_valid": True},
    }
    run = _run(
        {
            "decision_model": {"enabled": True},
            "total_signals": 72,
            "false_trigger_summary": {"early_failure_rate": 16.0},
            "walk_forward": {"mean_test_expectancy": 0.58, "mean_test_win_rate": 55.0},
        }
    )

    grade = _strategy_reliability_grade_with_backtest(
        _strategy(StrategyType.EMA_TREND_CONTINUATION),
        summary,
        run,
    )
    reason = _strategy_reliability_reason(
        _strategy(StrategyType.EMA_TREND_CONTINUATION),
        summary,
        run,
    )

    assert grade == RELIABILITY_LIVE_PAPER_VALIDATED
    assert "paper-tracked outcomes" in reason
