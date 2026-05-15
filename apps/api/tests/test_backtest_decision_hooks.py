from __future__ import annotations

from types import SimpleNamespace

import pandas as pd

from app.models.enums import Horizon, StrategyType
from app.services.backtest import (
    BacktestCandidate,
    EXIT_MANAGEMENT_HARD,
    EXIT_MANAGEMENT_SOFT,
    _bucket_accuracy,
    _build_backtest_decision,
    _confidence_cap_impact,
    _evaluate_at_index,
    _regime_summary,
    _false_trigger_summary,
    _management_exit_report,
    _decision_summary,
)
from app.services.strategies.base import StrategyBaseV2
from app.services.strategy_types import StrategyResult


class _RecordingStrategy(StrategyBaseV2):
    name = "Recording"
    horizon = Horizon.MEDIUM
    strategy_type = StrategyType.RSI_RESET
    required_timeframes = ["1d"]
    primary_timeframe = "1d"

    def __init__(self) -> None:
        self.last_ctx = None

    def evaluate(self, ctx):
        self.last_ctx = ctx
        return StrategyResult(
            triggered=False,
            entry=0.0,
            stop=0.0,
            target1=0.0,
            target2=None,
            max_hold_bars=0,
            reasoning=[],
            invalidation_rules=[],
            features={},
            setup_quality=0.0,
        )


def test_bucket_accuracy_can_use_effective_confidence_key():
    records = [
        {"effective_confidence": 78, "exit_reason": "target1", "outcome_score": 1.0},
        {"effective_confidence": 82, "exit_reason": "stop", "outcome_score": 0.0},
        {"effective_confidence": 91, "exit_reason": "target2", "outcome_score": 1.0},
    ]

    buckets = _bucket_accuracy(records, confidence_key="effective_confidence")

    assert any(bucket["bucket"] == "75-89" and bucket["samples"] == 2 for bucket in buckets)
    assert any(bucket["bucket"] == "90-100" and bucket["accuracy"] == 100.0 for bucket in buckets)


def test_decision_summary_groups_by_label_and_target_type():
    records = [
        {"confidence_label": "strong", "entry_quality": "ideal", "target1_type": "structure_based", "realized_pnl_pct": 2.5},
        {"confidence_label": "strong", "entry_quality": "ideal", "target1_type": "structure_based", "realized_pnl_pct": -1.0},
        {"confidence_label": "acceptable", "entry_quality": "late", "target1_type": "risk_multiple", "realized_pnl_pct": 0.8},
    ]

    summary = _decision_summary(records)

    strong_row = next(row for row in summary["by_confidence_label"] if row["label"] == "strong")
    target_row = next(row for row in summary["by_target1_type"] if row["label"] == "structure_based")
    assert strong_row["samples"] == 2
    assert target_row["samples"] == 2
    assert target_row["win_rate"] == 50.0


def test_build_backtest_decision_applies_confidence_caps_and_target_typing():
    strategy_def = SimpleNamespace(horizon=Horizon.MEDIUM, strategy_type=StrategyType.RSI_RESET)
    adjusted = SimpleNamespace(
        effective_entry=100.0,
        effective_stop=96.0,
        effective_target1=104.0,
        effective_target2=110.0,
    )
    score = SimpleNamespace(
        total_score=88.0,
        score_breakdown={
            "trend_alignment": 18.0,
            "volume_confirmation": 10.0,
            "setup_quality": 12.0,
            "risk_reward": 8.0,
            "recent_bias": 6.0,
            "market_context": 8.0,
            "historical_strategy_performance": 7.0,
        },
    )
    candidate = BacktestCandidate(
        triggered=True,
        entry=100.0,
        stop=96.0,
        target1=104.0,
        target2=110.0,
        setup_quality=12.0,
        metric_inputs={"setup_quality": 12.0},
        invalidation=["Close below 50 SMA"],
        feature_snapshot={
            "atr": 2.0,
            "target1_type": "structure_based",
            "target1_reason": "Prior swing high.",
            "target2_type": "risk_multiple",
            "target2_reason": "3R continuation target.",
        },
        regime={"trend": "bull", "score": 8.0, "breadth_pct_above_50sma": 55.0},
    )

    decision = _build_backtest_decision(
        strategy_def=strategy_def,
        adjusted=adjusted,
        score=score,
        candidate=candidate,
        latest_market_price=103.0,
    )

    assert decision["confidence_score"] <= 88.0
    assert decision["targets"][0]["type"] == "structure_based"
    assert decision["targets"][1]["type"] == "risk_multiple"
    assert decision["risk_reward_summary"]["target1_r"] == 1.0


