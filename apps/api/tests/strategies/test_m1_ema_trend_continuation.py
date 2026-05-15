"""Tests for M1 - EMA Trend Continuation strategy (V2)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
import math

import pandas as pd

from app.services.indicators import calculate_indicators
from app.services.strategies.m1_ema_trend_continuation import EmaTrendContinuationStrategy

from .conftest import make_scan_context


def _m1_bars(*, trigger: bool = True) -> dict[str, pd.DataFrame]:
    rows = []
    price = 100.0
    start = datetime(2024, 1, 1, tzinfo=UTC)
    for i in range(260):
        drift = 0.45 + 0.12 * math.sin(i / 6)
        opening = price + 0.08 * math.sin(i / 4)
        low = opening - (0.9 + 0.08 * math.cos(i / 5))
        high = opening + (1.25 + 0.1 * math.sin(i / 3))
        close = opening + drift
        rows.append(
            {
                "timestamp": start + timedelta(days=i),
                "open": opening,
                "high": max(high, close + 0.05),
                "low": min(low, opening - 0.05),
                "close": close,
                "volume": 1_000_000 + (i % 7) * 50_000,
            }
        )
        price = close + 0.18
    bars = pd.DataFrame(rows)
    indicators = calculate_indicators(bars, timeframe="1d")
    anchor = indicators.iloc[-6]
    ema20 = float(anchor["ema_20"])
    atr = float(anchor["atr_14"])
    prior_high = float(bars.iloc[-6]["high"])

    pullback_rows = [
        (ema20 + 1.40, ema20 + 1.90, ema20 - 0.10, ema20 + 0.55),
        (ema20 + 1.05, ema20 + 1.35, ema20 - 0.20, ema20 + 0.40),
        (ema20 + 0.80, ema20 + 1.10, ema20 - 0.05, ema20 + 0.30),
        (ema20 + 0.65, ema20 + 0.95, ema20 + 0.02, ema20 + 0.28),
    ]
    trigger_reference_high = pullback_rows[-1][1]
    trigger_close = prior_high + 0.85 if trigger else trigger_reference_high - 0.20
    trigger_high = trigger_close + 0.25 if trigger else trigger_reference_high - 0.05
    trigger_row = (prior_high - 0.15, trigger_high, ema20 + 0.35, trigger_close)

    replacement = pd.DataFrame(
        pullback_rows + [trigger_row],
        columns=["open", "high", "low", "close"],
        index=bars.index[-5:],
    )
    bars.loc[bars.index[-5:], ["open", "high", "low", "close"]] = replacement[["open", "high", "low", "close"]].to_numpy()

    bars.loc[bars.index[-12:-7], "volume"] = 1_800_000
    bars.loc[bars.index[-5:-1], "volume"] = 850_000
    bars.loc[bars.index[-1], "volume"] = 1_950_000
    return {"1d": bars}


def test_m1_emits_decision_ready_features():
    ctx = make_scan_context(bars_by_tf=_m1_bars())
    result = EmaTrendContinuationStrategy().evaluate(ctx)

    assert result.triggered is True
    assert result.features["pullback_reference_label"] == "20 EMA retest zone"
    assert result.features["pullback_reference_value"] > 0
    assert result.features["invalidation_level"] == result.features["ema_20"]
    assert result.features["target1_type"] in {"structure_based", "r_multiple"}
    assert "Target 1" in result.features["target1_reason"]
    assert result.features["target2_type"] == "r_multiple"
    assert result.features["target2_reason"]


def test_m1_requires_trigger_close_above_prior_high():
    ctx = make_scan_context(bars_by_tf=_m1_bars(trigger=False))
    result = EmaTrendContinuationStrategy().evaluate(ctx)

    assert result.triggered is False
    assert any("prior day's high" in reason.detail.lower() for reason in result.reasoning)
