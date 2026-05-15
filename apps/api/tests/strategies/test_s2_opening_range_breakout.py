"""Tests for S2 - Opening Range Breakout strategy (V2)."""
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
from app.services.strategies.s2_opening_range_breakout import OpeningRangeBreakoutStrategy

from .conftest import make_intraday_bars, make_scan_context, synth_uptrending_daily


def _orb_bars(
    *,
    breakout: bool = True,
    prior_session_range: float = 1.4,
    premarket_high: float = 100.8,
    breakout_rel_vol_mult: float = 2.2,
) -> dict[str, pd.DataFrame]:
    prior_session_start = datetime(2025, 1, 6, 14, 30, tzinfo=UTC)
    current_session_start = datetime(2025, 1, 7, 14, 30, tzinfo=UTC)
    premarket_start = datetime(2025, 1, 7, 13, 0, tzinfo=UTC)
    base_volume = 1_000_000

    prior_rows = []
    price = 97.0
    for _ in range(78):
        low = price - prior_session_range / 2
        high = price + prior_session_range / 2
        close = price + 0.05
        prior_rows.append((price, high, low, close))
        price += 0.03
    prior = make_intraday_bars(prior_rows, start=prior_session_start, base_volume=base_volume)

    premarket_rows = [
        (100.10, premarket_high - 0.20, 99.90, 100.00),
        (100.00, premarket_high, 99.95, 100.05),
    ]
    premarket = make_intraday_bars(premarket_rows, start=premarket_start, base_volume=base_volume)

    opening_rows = [
        (100.20, 100.50, 99.90, 100.10),
        (100.10, 100.70, 100.00, 100.35),
        (100.35, 100.80, 100.10, 100.55),
        (100.55, 100.90, 100.30, 100.70),
        (100.70, 101.00, 100.45, 100.85),
        (100.85, 100.95, 100.55, 100.90),
    ]
    breakout_close = 101.35 if breakout else 100.95
    breakout_rows = opening_rows + [
        (100.95, 101.45, 100.80, breakout_close),
    ]
    volumes = [base_volume] * 6 + [int(base_volume * breakout_rel_vol_mult)]
    current = make_intraday_bars(
        breakout_rows,
        start=current_session_start,
        base_volume=base_volume,
        volume_overrides=volumes,
    )

    intraday = pd.concat([prior, premarket, current], ignore_index=True)
    return {
        "5m": intraday,
        "1d": synth_uptrending_daily(n=260, start_price=90.0, drift=0.35),
    }


def test_s2_triggers_and_uses_true_two_r_target():
    ctx = make_scan_context(bars_by_tf=_orb_bars())
    result = OpeningRangeBreakoutStrategy().evaluate(ctx)

    assert result.triggered is True
    expected_stop = round((101.00 + 99.90) / 2, 2)
    expected_risk = result.entry - expected_stop
    assert result.stop == expected_stop
    assert result.target1 == round(result.entry + 2 * expected_risk, 2)
    assert result.target2 is None or result.target2 >= round(result.entry + 3 * expected_risk, 2)


def test_s2_premarket_bonus_requires_real_premarket_high_below_or():
    below_ctx = make_scan_context(bars_by_tf=_orb_bars(premarket_high=100.80))
    above_ctx = make_scan_context(bars_by_tf=_orb_bars(premarket_high=101.15))

    below = OpeningRangeBreakoutStrategy().evaluate(below_ctx)
    above = OpeningRangeBreakoutStrategy().evaluate(above_ctx)

    assert below.triggered is True
    assert above.triggered is True
    assert below.setup_quality == above.setup_quality + 2
    below_reasoning = " ".join(reason.detail for reason in below.reasoning).lower()
    above_reasoning = " ".join(reason.detail for reason in above.reasoning).lower()
    assert "premarket high" in below_reasoning
    assert "premarket high" not in above_reasoning


def test_s2_skips_when_pre_breakout_volatility_too_hot_for_prior_session():
    ctx = make_scan_context(
        bars_by_tf=_orb_bars(
            prior_session_range=0.6,
            premarket_high=100.80,
        )
    )
    result = OpeningRangeBreakoutStrategy().evaluate(ctx)

    assert result.triggered is False
    detail_text = " ".join(reason.detail for reason in result.reasoning).lower()
    assert "pre-breakout volatility" in detail_text


def test_s2_metrics_within_documented_ranges():
    ctx = make_scan_context(bars_by_tf=_orb_bars())
    result = OpeningRangeBreakoutStrategy().evaluate(ctx)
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
