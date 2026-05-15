from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pandas as pd

from app.models.enums import StrategyType
from app.services.signal_refresh import _monitoring_diagnostics


def _m1_signal(target_1: float = 120.0):
    return SimpleNamespace(
        timeframe="1d",
        target_1=target_1,
        strategy=SimpleNamespace(strategy_type=StrategyType.EMA_TREND_CONTINUATION),
    )


def _orb_signal(target_1: float = 110.0, or_high: float = 101.0, or_low: float = 99.5):
    return SimpleNamespace(
        timeframe="5m",
        target_1=target_1,
        strategy=SimpleNamespace(strategy_type=StrategyType.OPENING_RANGE_BREAKOUT),
        features=SimpleNamespace(feature_snapshot_json={"or_high": or_high, "or_low": or_low}),
    )


def _vwap_signal(target_1: float = 105.0, vwap: float = 100.0, reclaim_low: float = 99.2):
    return SimpleNamespace(
        timeframe="5m",
        target_1=target_1,
        strategy=SimpleNamespace(strategy_type=StrategyType.VWAP_RECLAIM),
        features=SimpleNamespace(feature_snapshot_json={"vwap": vwap, "reclaim_low": reclaim_low}),
    )


def _l2_signal(target_1: float = 130.0, sma_50: float = 120.0):
    return SimpleNamespace(
        timeframe="1d",
        target_1=target_1,
        strategy=SimpleNamespace(strategy_type=StrategyType.RELATIVE_STRENGTH_PULLBACK),
        features=SimpleNamespace(feature_snapshot_json={"sma_50": sma_50}),
    )


def _m6_signal(target_1: float = 112.0, zone_high: float = 102.0, zone_low: float = 100.0):
    return SimpleNamespace(
        timeframe="1d",
        target_1=target_1,
        strategy=SimpleNamespace(strategy_type=StrategyType.DAILY_DEMAND_ZONE),
        features=SimpleNamespace(feature_snapshot_json={"zone_high": zone_high, "zone_low": zone_low}),
    )


def _s5_signal(target_1: float = 104.0, pdl: float = 100.0, vwap: float = 101.2):
    return SimpleNamespace(
        timeframe="5m",
        target_1=target_1,
        strategy=SimpleNamespace(strategy_type=StrategyType.PRIOR_DAY_LEVEL_REACTION),
        features=SimpleNamespace(
            feature_snapshot_json={
                "pdl": pdl,
                "vwap": vwap,
                "invalidation_level": pdl,
            }
        ),
    )


def _l1_signal(target_1: float = 230.0, sma_50: float = 200.0, trigger_level: float = 210.0):
    return SimpleNamespace(
        timeframe="1d",
        target_1=target_1,
        strategy=SimpleNamespace(strategy_type=StrategyType.LONG_TERM_TREND_ALIGNMENT),
        features=SimpleNamespace(
            feature_snapshot_json={"sma_50": sma_50, "trigger_level": trigger_level}
        ),
    )


def _l4_signal(target_1: float = 160.0, base_high: float = 140.0, base_mid: float = 132.0, sma_150: float = 129.0):
    return SimpleNamespace(
        timeframe="1d",
        target_1=target_1,
        strategy=SimpleNamespace(strategy_type=StrategyType.STAGE_2_BREAKOUT),
        features=SimpleNamespace(
            feature_snapshot_json={
                "base_high": base_high,
                "base_mid": base_mid,
                "invalidation_level": base_mid,
                "sma_150": sma_150,
            }
        ),
    )


def _m2_signal(target_1: float = 126.0, prior_7_high: float = 118.0, seven_bar_low: float = 112.0):
    return SimpleNamespace(
        timeframe="1d",
        target_1=target_1,
        strategy=SimpleNamespace(strategy_type=StrategyType.VOLATILITY_CONTRACTION_BREAKOUT),
        features=SimpleNamespace(
            feature_snapshot_json={
                "prior_7_high": prior_7_high,
                "seven_bar_low": seven_bar_low,
                "invalidation_level": seven_bar_low,
            }
        ),
    )


def _m3_signal(target_1: float = 138.0, sma_50: float = 120.0, reset_low: float = 122.0):
    return SimpleNamespace(
        timeframe="1d",
        target_1=target_1,
        strategy=SimpleNamespace(strategy_type=StrategyType.RSI_RESET),
        features=SimpleNamespace(
            feature_snapshot_json={"sma_50": sma_50, "reset_low": reset_low, "invalidation_level": sma_50}
        ),
    )


