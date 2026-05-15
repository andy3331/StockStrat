"""Tests for M7 - Relative Strength Trend Pullback."""
from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd

from app.models.enums import Horizon
from app.services.strategies.m7_relative_strength_trend_pullback import (
    RelativeStrengthTrendPullbackStrategy,
)
from app.services.strategy_types import TrendRegime

from .conftest import make_daily_bars, make_regime, make_scan_context, synth_uptrending_daily


def _rstp_daily_bars(*, weak_rs: bool = False, broken_pullback: bool = False) -> pd.DataFrame:
    rows: list[tuple[float, float, float, float]] = []
    volumes: list[int] = []
    price = 100.0

    for _ in range(226):
        open_ = price
        high = price + 1.4
        low = price - 0.9
        close = price + 0.45
        rows.append((open_, high, low, close))
        volumes.append(1_200_000)
        price += 0.42 if not weak_rs else 0.22

    advance_closes = []
    for _ in range(28):
        open_ = price + 0.1
        high = price + 1.8
        low = price - 0.6
        close = price + 0.9
        rows.append((open_, high, low, close))
        volumes.append(1_500_000)
        advance_closes.append(close)
        price += 0.75 if not weak_rs else 0.35

    peak_close = advance_closes[-1]
    pullback_rows = [
        (peak_close - 0.4, peak_close + 0.2, peak_close - 2.4, peak_close - 1.5),
        (peak_close - 1.3, peak_close - 0.6, peak_close - 3.0, peak_close - 2.2),
        (peak_close - 2.0, peak_close - 1.0, peak_close - 3.2, peak_close - 2.4),
        (peak_close - 2.2, peak_close - 1.4, peak_close - 2.9, peak_close - 1.9),
        (peak_close - 1.8, peak_close - 0.8, peak_close - 2.5, peak_close - 1.0),
        (peak_close - 0.9, peak_close + 1.4, peak_close - 1.2, peak_close + 0.8),
    ]
    pullback_volumes = [850_000, 790_000, 760_000, 740_000, 730_000, 1_800_000]
    if broken_pullback:
        pullback_rows[2] = (
            peak_close - 2.0,
            peak_close - 1.0,
            peak_close - 15.0,
            peak_close - 13.8,
        )
        pullback_volumes[2] = 3_200_000

    rows.extend(pullback_rows)
    volumes.extend(pullback_volumes)

    return make_daily_bars(
        rows,
        start=datetime(2024, 1, 2, 0, 0, tzinfo=UTC),
        base_volume=1_000_000,
        volume_overrides=volumes,
    )


def test_m7_triggers_with_next_day_stop_entry_and_r_targets():
    bars = _rstp_daily_bars()
    ctx = make_scan_context(
        horizon=Horizon.MEDIUM,
        bars_by_tf={"1d": bars},
        regime=make_regime(trend=TrendRegime.BULL, score=8.5),
        benchmark_bars=synth_uptrending_daily(n=280, start_price=95.0, drift=0.28),
        benchmark_frames={
            "SPY": synth_uptrending_daily(n=280, start_price=95.0, drift=0.28),
            "QQQ": synth_uptrending_daily(n=280, start_price=110.0, drift=0.34),
        },
    )

    result = RelativeStrengthTrendPullbackStrategy().evaluate(ctx)

    assert result.triggered is True
    expected_entry = round(float(bars.iloc[-1]["high"]) * 1.001, 2)
    assert result.entry == expected_entry
    risk = result.entry - result.stop
    assert result.target1 == round(result.entry + 2 * risk, 2)
    assert result.target2 == round(result.entry + 3 * risk, 2)
    assert result.features["trigger_status"] == "triggered"
    assert result.features["pullback_type_label"] in {"shallow_10ema", "normal_21ema", "deep_50ema"}


def test_m7_requires_relative_strength_excess_vs_spy():
    bars = _rstp_daily_bars(weak_rs=True)
    benchmark = synth_uptrending_daily(n=280, start_price=95.0, drift=0.34)
    ctx = make_scan_context(
        horizon=Horizon.MEDIUM,
        bars_by_tf={"1d": bars},
        regime=make_regime(trend=TrendRegime.BULL, score=8.0),
        benchmark_bars=benchmark,
        benchmark_frames={"SPY": benchmark, "QQQ": synth_uptrending_daily(n=280, start_price=110.0, drift=0.36)},
    )

    result = RelativeStrengthTrendPullbackStrategy().evaluate(ctx)

    assert result.triggered is False
    reason_text = " ".join(reason.detail for reason in result.reasoning).lower()
    assert "3-month rs excess" in reason_text


def test_m7_rejects_broken_pullback_structure():
    bars = _rstp_daily_bars(broken_pullback=True)
    ctx = make_scan_context(
        horizon=Horizon.MEDIUM,
        bars_by_tf={"1d": bars},
        regime=make_regime(trend=TrendRegime.BULL, score=8.0),
        benchmark_bars=synth_uptrending_daily(n=280, start_price=95.0, drift=0.28),
        benchmark_frames={
            "SPY": synth_uptrending_daily(n=280, start_price=95.0, drift=0.28),
            "QQQ": synth_uptrending_daily(n=280, start_price=110.0, drift=0.34),
        },
    )

    result = RelativeStrengthTrendPullbackStrategy().evaluate(ctx)

    assert result.triggered is False
    reason_text = " ".join(reason.detail for reason in result.reasoning).lower()
    assert "pullback" in reason_text


def test_m7_respects_market_regime_gate():
    bars = _rstp_daily_bars()
    spy_benchmark = synth_uptrending_daily(n=280, start_price=95.0, drift=0.28)
    qqq_bearish = synth_uptrending_daily(n=280, start_price=120.0, drift=0.05)
    qqq_bearish["close"] = qqq_bearish["close"].iloc[::-1].to_numpy()
    qqq_bearish["open"] = qqq_bearish["close"] + 0.2
    qqq_bearish["high"] = qqq_bearish["close"] + 0.8
    qqq_bearish["low"] = qqq_bearish["close"] - 1.0
    ctx = make_scan_context(
        horizon=Horizon.MEDIUM,
        bars_by_tf={"1d": bars},
        regime=make_regime(trend=TrendRegime.BEAR, score=3.0, spy_above_200=False, breadth=38.0),
        benchmark_bars=spy_benchmark,
        benchmark_frames={"SPY": spy_benchmark, "QQQ": qqq_bearish},
    )

    result = RelativeStrengthTrendPullbackStrategy().evaluate(ctx)

    assert result.triggered is False
    reason_text = " ".join(reason.detail for reason in result.reasoning).lower()
    assert "market regime" in reason_text
