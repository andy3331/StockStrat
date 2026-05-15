from __future__ import annotations

from types import SimpleNamespace
from datetime import UTC, datetime

from app.models.enums import Horizon, SignalStatus, StrategyType
from app.services.serializers import serialize_signal
from app.services.strategy_decision import (
    build_strategy_decision,
    evaluate_confidence_caps,
    infer_entry_quality,
)


def test_confidence_caps_trigger_for_poor_risk_reward_and_chasing():
    caps, effective_cap = evaluate_confidence_caps(
        horizon=Horizon.MEDIUM,
        regime={"trend": "bear", "breadth_pct_above_50sma": 42},
        risk_reward_to_target1=1.1,
        entry_quality="chasing",
        avg_dollar_volume=12_000_000,
        is_too_late=True,
    )

    assert effective_cap == 59
    reasons = [cap["reason"] for cap in caps]
    assert any("bearish market regime" in reason.lower() for reason in reasons)
    assert any("below 1.2r" in reason.lower() for reason in reasons)
    assert any("chasing" in reason.lower() for reason in reasons)
    assert any("liquidity floor" in reason.lower() for reason in reasons)


def test_infer_entry_quality_uses_atr_distance():
    assert infer_entry_quality(entry_price=100, latest_market_price=98, atr=4) == "early"
    assert infer_entry_quality(entry_price=100, latest_market_price=100.3, atr=4) == "ideal"
    assert infer_entry_quality(entry_price=100, latest_market_price=101.2, atr=4) == "acceptable"
    assert infer_entry_quality(entry_price=100, latest_market_price=103.2, atr=4) == "late"
    assert infer_entry_quality(entry_price=100, latest_market_price=105.5, atr=4) == "chasing"


def test_serialize_signal_includes_strategy_decision_payload():
    signal = SimpleNamespace(
        id=101,
        symbol=SimpleNamespace(ticker="AAPL"),
        strategy_id=7,
        strategy=SimpleNamespace(
            name="EMA Trend Continuation",
            strategy_type=StrategyType.EMA_TREND_CONTINUATION,
            parameters_json={},
        ),
        horizon=Horizon.MEDIUM,
        signal_time=datetime(2026, 5, 7, 20, 0, tzinfo=UTC),
        confidence_score=78.4,
        entry_price=100.0,
        stop_price=95.0,
        target_1=110.0,
        target_2=115.0,
        reasoning_json={
            "bullets": ["Trend remains aligned.", "Pullback held the 20 EMA."],
            "meta": {
                "timeframe": "1d",
                "latest_market_price": 103.5,
                "signal_active": True,
                "is_stale": False,
                "regime": {"trend": "neutral", "breadth_pct_above_50sma": 48, "score": 6},
            },
        },
        warnings_json=[],
        invalidation_json=["Close below EMA20", "Time stop after 10 1d bars"],
        status=SignalStatus.OPEN,
        features=SimpleNamespace(
            suggested_position_size_pct=10.0,
            feature_snapshot_json={"atr": 4.0, "avg_dollar_volume": 50_000_000},
        ),
        outcome=None,
        score_breakdown_json={
            "trend_alignment": 20.0,
            "volume_confirmation": 10.0,
            "setup_quality": 12.0,
            "risk_reward": 10.0,
            "recent_bias": 7.0,
            "market_context": 5.0,
            "historical_strategy_performance": 4.0,
        },
        data_source="alpaca",
        timeframe="1d",
    )

    payload = serialize_signal(signal)

    decision = payload["strategy_decision"]
    assert decision["trade_state"] == "active_but_not_addable"
    assert decision["suggested_action"] == "late_do_not_chase"
    assert decision["entry_quality"] == "late"
    assert decision["confidence_score"] == 69
    assert len(decision["targets"]) == 2
    assert decision["risk_reward_summary"]["target1_r"] == 2.0
    assert decision["explanation"]["summary"]


def test_build_strategy_decision_preserves_legacy_confidence():
    signal = SimpleNamespace(
        entry_price=50.0,
        stop_price=47.5,
        target_1=55.0,
        target_2=None,
        confidence_score=82.0,
        horizon=Horizon.LONG,
        status=SignalStatus.OPEN,
        strategy=SimpleNamespace(strategy_type=StrategyType.LONG_TERM_TREND_ALIGNMENT),
    )
    payload = {
        "feature_snapshot": {"atr": 1.5, "avg_dollar_volume": 80_000_000},
        "score_breakdown": {
            "trend_alignment": 18.0,
            "volume_confirmation": 12.0,
            "setup_quality": 11.0,
            "risk_reward": 8.0,
            "recent_bias": 7.0,
            "market_context": 3.0,
            "historical_strategy_performance": 5.0,
        },
        "trade_plan": {},
        "management_state": "healthy",
        "action_state": "actionable",
        "signal_active": True,
        "is_too_late": False,
        "recommended_action": "hold",
        "risk_reward": 1.3,
        "latest_market_price": 51.5,
        "confidence": 82.0,
        "reasoning": ["Trend campaign remains valid."],
        "management_summary": "Setup remains valid.",
        "invalidation_conditions": ["Close below 50 SMA by 1 ATR"],
    }
    signal.reasoning_json = {"meta": {"regime": {"trend": "neutral", "breadth_pct_above_50sma": 45}}}

    decision = build_strategy_decision(signal, payload)

    assert decision["legacy_confidence_score"] == 82.0
    assert decision["confidence_score"] == 69
    assert any(cap["cap"] == 69 for cap in decision["confidence_caps"])


def test_build_strategy_decision_respects_explicit_target_hints():
    signal = SimpleNamespace(
        entry_price=100.0,
        stop_price=95.0,
        target_1=111.0,
        target_2=117.0,
        confidence_score=76.0,
        horizon=Horizon.MEDIUM,
        status=SignalStatus.OPEN,
        strategy=SimpleNamespace(strategy_type=StrategyType.EMA_TREND_CONTINUATION),
        reasoning_json={"meta": {"regime": {"trend": "bull", "breadth_pct_above_50sma": 65}}},
    )
    payload = {
        "feature_snapshot": {
            "atr": 4.0,
            "avg_dollar_volume": 60_000_000,
            "target1_type": "structure_based",
            "target1_reason": "Target 1 is the prior swing high shelf.",
            "target2_type": "r_multiple",
            "target2_reason": "Target 2 is the 3R continuation objective.",
        },
        "score_breakdown": {
            "trend_alignment": 18.0,
            "volume_confirmation": 10.0,
            "setup_quality": 12.0,
            "risk_reward": 9.0,
            "recent_bias": 6.0,
            "market_context": 8.0,
            "historical_strategy_performance": 5.0,
        },
        "management_state": "healthy",
        "action_state": "actionable",
        "signal_active": True,
        "is_too_late": False,
        "recommended_action": "hold",
        "risk_reward": 2.2,
        "latest_market_price": 100.4,
        "confidence": 76.0,
        "reasoning": ["Trend remains aligned."],
        "management_summary": "Setup remains valid.",
        "invalidation_conditions": ["Daily close below 20 EMA"],
    }

    decision = build_strategy_decision(signal, payload)

    assert decision["targets"][0]["type"] == "structure_based"
    assert decision["targets"][0]["reason"] == "Target 1 is the prior swing high shelf."
    assert decision["targets"][1]["type"] == "r_multiple"
    assert decision["targets"][1]["reason"] == "Target 2 is the 3R continuation objective."