def test_management_exit_report_can_exit_on_hard_invalidation_before_stop():
    bars = [
        {"timestamp": "2026-05-01T00:00:00Z", "open": 100.0, "high": 101.0, "low": 98.8, "close": 99.4},
        {"timestamp": "2026-05-02T00:00:00Z", "open": 99.3, "high": 100.2, "low": 98.5, "close": 98.9},
    ]

    report = _management_exit_report(
        bars=__import__("pandas").DataFrame(bars),
        benchmark_bars=None,
        entry=100.0,
        stop=95.0,
        target1=110.0,
        target2=115.0,
        max_hold_bars=10,
        strategy_type=StrategyType.LONG_TERM_TREND_ALIGNMENT,
        timeframe="1d",
        feature_snapshot={"invalidation_level": 99.0, "pullback_reference_value": 98.0},
    )

    assert report is not None
    assert report.exit_reason == EXIT_MANAGEMENT_HARD
    assert report.exit_price == 98.9


def test_management_exit_report_can_exit_on_soft_level_reentry():
    bars = [
        {"timestamp": "2026-05-01T00:00:00Z", "open": 100.0, "high": 101.0, "low": 99.4, "close": 99.8},
        {"timestamp": "2026-05-02T00:00:00Z", "open": 99.7, "high": 100.4, "low": 99.3, "close": 99.6},
        {"timestamp": "2026-05-03T00:00:00Z", "open": 99.5, "high": 99.8, "low": 99.1, "close": 99.2},
    ]

    report = _management_exit_report(
        bars=__import__("pandas").DataFrame(bars),
        benchmark_bars=None,
        entry=100.0,
        stop=95.0,
        target1=110.0,
        target2=115.0,
        max_hold_bars=10,
        strategy_type=StrategyType.WEEKLY_DEMAND_ZONE,
        timeframe="1d",
        feature_snapshot={"invalidation_level": 97.0, "pullback_reference_value": 100.0},
    )

    assert report is not None
    assert report.exit_reason == EXIT_MANAGEMENT_SOFT
    assert report.exit_price == 99.3


def test_management_exit_report_can_clear_soft_stop_after_reclaim():
    bars = [
        {"timestamp": "2026-05-01T00:00:00Z", "open": 100.0, "high": 101.0, "low": 99.4, "close": 99.8},
        {"timestamp": "2026-05-02T00:00:00Z", "open": 99.7, "high": 100.4, "low": 99.3, "close": 99.6},
        {"timestamp": "2026-05-03T00:00:00Z", "open": 100.1, "high": 101.2, "low": 99.7, "close": 100.4},
    ]

    report = _management_exit_report(
        bars=__import__("pandas").DataFrame(bars),
        benchmark_bars=None,
        entry=100.0,
        stop=95.0,
        target1=110.0,
        target2=115.0,
        max_hold_bars=10,
        strategy_type=StrategyType.WEEKLY_DEMAND_ZONE,
        timeframe="1d",
        feature_snapshot={"invalidation_level": 97.0, "pullback_reference_value": 100.0},
    )

    assert report is not None
    assert report.exit_reason == "open"


def test_management_exit_report_can_lock_profit_near_target_before_full_hit():
    bars = [
        {"timestamp": "2026-05-01T00:00:00Z", "open": 106.8, "high": 108.2, "low": 106.0, "close": 107.0},
        {"timestamp": "2026-05-02T00:00:00Z", "open": 106.7, "high": 107.1, "low": 105.8, "close": 106.1},
    ]

    report = _management_exit_report(
        bars=__import__("pandas").DataFrame(bars),
        benchmark_bars=None,
        entry=100.0,
        stop=95.0,
        target1=110.0,
        target2=115.0,
        max_hold_bars=10,
        strategy_type=StrategyType.EMA_TREND_CONTINUATION,
        timeframe="1d",
        feature_snapshot={"invalidation_level": 94.0, "pullback_reference_value": 99.0},
    )

    assert report is not None
    assert report.exit_reason == EXIT_MANAGEMENT_SOFT
    assert report.exit_price == 106.0


