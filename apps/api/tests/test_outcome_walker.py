"""Unit tests for the bar-walker outcome resolver.

These tests are deliberately exhaustive because every signal's win/loss verdict
depends on this logic — a wrong walker silently corrupts every win-rate, every
calibration bucket, every learning recommendation downstream.
"""

from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from app.services.outcome_walker import (
    EXIT_AMBIGUOUS,
    EXIT_OPEN,
    EXIT_STOP,
    EXIT_TARGET1,
    EXIT_TARGET2,
    EXIT_TIME_STOP,
    walk_long_trade,
)


def _bars(rows):
    base = datetime(2025, 1, 1, tzinfo=UTC)
    out = []
    for i, (h, l, c) in enumerate(rows):
        out.append(
            {
                "timestamp": base + timedelta(minutes=5 * i),
                "open": c,
                "high": h,
                "low": l,
                "close": c,
                "volume": 1_000_000,
            }
        )
    return pd.DataFrame(out)


def test_clean_target1_hit_no_runner():
    bars = _bars([(101, 99.5, 100.5), (102.5, 100, 102.5)])  # target1=102 hit on bar 2
    report = walk_long_trade(bars, entry=100, stop=99, target1=102, target2=None, max_hold_bars=10)
    assert report.exit_reason == EXIT_TARGET1
    assert report.target_hit is True
    assert report.stop_hit is False
    assert report.held_bars == 2
    assert report.realized_pnl_pct == pytest.approx(2.0, abs=0.01)
    assert report.outcome_score == 1.0


def test_clean_stop_hit():
    bars = _bars([(100.2, 99.8, 100.0), (100.0, 98.5, 98.7)])  # stop=99 hit on bar 2
    report = walk_long_trade(bars, entry=100, stop=99, target1=102, target2=None, max_hold_bars=10)
    assert report.exit_reason == EXIT_STOP
    assert report.stop_hit is True
    assert report.target_hit is False
    assert report.held_bars == 2
    assert report.realized_pnl_pct == pytest.approx(-1.0, abs=0.01)
    assert report.outcome_score == 0.0


def test_target_hit_first_then_stop_does_not_count_as_loss():
    """The exact bug we are fixing: a path that hits target then comes back to stop
    must NOT register as a clean loss. With a runner (target2), this becomes
    a partial: full +2% on the half taken at target1, 0% on the runner trailed
    to break-even — blended +1% (NOT a -1% stop).
    """
    bars = _bars(
        [
            (102.5, 99.8, 102.5),  # target1=102 hit cleanly (low > stop, high >= target1)
            (102.0, 99.0, 99.2),   # then drops back; runner trails to entry, stops out flat
        ]
    )
    report = walk_long_trade(bars, entry=100, stop=99, target1=102, target2=104, max_hold_bars=10)
    assert report.was_partial is True
    assert report.target_hit is True
    assert report.stop_hit is True
    # 0.5 × +2% (partial at target1) + 0.5 × 0% (runner at break-even) = +1%
    assert report.realized_pnl_pct == pytest.approx(1.0, abs=0.01)
    assert report.outcome_score == 0.5


def test_target1_then_target2():
    bars = _bars(
        [
            (102.5, 99.8, 102.0),  # target1=102 hit
            (104.5, 101.5, 104.5),  # target2=104 hit
        ]
    )
    report = walk_long_trade(bars, entry=100, stop=99, target1=102, target2=104, max_hold_bars=10)
    assert report.exit_reason == EXIT_TARGET2
    assert report.was_partial is True
    # Partial at +2%, runner at +4%, blended = +3%
    assert report.realized_pnl_pct == pytest.approx(3.0, abs=0.01)
    assert report.outcome_score == 1.0


def test_ambiguous_same_bar_target_and_stop():
    """Both target and stop touched on the same bar — OHLC can't tell us which
    came first, so we conservatively assume stop-first and tag ambiguous."""
    bars = _bars([(102.5, 98.5, 100.0)])  # bar straddles both stop and target
    report = walk_long_trade(bars, entry=100, stop=99, target1=102, target2=None, max_hold_bars=10)
    assert report.exit_reason == EXIT_AMBIGUOUS
    assert report.target_hit is True
    assert report.stop_hit is True
    assert report.outcome_score == 0.0
    assert report.realized_pnl_pct == pytest.approx(-1.0, abs=0.01)


def test_time_stop_with_favorable_drift():
    """Neither target nor stop hits; held until max_hold; exit at last close.
    Realized P&L = (last_close - entry) / entry, mapped to a fractional score."""
    bars = _bars([(100.5, 99.5, 100.3), (100.7, 99.9, 100.6), (101.3, 100.1, 101.1)])
    report = walk_long_trade(bars, entry=100, stop=99, target1=102, target2=None, max_hold_bars=3)
    assert report.exit_reason == EXIT_TIME_STOP
    assert report.target_hit is False
    assert report.stop_hit is False
    assert report.held_bars == 3
    assert report.realized_pnl_pct == pytest.approx(1.1, abs=0.05)
    # +1.1% gain vs +2% planned reward = score ~0.55
    assert report.outcome_score is not None and 0.4 < report.outcome_score < 0.7


def test_time_stop_with_adverse_drift():
    bars = _bars([(100.0, 99.5, 99.7), (100.2, 99.3, 99.4), (99.7, 99.1, 99.2)])
    report = walk_long_trade(bars, entry=100, stop=99, target1=102, target2=None, max_hold_bars=3)
    assert report.exit_reason == EXIT_TIME_STOP
    assert report.realized_pnl_pct == pytest.approx(-0.8, abs=0.05)
    # -0.8% vs planned -1% loss = score ~ -0.8
    assert report.outcome_score is not None and -0.9 < report.outcome_score < -0.6


def test_empty_bars_returns_open():
    bars = _bars([])
    report = walk_long_trade(bars, entry=100, stop=99, target1=102, target2=None, max_hold_bars=10)
    assert report.exit_reason == EXIT_OPEN
    assert report.outcome_score is None


def test_insufficient_future_bars_stays_open_until_hold_window_elapses():
    bars = _bars([(100.8, 99.6, 100.4)])
    report = walk_long_trade(bars, entry=100, stop=99, target1=102, target2=None, max_hold_bars=5)
    assert report.exit_reason == EXIT_OPEN
    assert report.held_bars == 1
    assert report.target_hit is False
    assert report.stop_hit is False
    assert report.outcome_score is None


def test_invalid_stop_above_entry_raises():
    bars = _bars([(101, 99.5, 100.5)])
    with pytest.raises(ValueError):
        walk_long_trade(bars, entry=100, stop=101, target1=102, target2=None, max_hold_bars=10)


def test_max_hold_bars_truncates_walk():
    """Even if a target would hit at bar 5, with max_hold_bars=3 we should time-stop."""
    bars = _bars(
        [
            (100.5, 99.5, 100.2),  # bar 1 quiet
            (100.5, 99.6, 100.3),  # bar 2 quiet
            (100.5, 99.7, 100.4),  # bar 3 — last bar in walk
            (102.5, 100.0, 102.5),  # would have hit target, but truncated
        ]
    )
    report = walk_long_trade(bars, entry=100, stop=99, target1=102, target2=None, max_hold_bars=3)
    assert report.exit_reason == EXIT_TIME_STOP
    assert report.held_bars == 3
    assert report.target_hit is False
