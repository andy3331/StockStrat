"""Tests for S3 - High Relative Volume Momentum strategy (V2)."""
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
from app.services.strategies.s3_high_rel_volume_momentum import HighRelVolumeMomentumStrategy

from .conftest import make_intraday_bars, make_scan_context, synth_uptrending_daily


def _s3_bars(*, trigger: bool = True, rel_vol_mult: float = 3.0) -> dict[str, object]:
    start = datetime(2025, 1, 7, 14, 30, tzinfo=UTC)
    base_volume = 1_000_000

    warmup_rows = []
    price = 100.0
    for i in range(28):
        open_ = price
        close = price + (0.06 if i % 2 == 0 else -0.03)
        high = max(open_, close) + 0.22
        low = min(open_, close) - 0.20
        warmup_rows.append((open_, high, low, close))
        price = close + 0.05

    setup_rows = [
        (101.52, 101.68, 101.20, 101.32),
        (101.32, 101.74, 101.18, 101.58),
        (101.58, 101.66, 101.30, 101.44),
    ]
    trigger_close = 102.34 if trigger else 101.62
    trigger_rows = setup_rows + [
        (101.46, 102.42, 101.28, trigger_close),
    ]
    rows = warmup_rows + trigger_rows
    volumes = [base_volume] * (len(rows) - 1) + [int(base_volume * rel_vol_mult)]

    intraday = make_intraday_bars(rows, start=start, base_volume=base_volume, volume_overrides=volumes)
    daily = synth_uptrending_daily(n=260, start_price=92.0, drift=0.25)
    return {"5m": intraday, "1d": daily}


def test_s3_triggers_on_high_relative_volume_expansion():
    ctx = make_scan_context(bars_by_tf=_s3_bars(trigger=True, rel_vol_mult=3.2))
    result = HighRelVolumeMomentumStrategy().evaluate(ctx)

    assert result.triggered is True
    assert result.stop < result.entry
    assert result.target1 > result.entry
    assert result.target2 > result.target1
    assert 0 <= result.setup_quality <= 15
    assert result.features["rel_volume"] >= 2.0


def test_s3_skips_when_relative_volume_is_too_low():
    ctx = make_scan_context(bars_by_tf=_s3_bars(trigger=True, rel_vol_mult=1.4))
    result = HighRelVolumeMomentumStrategy().evaluate(ctx)

    assert result.triggered is False
    assert any("rel vol" in reason.detail.lower() for reason in result.reasoning)


def test_s3_metrics_within_documented_ranges():
    ctx = make_scan_context(bars_by_tf=_s3_bars(trigger=True, rel_vol_mult=3.2))
    result = HighRelVolumeMomentumStrategy().evaluate(ctx)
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