def test_management_exit_report_can_use_strategy_directive_without_soft_threshold():
    bars = [
        {"timestamp": "2026-05-01T00:00:00Z", "open": 101.0, "high": 101.6, "low": 100.8, "close": 101.3, "ema_20": 100.4, "atr_14": 1.2},
        {"timestamp": "2026-05-02T00:00:00Z", "open": 101.1, "high": 101.4, "low": 100.2, "close": 100.6, "ema_20": 100.5, "atr_14": 1.2},
        {"timestamp": "2026-05-03T00:00:00Z", "open": 100.5, "high": 100.9, "low": 100.0, "close": 100.2, "ema_20": 100.6, "atr_14": 1.2},
    ]

    report = _management_exit_report(
        bars=__import__("pandas").DataFrame(bars),
        benchmark_bars=None,
        entry=100.0,
        stop=95.0,
        target1=110.0,
        target2=115.0,
        max_hold_bars=10,
        strategy_type=StrategyType.EMA_TREND_CONTINUATION,
        timeframe="1d",
        feature_snapshot={"invalidation_level": 94.0},
    )

    assert report is not None
    assert report.exit_reason == EXIT_MANAGEMENT_SOFT
    assert report.exit_price == 100.2


def test_false_trigger_summary_counts_management_and_early_failures():
    summary = _false_trigger_summary(
        [
            {"exit_reason": EXIT_MANAGEMENT_HARD, "held_bars": 2},
            {"exit_reason": "stop", "held_bars": 3},
            {"exit_reason": "target1", "held_bars": 4},
            {"exit_reason": "ambiguous", "held_bars": 1},
        ]
    )

    assert summary["samples"] == 4
    assert summary["management_exit_rate"] == 25.0
    assert summary["early_failure_rate"] == 75.0


def test_confidence_cap_impact_splits_capped_and_uncapped_samples():
    summary = _confidence_cap_impact(
        [
            {"was_confidence_capped": True, "realized_pnl_pct": -1.2, "confidence_delta": 12.0},
            {"was_confidence_capped": True, "realized_pnl_pct": 0.4, "confidence_delta": 8.0},
            {"was_confidence_capped": False, "realized_pnl_pct": 1.1, "confidence_delta": 0.0},
        ]
    )

    assert summary["samples"] == 3
    assert summary["capped_rate"] == 66.67
    assert summary["capped"]["samples"] == 2
    assert summary["uncapped"]["samples"] == 1


def test_regime_summary_groups_returns_by_trend():
    summary = _regime_summary(
        [
            {"regime_trend": "bull", "regime_score": 8.0, "realized_pnl_pct": 2.0},
            {"regime_trend": "bull", "regime_score": 7.0, "realized_pnl_pct": -1.0},
            {"regime_trend": "neutral", "regime_score": 5.0, "realized_pnl_pct": 0.5},
        ]
    )

    bull = next(row for row in summary if row["label"] == "bull")
    neutral = next(row for row in summary if row["label"] == "neutral")
    assert bull["samples"] == 2
    assert bull["average_regime_score"] == 7.5
    assert neutral["samples"] == 1


