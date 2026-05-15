"""Tests for S4 - Bull Flag Continuation 5m strategy (V2)."""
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
from app.services.strategies.s4_bull_flag_5m import BullFlag5mStrategy

from .conftest import make_intraday_bars, make_scan_context, synth_uptrending_daily


def _s4_bars(*, breakout: bool = True, rel_vol_mult: float = 1.8) -> dict[str, object]:
    start = datetime(2025, 1, 7, 14, 30, tzinfo=UTC)
    base_volume = 1_000_000

    warmup_rows = []
    price = 100.0
    for i in range(18):
        open_ = price
        close = price + (0.04 if i % 2 == 0 else -0.02)
        high = max(open_, close) + 0.18
        low = min(open_, close) - 0.16
        warmup_rows.append((open_, high, low, close))
        price = close + 0.03

    pole_rows = [
        (100.70, 101.35, 100.58, 101.18),
        (101.18, 101.92, 101.05, 101.78),
        (101.78, 102.48, 101.64, 102.32),
        (102.32, 103.02, 102.18, 102.86),
    ]
    flag_rows = [
        (102.86, 102.94, 102.54, 102.70),
        (102.70, 102.82, 102.44, 102.60),
        (102.60, 102.74, 102.40, 102.54),
        (102.54, 102.66, 102.38, 102.50),
        (102.50, 102.60, 102.34, 102.44),
        (102.44, 102.56, 102.28, 102.40),
    ]
    trigger_close = 103.12 if breakout else 102.58
    trigger_high = 103.20 if breakout else 102.70
    final_row = (102.56, trigger_high, 102.48, trigger_close)
    rows = warmup_rows + pole_rows + flag_rows + [final_row]

    volumes = (
        [base_volume] * len(warmup_rows)
        + [1_900_000, 2_000_000, 2_050_000, 2_150_000]
        + [750_000, 700_000, 680_000, 650_000, 620_000, 600_000]
        + [int(base_volume * rel_vol_mult)]
    )

    intraday = make_intraday_bars(rows, start=start, base_volume=base_volume, volume_overrides=volumes)
    daily = synth_uptrending_daily(n=260, start_price=90.0, drift=0.22)
    return {"5m": intraday, "1d": daily}


def test_s4_triggers_on_clean_flag_breakout():
    ctx = make_scan_context(bars_by_tf=_s4_bars(breakout=True, rel_vol_mult=1.9))
    result = BullFlag5mStrategy().evaluate(ctx)

    assert result.triggered is True
    assert result.stop < result.entry
    assert result.target1 > result.entry
    assert result.target2 > result.target1
    assert result.features["flag_length"] == 4
    assert 0 <= result.setup_quality <= 15


def test_s4_skips_when_trigger_does_not_break_flag_high():
    ctx = make_scan_context(bars_by_tf=_s4_bars(breakout=False, rel_vol_mult=1.9))
    result = BullFlag5mStrategy().evaluate(ctx)

    assert result.triggered is False
    assert any("flag-high" in reason.detail.lower() for reason in result.reasoning)


def test_s4_metrics_within_documented_ranges():
    ctx = make_scan_context(bars_by_tf=_s4_bars(breakout=True, rel_vol_mult=1.9))
    result = BullFlag5mStrategy().evaluate(ctx)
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