def _m4_signal(
    target_1: float = 155.0,
    flag_high: float = 142.0,
    flag_low: float = 136.0,
    pole_38_2: float = 135.0,
):
    return SimpleNamespace(
        timeframe="1d",
        target_1=target_1,
        strategy=SimpleNamespace(strategy_type=StrategyType.DAILY_BULL_FLAG),
        features=SimpleNamespace(
            feature_snapshot_json={
                "flag_high": flag_high,
                "flag_low": flag_low,
                "pole_38_2": pole_38_2,
                "invalidation_level": min(flag_low, pole_38_2),
            }
        ),
    )


def _l3_signal(target_1: float = 168.0, sma_200: float = 150.0, midpoint_3: float = 158.0):
    return SimpleNamespace(
        timeframe="1d",
        target_1=target_1,
        strategy=SimpleNamespace(strategy_type=StrategyType.MAJOR_SUPPORT_RETEST),
        features=SimpleNamespace(
            feature_snapshot_json={
                "sma_200": sma_200,
                "midpoint_3": midpoint_3,
                "invalidation_level": sma_200 - 2.0,
            }
        ),
    )


def _l6_signal(target_1: float = 212.0, zone_high: float = 202.0, zone_low: float = 198.0):
    return SimpleNamespace(
        timeframe="1d",
        target_1=target_1,
        strategy=SimpleNamespace(strategy_type=StrategyType.WEEKLY_DEMAND_ZONE),
        features=SimpleNamespace(
            feature_snapshot_json={
                "zone_high": zone_high,
                "zone_low": zone_low,
                "invalidation_level": zone_low,
            }
        ),
    )


def _playbit_signal(target_1: float = 150.0, ema_top: float = 140.0, ema_bot: float = 136.0):
    return SimpleNamespace(
        timeframe="1d",
        target_1=target_1,
        strategy=SimpleNamespace(strategy_type=StrategyType.PLAYBIT_EMA_LONG_SWING),
        features=SimpleNamespace(
            feature_snapshot_json={
                "ema_top": ema_top,
                "ema_bot": ema_bot,
                "invalidation_level": ema_bot,
                "pullback_reference_value": ema_top,
            }
        ),
    )


def _ctx_with_rows(rows: list[dict]):
    frame = pd.DataFrame(rows)
    timeframe = "5m" if "vwap" in frame.columns or "ema_20" not in frame.columns else "1d"
    return SimpleNamespace(indicators={timeframe: frame})