def test_evaluate_at_index_only_passes_history_up_to_trigger_bar():
    impl = _RecordingStrategy()
    bars = pd.DataFrame(
        [
            {"timestamp": "2026-05-01T00:00:00Z", "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5},
            {"timestamp": "2026-05-02T00:00:00Z", "open": 101.0, "high": 102.0, "low": 100.0, "close": 101.5},
            {"timestamp": "2026-05-03T00:00:00Z", "open": 102.0, "high": 103.0, "low": 101.0, "close": 102.5},
            {"timestamp": "2026-05-04T00:00:00Z", "open": 103.0, "high": 104.0, "low": 102.0, "close": 103.5},
        ]
    )
    indicators = pd.DataFrame(
        [
            {"timestamp": row["timestamp"], "close": row["close"], "sma_50": row["close"] - 1, "sma_200": row["close"] - 2}
            for _, row in bars.iterrows()
        ]
    )
    benchmark_frames = {"SPY": bars.copy(), "QQQ": bars.copy()}
    benchmark_indicators = {"SPY": indicators.copy(), "QQQ": indicators.copy()}

    result = _evaluate_at_index(
        impl,
        "1d",
        bars,
        indicators,
        benchmark_frames,
        benchmark_indicators,
        2,
        {
            "symbol": "TEST",
            "horizon": Horizon.MEDIUM,
            "market_score": 6,
            "strategy_hit_rate_score": 5,
            "sample_size": 30,
            "data_age_minutes": 5,
            "latest_market_price": 102.5,
        },
    )

    assert result is None
    assert impl.last_ctx is not None
    assert len(impl.last_ctx.bars["1d"]) == 3
    assert float(impl.last_ctx.bars["1d"].iloc[-1]["close"]) == 102.5
    assert len(impl.last_ctx.benchmark_frames["SPY"]) == 3
    assert len(impl.last_ctx.benchmark_frames["QQQ"]) == 3


def test_confidence_caps_do_not_change_exit_path_geometry():
    strategy_def = SimpleNamespace(horizon=Horizon.LONG, strategy_type=StrategyType.LONG_TERM_TREND_ALIGNMENT)
    adjusted = SimpleNamespace(
        effective_entry=100.0,
        effective_stop=95.0,
        effective_target1=110.0,
        effective_target2=115.0,
    )
    candidate = BacktestCandidate(
        triggered=True,
        entry=100.0,
        stop=95.0,
        target1=110.0,
        target2=115.0,
        setup_quality=12.0,
        metric_inputs={"setup_quality": 12.0},
        invalidation=["Close below 50 SMA by 1 ATR"],
        feature_snapshot={"atr": 2.0, "avg_dollar_volume": 80_000_000},
        regime={"trend": "neutral", "score": 5.0, "breadth_pct_above_50sma": 45.0},
    )
    conservative_score = SimpleNamespace(
        total_score=82.0,
        score_breakdown={
            "trend_alignment": 18.0,
            "volume_confirmation": 11.0,
            "setup_quality": 12.0,
            "risk_reward": 8.0,
            "recent_bias": 6.0,
            "market_context": 5.0,
            "historical_strategy_performance": 4.0,
        },
    )
    aggressive_score = SimpleNamespace(
        total_score=82.0,
        score_breakdown={
            "trend_alignment": 18.0,
            "volume_confirmation": 11.0,
            "setup_quality": 12.0,
            "risk_reward": 8.0,
            "recent_bias": 6.0,
            "market_context": 8.0,
            "historical_strategy_performance": 4.0,
        },
    )

    capped = _build_backtest_decision(
        strategy_def=strategy_def,
        adjusted=adjusted,
        score=conservative_score,
        candidate=candidate,
        latest_market_price=103.2,
    )
    uncapped = _build_backtest_decision(
        strategy_def=strategy_def,
        adjusted=adjusted,
        score=aggressive_score,
        candidate=BacktestCandidate(
            triggered=True,
            entry=candidate.entry,
            stop=candidate.stop,
            target1=candidate.target1,
            target2=candidate.target2,
            setup_quality=candidate.setup_quality,
            metric_inputs=candidate.metric_inputs,
            invalidation=candidate.invalidation,
            feature_snapshot=candidate.feature_snapshot,
            regime={"trend": "bull", "score": 8.0, "breadth_pct_above_50sma": 62.0},
        ),
        latest_market_price=100.2,
    )

    assert capped["confidence_score"] < uncapped["confidence_score"]
    assert capped["targets"] == uncapped["targets"]
    assert capped["risk_reward_summary"] == uncapped["risk_reward_summary"]

    bars = pd.DataFrame(
        [
            {"timestamp": "2026-05-01T00:00:00Z", "open": 100.0, "high": 101.0, "low": 98.8, "close": 99.4},
            {"timestamp": "2026-05-02T00:00:00Z", "open": 99.3, "high": 100.2, "low": 98.5, "close": 98.9},
        ]
    )
    report = _management_exit_report(
        bars=bars,
        benchmark_bars=None,
        entry=adjusted.effective_entry,
        stop=adjusted.effective_stop,
        target1=adjusted.effective_target1,
        target2=adjusted.effective_target2,
        max_hold_bars=10,
        strategy_type=StrategyType.LONG_TERM_TREND_ALIGNMENT,
        timeframe="1d",
        feature_snapshot={"invalidation_level": 99.0, "pullback_reference_value": 98.0},
    )

    assert report is not None
    assert report.exit_reason == EXIT_MANAGEMENT_HARD


def test_management_exit_report_can_exit_playbit_runner_on_bearish_state():
    bars = [
        {
            "timestamp": "2026-05-01T00:00:00Z",
            "open": 141.0,
            "high": 143.0,
            "low": 140.5,
            "close": 142.4,
            "playbit_state": "bullish",
            "playbit_ema_top": 140.0,
            "playbit_ema_bot": 136.0,
            "atr_14": 2.0,
        },
        {
            "timestamp": "2026-05-02T00:00:00Z",
            "open": 138.0,
            "high": 138.8,
            "low": 135.8,
            "close": 135.9,
            "playbit_state": "bearish",
            "playbit_ema_top": 139.4,
            "playbit_ema_bot": 136.2,
            "atr_14": 2.0,
        },
    ]

    report = _management_exit_report(
        bars=pd.DataFrame(bars),
        benchmark_bars=None,
        entry=130.0,
        stop=124.0,
        target1=150.0,
        target2=158.0,
        max_hold_bars=20,
        strategy_type=StrategyType.PLAYBIT_EMA_LONG_SWING,
        timeframe="1d",
        feature_snapshot={"ema_top": 140.0, "ema_bot": 136.0, "invalidation_level": 136.0, "pullback_reference_value": 140.0},
    )

    assert report is not None
    assert report.exit_reason == EXIT_MANAGEMENT_HARD
    assert report.exit_price == 135.9


def test_management_exit_report_can_tighten_playbit_stop_after_two_neutral_closes():
    bars = [
        {
            "timestamp": "2026-05-01T00:00:00Z",
            "open": 142.0,
            "high": 143.2,
            "low": 141.4,
            "close": 142.6,
            "playbit_state": "bullish",
            "playbit_ema_top": 140.2,
            "playbit_ema_bot": 136.1,
            "atr_14": 2.0,
        },
        {
            "timestamp": "2026-05-02T00:00:00Z",
            "open": 139.6,
            "high": 140.2,
            "low": 138.8,
            "close": 139.1,
            "playbit_state": "neutral",
            "playbit_ema_top": 140.0,
            "playbit_ema_bot": 136.3,
            "atr_14": 2.0,
        },
        {
            "timestamp": "2026-05-03T00:00:00Z",
            "open": 139.0,
            "high": 139.4,
            "low": 138.3,
            "close": 138.8,
            "playbit_state": "neutral",
            "playbit_ema_top": 139.8,
            "playbit_ema_bot": 136.4,
            "atr_14": 2.0,
        },
        {
            "timestamp": "2026-05-04T00:00:00Z",
            "open": 138.6,
            "high": 138.9,
            "low": 138.0,
            "close": 138.2,
            "playbit_state": "neutral",
            "playbit_ema_top": 139.6,
            "playbit_ema_bot": 136.5,
            "atr_14": 2.0,
        },
    ]

    report = _management_exit_report(
        bars=pd.DataFrame(bars),
        benchmark_bars=None,
        entry=130.0,
        stop=124.0,
        target1=150.0,
        target2=158.0,
        max_hold_bars=20,
        strategy_type=StrategyType.PLAYBIT_EMA_LONG_SWING,
        timeframe="1d",
        feature_snapshot={"ema_top": 140.0, "ema_bot": 136.0, "invalidation_level": 136.0, "pullback_reference_value": 140.0},
    )

    assert report is not None
    assert report.exit_reason == EXIT_MANAGEMENT_SOFT
    assert report.exit_price == 138.8
