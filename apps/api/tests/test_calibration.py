"""Unit tests for the calibration module.

Three things we're guarding against:
1. Bucket counts that fall under MIN_SAMPLES_PER_BUCKET must NOT report a
   precise accuracy (False precision was the Phase 1 bug).
2. Brier score behaves as expected (perfect → 0, coin-flip → 0.25).
3. Isotonic regression produces a monotonic non-decreasing mapping AND falls
   back to passthrough when sample size is below threshold.
"""
from __future__ import annotations

import numpy as np
import pytest

from app.services.calibration import (
    CompletedSignal,
    IsotonicCalibration,
    MIN_SAMPLES_PER_BUCKET,
    compute_brier_score,
    compute_bucket_accuracy,
    fit_isotonic,
    reliability_diagram,
)


def _make(raw: float, win: bool, pnl: float = None) -> CompletedSignal:
    return CompletedSignal(
        raw_score=raw,
        target_hit=win,
        realized_pnl_pct=pnl if pnl is not None else (2.0 if win else -1.0),
    )


def test_bucket_accuracy_reports_none_for_small_buckets():
    """Buckets under the min-samples threshold must report accuracy=None,
    not a fake precise value. This is the false-precision guard."""
    signals = [_make(50.0, True) for _ in range(MIN_SAMPLES_PER_BUCKET - 1)]
    buckets = compute_bucket_accuracy(signals)
    bucket_50_59 = next(b for b in buckets if b.bucket == "50-59")
    assert bucket_50_59.samples == MIN_SAMPLES_PER_BUCKET - 1
    assert bucket_50_59.accuracy is None


def test_bucket_accuracy_reports_real_win_rate_for_filled_buckets():
    # 10 signals in 70-79 bucket, 7 wins → 70% accuracy.
    signals = [_make(75.0, i < 7) for i in range(10)]
    buckets = compute_bucket_accuracy(signals)
    b = next(b for b in buckets if b.bucket == "70-79")
    assert b.samples == 10
    assert b.accuracy == 70.0


def test_brier_score_perfect_zero():
    """Perfect prediction: every winner has raw_score=100, every loser raw_score=0."""
    signals = [_make(100.0, True) for _ in range(10)] + [_make(0.0, False) for _ in range(10)]
    assert compute_brier_score(signals) == 0.0


def test_brier_score_coin_flip_quarter():
    """Predicting 50% on every signal with random outcomes → Brier ≈ 0.25."""
    signals = [_make(50.0, i % 2 == 0) for i in range(100)]
    score = compute_brier_score(signals)
    assert 0.24 <= score <= 0.26


def test_brier_score_none_for_empty():
    assert compute_brier_score([]) is None


def test_isotonic_passthrough_for_small_sample():
    """Below min_samples (default 30), the calibration is invalid and apply()
    returns the raw score unchanged."""
    signals = [_make(60.0, True) for _ in range(10)]
    iso = fit_isotonic(signals)
    assert not iso.is_valid()
    assert iso.apply(72.5) == 72.5


def test_isotonic_monotone_after_fit():
    """Construct synthetic data where empirical win rate increases with raw score.
    The fit should produce monotonic non-decreasing y_values."""
    np.random.seed(1)
    signals: list[CompletedSignal] = []
    for raw in range(20, 95, 5):
        # 0.5 + (raw-50)/100 → monotone.
        win_prob = max(0.0, min(1.0, 0.5 + (raw - 50) / 100.0))
        for _ in range(20):
            signals.append(_make(float(raw), np.random.random() < win_prob))

    iso = fit_isotonic(signals)
    assert iso.is_valid()
    # Check monotonicity of y values.
    assert all(iso.y_values[i] >= iso.y_values[i - 1] - 1e-6 for i in range(1, len(iso.y_values)))

    # Higher raw score → higher calibrated probability.
    assert iso.apply(85) > iso.apply(40)


def test_isotonic_clamps_outside_range():
    """A raw score outside the fitted range should clamp to the endpoints,
    not extrapolate wildly."""
    iso = IsotonicCalibration(
        x_breaks=[40.0, 60.0, 80.0],
        y_values=[35.0, 55.0, 75.0],
        sample_size=100,
    )
    # Below the lowest breakpoint.
    assert iso.apply(10) == 35.0
    # Above the highest.
    assert iso.apply(95) == 75.0
    # Inside, should interpolate.
    assert iso.apply(70) == 65.0


def test_reliability_diagram_basic_shape():
    """A perfectly calibrated model has predicted == actual for every bin."""
    np.random.seed(2)
    signals: list[CompletedSignal] = []
    for raw in (15, 35, 55, 75, 95):
        win_prob = raw / 100.0
        for _ in range(30):
            signals.append(_make(float(raw), np.random.random() < win_prob))
    points = reliability_diagram(signals, n_bins=5)
    assert len(points) >= 4
    # Each bin's actual should be roughly close to its predicted (within a noise band).
    for p in points:
        assert abs(p["actual"] - p["predicted"]) < 25  # generous because of small N
