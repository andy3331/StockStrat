"""Tests for S1 — VWAP Reclaim strategy (V2)."""
from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd
import pytest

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
from app.services.strategies.s1_vwap_reclaim import VWAPReclaimStrategy

from .conftest import make_intraday_bars, make_scan_context, synth_uptrending_daily


def _vwap_reclaim_session_bars(start: datetime | None = None, *, with_reclaim: bool, rel_vol_mult: float = 2.0) -> pd.DataFrame:
    """Construct an intraday 5m frame with one prior session worth of warmup
    bars (so rolling indicators like avg_volume_20 are populated) followed by
    the test session: 6 bars below VWAP and a reclaim bar last.

    `with_reclaim=False` keeps the setup but the final bar closes BELOW VWAP —
    used for the negative test.
    """
    # ---- prior session: 78 bars at price 100, low volume baseline ----
    prior_session_start = (start or datetime(2025, 1, 6, 14, 30, tzinfo=UTC)) - pd.Timedelta(days=1)
    prior_rows = [(100.0, 100.2, 99.8, 100.0)] * 78  # quiet baseline session
    base_vol = 1_000_000
    prior = make_intraday_bars(prior_rows, start=prior_session_start, base_volume=base_vol)

    # ---- current session ----
    # Wider range bars on the down-move so the per-session VWAP std is meaningful
    # (otherwise even a small reclaim looks "extended" by σ count).
    rows: list[tuple[float, float, float, float]] = []
    closes_down = [99.5, 99.0, 98.5, 98.0, 97.5, 97.2]
    prev_close = 100.0
    for c in closes_down:
        rows.append((prev_close, prev_close + 0.6, c - 0.6, c))
        prev_close = c

    if with_reclaim:
        # Close just slightly above the running VWAP (~98.6), well within 0.5σ.
        rows.append((97.2, 98.7, 97.0, 98.6))
    else:
        rows.append((97.2, 97.4, 96.9, 97.0))

    vols = [base_vol] * len(closes_down) + [int(base_vol * rel_vol_mult)]
    current = make_intraday_bars(rows, start=start, base_volume=base_vol, volume_overrides=vols)

    return pd.concat([prior, current], ignore_index=True)


def _bars_for_ctx(with_reclaim: bool, rel_vol_mult: float = 2.0) -> dict[str, pd.DataFrame]:
    return {
        "5m": _vwap_reclaim_session_bars(with_reclaim=with_reclaim, rel_vol_mult=rel_vol_mult),
        "1d": synth_uptrending_daily(n=260, start_price=98.0, drift=0.05),
    }


def test_s1_triggers_on_clean_reclaim():
    ctx = make_scan_context(bars_by_tf=_bars_for_ctx(with_reclaim=True, rel_vol_mult=2.5))
    result = VWAPReclaimStrategy().evaluate(ctx)
    assert result.triggered is True
    assert result.entry > 0
    assert result.stop < result.entry
    assert result.target1 > result.entry
    assert result.target2 is None or result.target2 >= result.target1
    assert 0 <= result.setup_quality <= 15
    # Reasoning should include the reclaim mention.
    detail_text = " ".join(r.detail for r in result.reasoning).lower()
    assert "vwap" in detail_text


def test_s1_skips_when_close_below_vwap():
    ctx = make_scan_context(bars_by_tf=_bars_for_ctx(with_reclaim=False))
    result = VWAPReclaimStrategy().evaluate(ctx)
    assert result.triggered is False


def test_s1_skips_when_rel_vol_too_low():
    ctx = make_scan_context(bars_by_tf=_bars_for_ctx(with_reclaim=True, rel_vol_mult=1.1))
    result = VWAPReclaimStrategy().evaluate(ctx)
    assert result.triggered is False


def test_s1_metrics_within_documented_ranges():
    """Invariant: compute_all_metrics on a triggered S1 stays in [0, max] for every component."""
    ctx = make_scan_context(bars_by_tf=_bars_for_ctx(with_reclaim=True, rel_vol_mult=2.5))
    result = VWAPReclaimStrategy().evaluate(ctx)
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