def test_m1_monitoring_diagnostics_flags_close_below_ema20_as_invalidation():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    ctx = _ctx_with_rows(
        [
            {"timestamp": now - timedelta(days=2), "close": 110.0, "ema_20": 108.0, "atr_14": 2.0, "low": 108.8},
            {"timestamp": now - timedelta(days=1), "close": 109.2, "ema_20": 108.4, "atr_14": 2.0, "low": 108.9},
            {"timestamp": now, "close": 107.8, "ema_20": 108.6, "atr_14": 2.1, "low": 107.4},
        ]
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _m1_signal(),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is True
    assert any("below the 20 ema" in item.lower() for item in invalidation_evidence)
    assert directive is None
    assert directive_reason is None


def test_m1_monitoring_diagnostics_can_request_partial_profit():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    ctx = _ctx_with_rows(
        [
            {"timestamp": now - timedelta(days=2), "close": 110.0, "ema_20": 106.0, "atr_14": 2.0, "low": 108.8},
            {"timestamp": now - timedelta(days=1), "close": 114.0, "ema_20": 106.8, "atr_14": 2.1, "low": 112.9},
            {"timestamp": now, "close": 117.0, "ema_20": 107.6, "atr_14": 2.1, "low": 116.4},
        ]
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _m1_signal(target_1=120.0),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is False
    assert invalidation_evidence == []
    assert directive == "take_partial"
    assert directive_reason is not None
    assert "target 1" in directive_reason.lower()


def test_orb_monitoring_diagnostics_flags_failed_breakout():
    now = datetime(2026, 5, 8, 15, 0, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "5m": pd.DataFrame(
                [
                    {"timestamp": now - timedelta(minutes=10), "close": 102.1, "atr_14": 0.8, "low": 101.6},
                    {"timestamp": now - timedelta(minutes=5), "close": 101.4, "atr_14": 0.8, "low": 101.1},
                    {"timestamp": now, "close": 100.7, "atr_14": 0.8, "low": 100.6},
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _orb_signal(or_high=101.0, or_low=99.5),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[], features={}),
    )

    assert hard_invalidated is True
    assert any("failed back below the opening-range high" in item.lower() for item in invalidation_evidence)
    assert directive is None
    assert directive_reason is None


def test_orb_monitoring_diagnostics_can_request_tighter_stop_near_or_high():
    now = datetime(2026, 5, 8, 15, 0, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "5m": pd.DataFrame(
                [
                    {"timestamp": now - timedelta(minutes=10), "close": 101.9, "atr_14": 0.8, "low": 101.5},
                    {"timestamp": now - timedelta(minutes=5), "close": 101.7, "atr_14": 0.8, "low": 101.4},
                    {"timestamp": now, "close": 101.1, "atr_14": 0.8, "low": 101.0},
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _orb_signal(or_high=101.0, or_low=99.5),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[], features={}),
    )

    assert hard_invalidated is False
    assert invalidation_evidence == []
    assert directive == "tighten_stop"
    assert directive_reason is not None
    assert "or-high pivot" in directive_reason.lower()


def test_vwap_monitoring_diagnostics_flags_two_closes_below_vwap():
    now = datetime(2026, 5, 8, 15, 0, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "5m": pd.DataFrame(
                [
                    {"timestamp": now - timedelta(minutes=10), "close": 100.4, "atr_14": 0.7, "low": 100.0},
                    {"timestamp": now - timedelta(minutes=5), "close": 99.7, "atr_14": 0.7, "low": 99.5},
                    {"timestamp": now, "close": 99.6, "atr_14": 0.7, "low": 99.4},
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _vwap_signal(vwap=100.0, reclaim_low=99.2),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[], features={}),
    )

    assert hard_invalidated is True
    assert any("two consecutive 5m closes" in item.lower() for item in invalidation_evidence)
    assert directive is None
    assert directive_reason is None


def test_vwap_monitoring_diagnostics_can_request_tighter_stop_near_vwap():
    now = datetime(2026, 5, 8, 15, 0, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "5m": pd.DataFrame(
                [
                    {"timestamp": now - timedelta(minutes=10), "close": 101.0, "atr_14": 0.8, "low": 100.7},
                    {"timestamp": now - timedelta(minutes=5), "close": 100.8, "atr_14": 0.8, "low": 100.5},
                    {"timestamp": now, "close": 100.1, "atr_14": 0.8, "low": 99.9},
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _vwap_signal(vwap=100.0, reclaim_low=99.2),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[], features={}),
    )

    assert hard_invalidated is False
    assert invalidation_evidence == []
    assert directive == "tighten_stop"
    assert directive_reason is not None
    assert "vwap support" in directive_reason.lower()


def test_l2_monitoring_diagnostics_flags_close_below_50sma():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    primary = pd.DataFrame(
        [
            {"timestamp": now - timedelta(days=2), "close": 122.4, "sma_50": 120.1, "atr_14": 2.1, "low": 121.6},
            {"timestamp": now - timedelta(days=1), "close": 121.6, "sma_50": 120.0, "atr_14": 2.1, "low": 120.9},
            {"timestamp": now, "close": 119.6, "sma_50": 120.0, "atr_14": 2.2, "low": 119.2},
        ]
    )
    bench = pd.DataFrame(
        [
            {"close": 500 + i} for i in range(40)
        ]
    )
    ctx = SimpleNamespace(indicators={"1d": primary}, benchmark_indicators=bench)

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _l2_signal(sma_50=120.0),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is True
    assert any("below the 50 sma" in item.lower() for item in invalidation_evidence)
    assert directive is None
    assert directive_reason is None


def test_l2_monitoring_diagnostics_can_request_partial_profit():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    primary = pd.DataFrame(
        [
            {"timestamp": now - timedelta(days=2), "close": 123.5, "sma_50": 120.2, "atr_14": 2.0, "low": 122.8},
            {"timestamp": now - timedelta(days=1), "close": 125.8, "sma_50": 120.3, "atr_14": 2.0, "low": 125.0},
            {"timestamp": now, "close": 126.4, "sma_50": 120.5, "atr_14": 2.0, "low": 125.8},
        ]
    )
    bench = pd.DataFrame([{"close": 500 + i} for i in range(40)])
    ctx = SimpleNamespace(indicators={"1d": primary}, benchmark_indicators=bench)

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _l2_signal(target_1=130.0, sma_50=120.0),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is False
    assert invalidation_evidence == []
    assert directive == "take_partial"
    assert directive_reason is not None


def test_m6_monitoring_diagnostics_flags_two_closes_back_inside_zone():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "1d": pd.DataFrame(
                [
                    {"timestamp": now - timedelta(days=2), "close": 103.1, "atr_14": 1.8, "low": 102.4},
                    {"timestamp": now - timedelta(days=1), "close": 101.7, "atr_14": 1.8, "low": 101.3},
                    {"timestamp": now, "close": 101.5, "atr_14": 1.8, "low": 101.0},
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _m6_signal(zone_high=102.0, zone_low=100.0),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is True
    assert any("back inside the demand zone" in item.lower() for item in invalidation_evidence)
    assert directive is None
    assert directive_reason is None


def test_m6_monitoring_diagnostics_can_request_tighter_stop_near_zone_top():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "1d": pd.DataFrame(
                [
                    {"timestamp": now - timedelta(days=2), "close": 104.1, "atr_14": 1.6, "low": 103.6},
                    {"timestamp": now - timedelta(days=1), "close": 103.2, "atr_14": 1.6, "low": 102.7},
                    {"timestamp": now, "close": 102.3, "atr_14": 1.6, "low": 101.9},
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _m6_signal(zone_high=102.0, zone_low=100.0),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is False
    assert invalidation_evidence == []
    assert directive == "tighten_stop"
    assert directive_reason is not None
    assert "demand-zone top" in directive_reason.lower()


def test_s5_monitoring_diagnostics_flags_loss_of_prior_day_low():
    now = datetime(2026, 5, 8, 15, 0, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "5m": pd.DataFrame(
                [
                    {"timestamp": now - timedelta(minutes=10), "close": 100.9, "atr_14": 0.8, "low": 100.5, "vwap": 101.2},
                    {"timestamp": now - timedelta(minutes=5), "close": 100.4, "atr_14": 0.8, "low": 100.1, "vwap": 101.2},
                    {"timestamp": now, "close": 99.8, "atr_14": 0.8, "low": 99.7, "vwap": 101.2},
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _s5_signal(pdl=100.0, vwap=101.2),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[], features={}),
    )

    assert hard_invalidated is True
    assert any("prior-day low reclaim" in item.lower() for item in invalidation_evidence)
    assert directive is None
    assert directive_reason is None


def test_s5_monitoring_diagnostics_can_request_tighter_stop_below_vwap():
    now = datetime(2026, 5, 8, 15, 0, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "5m": pd.DataFrame(
                [
                    {"timestamp": now - timedelta(minutes=10), "close": 102.0, "atr_14": 0.8, "low": 101.4, "vwap": 101.5},
                    {"timestamp": now - timedelta(minutes=5), "close": 101.7, "atr_14": 0.8, "low": 101.3, "vwap": 101.5},
                    {"timestamp": now, "close": 101.1, "atr_14": 0.8, "low": 100.9, "vwap": 101.5},
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _s5_signal(target_1=105.5, pdl=100.0, vwap=101.5),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[], features={}),
    )

    assert hard_invalidated is False
    assert invalidation_evidence == []
    assert directive == "tighten_stop"
    assert directive_reason is not None
    assert "below vwap" in directive_reason.lower()


def test_l1_monitoring_diagnostics_flags_close_below_hard_invalidation():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    primary = pd.DataFrame(
        [
            {"timestamp": now - timedelta(days=2), "close": 206.0, "sma_50": 200.5, "atr_14": 2.0, "low": 205.1},
            {"timestamp": now - timedelta(days=1), "close": 200.1, "sma_50": 200.2, "atr_14": 2.0, "low": 199.7},
            {"timestamp": now, "close": 197.8, "sma_50": 200.0, "atr_14": 2.0, "low": 197.2},
        ]
    )
    bench = pd.DataFrame([{"close": 500 + i} for i in range(40)])
    ctx = SimpleNamespace(indicators={"1d": primary}, benchmark_indicators=bench)

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _l1_signal(sma_50=200.0, trigger_level=210.0),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is True
    assert any("50 sma invalidation threshold" in item.lower() for item in invalidation_evidence)
    assert directive is None
    assert directive_reason is None


def test_l1_monitoring_diagnostics_can_request_tighter_stop_when_breakout_fails():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    primary = pd.DataFrame(
        [
            {"timestamp": now - timedelta(days=2), "close": 214.0, "sma_50": 200.0, "atr_14": 3.0, "low": 213.2},
            {"timestamp": now - timedelta(days=1), "close": 212.4, "sma_50": 200.4, "atr_14": 3.0, "low": 211.7},
            {"timestamp": now, "close": 209.3, "sma_50": 200.8, "atr_14": 3.0, "low": 208.8},
        ]
    )
    bench = pd.DataFrame([{"close": 500 + i} for i in range(40)])
    ctx = SimpleNamespace(indicators={"1d": primary}, benchmark_indicators=bench)

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _l1_signal(target_1=230.0, sma_50=200.8, trigger_level=210.0),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is False
    assert invalidation_evidence == []
    assert directive == "tighten_stop"
    assert directive_reason is not None
    assert "original breakout trigger" in directive_reason.lower()


def test_l4_monitoring_diagnostics_flags_close_below_base_mid():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "1d": pd.DataFrame(
                [
                    {"timestamp": now - timedelta(days=2), "close": 138.4, "atr_14": 2.4, "low": 137.8},
                    {"timestamp": now - timedelta(days=1), "close": 134.1, "atr_14": 2.4, "low": 133.5},
                    {"timestamp": now, "close": 131.6, "atr_14": 2.4, "low": 131.0},
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _l4_signal(base_high=140.0, base_mid=132.0, sma_150=129.0),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is True
    assert any("base midpoint invalidation" in item.lower() for item in invalidation_evidence)
    assert directive is None
    assert directive_reason is None


def test_l4_monitoring_diagnostics_can_request_tighter_stop_when_losing_breakout_pivot():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "1d": pd.DataFrame(
                [
                    {"timestamp": now - timedelta(days=2), "close": 143.8, "atr_14": 2.6, "low": 143.1},
                    {"timestamp": now - timedelta(days=1), "close": 141.7, "atr_14": 2.6, "low": 141.1},
                    {"timestamp": now, "close": 139.4, "atr_14": 2.6, "low": 138.9},
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _l4_signal(base_high=140.0, base_mid=132.0, sma_150=129.0),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is False
    assert invalidation_evidence == []
    assert directive == "tighten_stop"
    assert directive_reason is not None
    assert "breakout pivot" in directive_reason.lower()


def test_m2_monitoring_diagnostics_flags_break_of_seven_bar_support():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "1d": pd.DataFrame(
                [
                    {"timestamp": now - timedelta(days=2), "close": 116.8, "atr_14": 2.0, "low": 115.9},
                    {"timestamp": now - timedelta(days=1), "close": 114.3, "atr_14": 2.0, "low": 113.4},
                    {"timestamp": now, "close": 111.4, "atr_14": 2.0, "low": 110.8},
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _m2_signal(prior_7_high=118.0, seven_bar_low=112.0),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is True
    assert any("7-bar support low" in item.lower() for item in invalidation_evidence)
    assert directive is None
    assert directive_reason is None


def test_m2_monitoring_diagnostics_can_request_tighter_stop_inside_breakout_range():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "1d": pd.DataFrame(
                [
                    {"timestamp": now - timedelta(days=2), "close": 120.6, "atr_14": 2.0, "low": 119.7},
                    {"timestamp": now - timedelta(days=1), "close": 119.8, "atr_14": 2.0, "low": 119.1},
                    {"timestamp": now, "close": 117.6, "atr_14": 2.0, "low": 116.9},
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _m2_signal(target_1=126.0, prior_7_high=118.0, seven_bar_low=112.0),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is False
    assert invalidation_evidence == []
    assert directive == "tighten_stop"
    assert directive_reason is not None
    assert "inside the breakout range" in directive_reason.lower()


def test_m3_monitoring_diagnostics_flags_close_below_50sma():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "1d": pd.DataFrame(
                [
                    {"timestamp": now - timedelta(days=2), "close": 124.6, "atr_14": 1.8, "low": 123.9, "rsi_14": 57.0},
                    {"timestamp": now - timedelta(days=1), "close": 121.2, "atr_14": 1.8, "low": 120.6, "rsi_14": 51.0},
                    {"timestamp": now, "close": 118.8, "atr_14": 1.8, "low": 118.0, "rsi_14": 46.0},
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _m3_signal(sma_50=120.0, reset_low=122.0),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is True
    assert any("50 sma trend floor" in item.lower() for item in invalidation_evidence)
    assert directive is None
    assert directive_reason is None


def test_m3_monitoring_diagnostics_can_request_tighter_stop_on_rsi_failure():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "1d": pd.DataFrame(
                [
                    {"timestamp": now - timedelta(days=2), "close": 127.0, "atr_14": 1.9, "low": 126.4, "rsi_14": 58.0},
                    {"timestamp": now - timedelta(days=1), "close": 125.4, "atr_14": 1.9, "low": 124.9, "rsi_14": 52.0},
                    {"timestamp": now, "close": 124.1, "atr_14": 1.9, "low": 123.7, "rsi_14": 48.0},
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _m3_signal(target_1=138.0, sma_50=120.0, reset_low=122.0),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is False
    assert invalidation_evidence == []
    assert directive == "tighten_stop"
    assert directive_reason is not None
    assert "rsi cooled back below 50" in directive_reason.lower()


def test_m4_monitoring_diagnostics_flags_break_of_flag_low():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "1d": pd.DataFrame(
                [
                    {"timestamp": now - timedelta(days=2), "close": 141.1, "atr_14": 2.2, "low": 140.4},
                    {"timestamp": now - timedelta(days=1), "close": 137.2, "atr_14": 2.2, "low": 136.8},
                    {"timestamp": now, "close": 135.4, "atr_14": 2.2, "low": 134.8},
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _m4_signal(flag_high=142.0, flag_low=136.0, pole_38_2=135.0),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is True
    assert any("flag low" in item.lower() for item in invalidation_evidence)
    assert directive is None
    assert directive_reason is None


def test_m4_monitoring_diagnostics_can_request_tighter_stop_below_breakout_pivot():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "1d": pd.DataFrame(
                [
                    {"timestamp": now - timedelta(days=2), "close": 145.4, "atr_14": 2.0, "low": 144.7},
                    {"timestamp": now - timedelta(days=1), "close": 143.5, "atr_14": 2.0, "low": 142.9},
                    {"timestamp": now, "close": 141.2, "atr_14": 2.0, "low": 140.6},
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _m4_signal(target_1=155.0, flag_high=142.0, flag_low=136.0, pole_38_2=135.0),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is False
    assert invalidation_evidence == []
    assert directive == "tighten_stop"
    assert directive_reason is not None
    assert "flag breakout pivot" in directive_reason.lower()


def test_l3_monitoring_diagnostics_flags_break_of_200sma_invalidation():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "1d": pd.DataFrame(
                [
                    {"timestamp": now - timedelta(days=2), "close": 154.0, "atr_14": 2.0, "low": 153.3},
                    {"timestamp": now - timedelta(days=1), "close": 151.2, "atr_14": 2.0, "low": 150.6},
                    {"timestamp": now, "close": 147.4, "atr_14": 2.0, "low": 146.8},
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _l3_signal(sma_200=150.0, midpoint_3=158.0),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is True
    assert any("200 sma invalidation threshold" in item.lower() for item in invalidation_evidence)
    assert directive is None
    assert directive_reason is None


def test_l3_monitoring_diagnostics_can_request_tighter_stop_below_reversal_midpoint():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "1d": pd.DataFrame(
                [
                    {"timestamp": now - timedelta(days=2), "close": 161.0, "atr_14": 2.0, "low": 160.2},
                    {"timestamp": now - timedelta(days=1), "close": 159.2, "atr_14": 2.0, "low": 158.7},
                    {"timestamp": now, "close": 157.3, "atr_14": 2.0, "low": 156.9},
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _l3_signal(target_1=168.0, sma_200=150.0, midpoint_3=158.0),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is False
    assert invalidation_evidence == []
    assert directive == "tighten_stop"
    assert directive_reason is not None
    assert "reversal trigger midpoint" in directive_reason.lower()


def test_l6_monitoring_diagnostics_flags_two_closes_back_inside_weekly_zone():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "1d": pd.DataFrame(
                [
                    {"timestamp": now - timedelta(days=2), "close": 203.6, "atr_14": 2.1, "low": 202.8},
                    {"timestamp": now - timedelta(days=1), "close": 201.4, "atr_14": 2.1, "low": 200.9},
                    {"timestamp": now, "close": 201.2, "atr_14": 2.1, "low": 200.7},
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _l6_signal(zone_high=202.0, zone_low=198.0),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is True
    assert any("weekly demand zone" in item.lower() for item in invalidation_evidence)
    assert directive is None
    assert directive_reason is None


def test_l6_monitoring_diagnostics_can_request_tighter_stop_below_zone_top():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "1d": pd.DataFrame(
                [
                    {"timestamp": now - timedelta(days=2), "close": 206.0, "atr_14": 2.0, "low": 205.3},
                    {"timestamp": now - timedelta(days=1), "close": 203.8, "atr_14": 2.0, "low": 203.1},
                    {"timestamp": now, "close": 201.5, "atr_14": 2.0, "low": 200.9},
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _l6_signal(target_1=212.0, zone_high=202.0, zone_low=198.0),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is False
    assert invalidation_evidence == []
    assert directive == "tighten_stop"
    assert directive_reason is not None
    assert "weekly zone top" in directive_reason.lower()


def test_playbit_monitoring_diagnostics_flags_bearish_red_state():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "1d": pd.DataFrame(
                [
                    {
                        "timestamp": now - timedelta(days=2),
                        "close": 142.4,
                        "atr_14": 2.0,
                        "low": 141.8,
                        "playbit_state": "bullish",
                        "playbit_ema_top": 140.0,
                        "playbit_ema_bot": 136.0,
                    },
                    {
                        "timestamp": now - timedelta(days=1),
                        "close": 138.2,
                        "atr_14": 2.0,
                        "low": 137.8,
                        "playbit_state": "neutral",
                        "playbit_ema_top": 139.7,
                        "playbit_ema_bot": 136.4,
                    },
                    {
                        "timestamp": now,
                        "close": 135.4,
                        "atr_14": 2.0,
                        "low": 134.9,
                        "playbit_state": "bearish",
                        "playbit_ema_top": 139.4,
                        "playbit_ema_bot": 136.1,
                    },
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _playbit_signal(ema_top=140.0, ema_bot=136.0),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is True
    assert any("turned bearish" in item.lower() for item in invalidation_evidence)
    assert directive is None
    assert directive_reason is None


def test_playbit_monitoring_diagnostics_can_request_tightened_stop_inside_channel():
    now = datetime(2026, 5, 8, tzinfo=UTC)
    ctx = SimpleNamespace(
        indicators={
            "1d": pd.DataFrame(
                [
                    {
                        "timestamp": now - timedelta(days=2),
                        "close": 143.6,
                        "atr_14": 2.0,
                        "low": 143.0,
                        "playbit_state": "bullish",
                        "playbit_ema_top": 140.2,
                        "playbit_ema_bot": 136.1,
                    },
                    {
                        "timestamp": now - timedelta(days=1),
                        "close": 139.2,
                        "atr_14": 2.0,
                        "low": 138.7,
                        "playbit_state": "neutral",
                        "playbit_ema_top": 140.0,
                        "playbit_ema_bot": 136.2,
                    },
                    {
                        "timestamp": now,
                        "close": 138.9,
                        "atr_14": 2.0,
                        "low": 138.4,
                        "playbit_state": "neutral",
                        "playbit_ema_top": 139.8,
                        "playbit_ema_bot": 136.3,
                    },
                ]
            )
        }
    )

    hard_invalidated, _, invalidation_evidence, directive, directive_reason = _monitoring_diagnostics(
        _playbit_signal(ema_top=140.0, ema_bot=136.0),
        ctx,
        SimpleNamespace(triggered=True, reasoning=[]),
    )

    assert hard_invalidated is False
    assert invalidation_evidence == []
    assert directive == "tighten_stop"
    assert directive_reason is not None
    assert "two consecutive neutral playbit closes" in directive_reason.lower()
