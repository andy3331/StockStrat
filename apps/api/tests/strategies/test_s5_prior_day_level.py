"""Tests for S5 - Prior-Day-Level Reaction strategy (V2)."""
from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd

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
from app.services.strategies.s5_prior_day_level import PriorDayLevelStrategy

from .conftest import make_daily_bars, make_intraday_bars, make_scan_context


def _s5_daily_bars() -> pd.DataFrame:
    rows = []
    volumes = []
    price = 100.0
    for _ in range(59):
        rows.append((price, price + 1.3, price - 0.9, price + 0.42))
        volumes.append(1_100_000)
        price += 0.35

    rows.append((119.2, 123.8, 118.6, 122.9))  # prior day anchors PDL/PDH
    volumes.append(1_350_000)
    rows.append((123.1, 124.0, 122.7, 123.6))  # current daily row keeps trend up
    volumes.append(1_250_000)
    return make_daily_bars(
        rows,
        start=datetime(2024, 8, 1, 0, 0, tzinfo=UTC),
        base_volume=1_000_000,
        volume_overrides=volumes,
    )


def _s5_intraday_bars(*, reclaim: bool = True, rel_vol_mult: float = 1.8) -> pd.DataFrame:
    prior_session = make_intraday_bars(
        [(122.4, 122.9, 122.0, 122.5)] * 78,
        start=datetime(2025, 1, 6, 14, 30, tzinfo=UTC),
        base_volume=900_000,
    )

    current_rows = [
        (123.0, 123.2, 122.6, 122.8),
        (122.8, 123.0, 121.2, 121.6),
        (121.6, 121.9, 119.3, 119.6),
        (119.6, 120.1, 118.9, 119.2),
        (119.2, 119.9, 118.8, 118.95),
        (118.95, 119.20, 118.74, 118.88),
        (118.95, 119.95, 118.72, 119.42 if reclaim else 118.54),
    ]
    current_vols = [950_000, 980_000, 1_020_000, 1_040_000, 1_000_000, 980_000, int(1_000_000 * rel_vol_mult)]
    current = make_intraday_bars(
        current_rows,
        start=datetime(2025, 1, 7, 14, 30, tzinfo=UTC),
        base_volume=1_000_000,
        volume_overrides=current_vols,
    )
    return pd.concat([prior_session, current], ignore_index=True)


def _s5_ctx(*, reclaim: bool = True, rel_vol_mult: float = 1.8):
    return make_scan_context(
        bars_by_tf={
            "5m": _s5_intraday_bars(reclaim=reclaim, rel_vol_mult=rel_vol_mult),
            "1d": _s5_daily_bars(),
        }
    )


def test_s5_triggers_on_pdl_reclaim_with_volume():
    result = PriorDayLevelStrategy().evaluate(_s5_ctx(reclaim=True, rel_vol_mult=1.9))

    assert result.triggered is True
    assert result.stop < result.entry
    assert result.target1 > result.entry
    assert result.target2 >= result.target1
    assert result.features["pdl"] > 0
    assert 0 <= result.setup_quality <= 15


def test_s5_skips_when_reclaim_bar_closes_back_under_pdl():
    result = PriorDayLevelStrategy().evaluate(_s5_ctx(reclaim=False, rel_vol_mult=1.9))

    assert result.triggered is False
    assert any("not a reclaim" in reason.detail.lower() for reason in result.reasoning)


def test_s5_metrics_within_documented_ranges():
    ctx = _s5_ctx(reclaim=True, rel_vol_mult=1.9)
    result = PriorDayLevelStrategy().evaluate(ctx)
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
