"""Tests for S6 - Demand Zone Reaction 5m strategy (V2)."""
from __future__ import annotations

from datetime import UTC, datetime

from app.services.features import (
    MAX_HISTORICAL_STRATEGY_PERFORMANCE,
    MAX_MARKET_CONTEXT,
    MAX_RECENT_BIAS,
    MAX_RISK_REWARD,
    MAX_SETUP_QUALITY,
    MAX_TREND_ALIGNMENT,
    MAX_VOLUME_CONFIRMATION,
    compute_all_metrics,
)
from app.services.strategies.s6_demand_zone_5m import DemandZone5mStrategy

from .conftest import make_intraday_bars, make_scan_context, synth_uptrending_daily


def _s6_bars(*, reclaim: bool = True, rel_vol_mult: float = 1.6) -> dict[str, object]:
    start = datetime(2025, 1, 7, 14, 30, tzinfo=UTC)
    base_volume = 1_000_000

    warmup_rows = []
    price = 99.8
    for i in range(32):
        open_ = price
        close = price + (0.03 if i % 2 == 0 else -0.01)
        high = max(open_, close) + 0.16
        low = min(open_, close) - 0.14
        warmup_rows.append((open_, high, low, close))
        price = close + 0.02

    base_rows = [
        (100.12, 100.28, 99.98, 100.10),
        (100.10, 100.24, 99.96, 100.06),
    ]
    erc_row = (100.08, 102.42, 99.94, 102.28)
    travel_rows = [
        (102.32, 102.66, 102.14, 102.54),
        (102.54, 102.84, 102.30, 102.72),
        (102.72, 103.06, 102.48, 102.92),
        (102.92, 103.18, 102.64, 103.04),
    ]
    touch_rows = [
        (102.80, 102.92, 100.34, 101.02),
        (101.02, 101.28, 100.14, 100.44),
    ]
    final_close = 101.08 if reclaim else 100.18
    final_high = 101.18 if reclaim else 100.32
    final_row = (100.36, final_high, 100.08, final_close)

    rows = warmup_rows + base_rows + [erc_row] + travel_rows + touch_rows + [final_row]
    volumes = (
        [base_volume] * len(warmup_rows)
        + [700_000, 680_000]
        + [2_200_000]
        + [1_150_000, 1_100_000, 1_050_000, 1_000_000]
        + [900_000, 950_000]
        + [int(base_volume * rel_vol_mult)]
    )

    intraday = make_intraday_bars(rows, start=start, base_volume=base_volume, volume_overrides=volumes)
    daily = synth_uptrending_daily(n=260, start_price=88.0, drift=0.24)
    return {"5m": intraday, "1d": daily}


def test_s6_triggers_on_fresh_demand_zone_reaction():
    ctx = make_scan_context(bars_by_tf=_s6_bars(reclaim=True, rel_vol_mult=1.7))
    result = DemandZone5mStrategy().evaluate(ctx)

    assert result.triggered is True
    assert result.stop < result.entry
    assert result.target1 > result.entry
    assert result.target2 > result.target1
    assert result.features["times_retested"] == 0
    assert result.features["zone_high"] > result.features["zone_low"]
    assert 0 <= result.setup_quality <= 15


def test_s6_skips_when_reaction_bar_does_not_reclaim_zone_high():
    ctx = make_scan_context(bars_by_tf=_s6_bars(reclaim=False, rel_vol_mult=1.7))
    result = DemandZone5mStrategy().evaluate(ctx)

    assert result.triggered is False
    assert any("zone-high" in reason.detail.lower() for reason in result.reasoning)


def test_s6_metrics_within_documented_ranges():
    ctx = make_scan_context(bars_by_tf=_s6_bars(reclaim=True, rel_vol_mult=1.7))
    result = DemandZone5mStrategy().evaluate(ctx)
    assert result.triggered is True

    metrics = compute_all_metrics(
        ctx,
        setup_quality=result.setup_quality,
        entry=result.entry,
        stop=result.stop,
        target1=result.target1,
        target2=result.target2,
    )

    assert 0 <= metrics["trend_alignment"] <= MAX_TREND_ALIGNMENT
    assert 0 <= metrics["volume_confirmation"] <= MAX_VOLUME_CONFIRMATION
    assert 0 <= metrics["setup_quality"] <= MAX_SETUP_QUALITY
    assert 0 <= metrics["risk_reward"] <= MAX_RISK_REWARD
    assert 0 <= metrics["recent_bias"] <= MAX_RECENT_BIAS
    assert 0 <= metrics["market_context"] <= MAX_MARKET_CONTEXT
    assert 0 <= metrics["historical_strategy_performance"] <= MAX_HISTORICAL_STRATEGY_PERFORMANCE
