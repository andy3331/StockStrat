"""Score calibration: turn raw 0..95 confidence into an empirically-grounded
probability that the trade hits target1 first.

Why this exists
---------------
Phase 1's scoring fabricated confidence buckets as `win_rate ± 5/8/10`, which
told you nothing about whether the score was meaningful. This module replaces
that with REAL bucketing — every completed signal contributes to its bucket's
accuracy, and a per-strategy isotonic regression maps raw → calibrated.

Public API
----------
- compute_bucket_accuracy(signals): per-bucket count + win rate + avg gain/loss.
- compute_brier_score(signals): mean((conf/100 - outcome)²) — < 0.25 means we
  beat coin-flip; the lower the better.
- fit_isotonic(signals): returns a `IsotonicCalibration` mapping raw scores
  to empirical win rates (monotonic, non-decreasing).
- IsotonicCalibration.apply(raw): map a raw score to a calibrated 0..100.

Calibration is fitted PER STRATEGY + WEIGHTS_VERSION cohort so weight changes
don't pollute the calibration with mixed cohorts.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

import numpy as np

# Canonical bucket boundaries (lower-inclusive, upper-exclusive).
DEFAULT_BUCKETS: list[tuple[str, float, float]] = [
    ("0-39", 0.0, 40.0),
    ("40-49", 40.0, 50.0),
    ("50-59", 50.0, 60.0),
    ("60-69", 60.0, 70.0),
    ("70-79", 70.0, 80.0),
    ("80-89", 80.0, 90.0),
    ("90-100", 90.0, 100.01),
]

# Minimum samples per bucket to report a non-zero accuracy (prevents lying about
# small samples). Below this, accuracy is reported as None.
MIN_SAMPLES_PER_BUCKET = 5


@dataclass(frozen=True)
class CompletedSignal:
    """The slice of a Signal we need for calibration.

    Avoids importing the SQLAlchemy model so this module can be unit-tested
    against synthetic samples.
    """

    raw_score: float            # 0..100
    target_hit: bool            # True if target1 was the first level reached
    realized_pnl_pct: float     # signed, percent of entry
    weights_version: int = 1    # cohort tag


@dataclass(frozen=True)
class BucketStats:
    bucket: str
    lo: float
    hi: float
    samples: int
    accuracy: float | None       # win rate as 0..100 — None if samples < MIN_SAMPLES_PER_BUCKET
    avg_gain: float | None
    avg_loss: float | None


def compute_bucket_accuracy(
    signals: Iterable[CompletedSignal],
    *,
    buckets: list[tuple[str, float, float]] = DEFAULT_BUCKETS,
) -> list[BucketStats]:
    """Bucket signals by raw_score and compute the empirical hit rate per bucket.

    A "hit" = `target_hit=True`. Bucket counts that fall under the
    MIN_SAMPLES_PER_BUCKET threshold report accuracy=None so the UI can mark
    them "uncalibrated" rather than falsely claim 0% or 100%.
    """
    items = list(signals)
    out: list[BucketStats] = []
    for label, lo, hi in buckets:
        in_bucket = [s for s in items if lo <= s.raw_score < hi]
        n = len(in_bucket)
        if n < MIN_SAMPLES_PER_BUCKET:
            out.append(BucketStats(label, lo, hi, n, None, None, None))
            continue
        wins = sum(1 for s in in_bucket if s.target_hit)
        accuracy = round(100.0 * wins / n, 2)
        gains = [s.realized_pnl_pct for s in in_bucket if s.realized_pnl_pct > 0]
        losses = [s.realized_pnl_pct for s in in_bucket if s.realized_pnl_pct < 0]
        avg_gain = round(sum(gains) / len(gains), 2) if gains else None
        avg_loss = round(sum(losses) / len(losses), 2) if losses else None
        out.append(BucketStats(label, lo, hi, n, accuracy, avg_gain, avg_loss))
    return out


def compute_brier_score(signals: Iterable[CompletedSignal]) -> float | None:
    """Mean((conf/100 - outcome)²). 0 = perfect, 0.25 = coin-flip."""
    items = list(signals)
    if not items:
        return None
    total = 0.0
    for s in items:
        prob = s.raw_score / 100.0
        outcome = 1.0 if s.target_hit else 0.0
        total += (prob - outcome) ** 2
    return round(total / len(items), 4)


# ---------------------------------------------------------------------------
# Isotonic calibration
# ---------------------------------------------------------------------------


@dataclass
class IsotonicCalibration:
    """Monotonic non-decreasing mapping of raw scores to empirical hit-rates.

    Stored as parallel arrays of breakpoints: x_breaks[i] → y_values[i] (both
    sorted by x). At inference, we linearly interpolate between adjacent breaks.
    """

    x_breaks: list[float] = field(default_factory=list)
    y_values: list[float] = field(default_factory=list)
    sample_size: int = 0
    weights_version: int = 1

    def is_valid(self) -> bool:
        return len(self.x_breaks) >= 2 and self.sample_size >= 30

    def apply(self, raw_score: float) -> float:
        """Linearly interpolate between breakpoints. Outside the range we
        clamp to the endpoints (so an unprecedented high score gets the
        highest observed empirical rate, not extrapolated wildly).
        """
        if not self.is_valid():
            return raw_score  # passthrough until enough samples exist
        x = float(np.clip(raw_score, self.x_breaks[0], self.x_breaks[-1]))
        return float(np.interp(x, self.x_breaks, self.y_values))


def fit_isotonic(
    signals: Iterable[CompletedSignal],
    *,
    weights_version: int = 1,
    min_samples: int = 30,
) -> IsotonicCalibration:
    """Pool Adjacent Violators algorithm for isotonic regression.

    Sorts signals by raw_score; groups into bins; merges adjacent bins whose
    empirical hit-rate violates monotonicity; returns piecewise breakpoints.
    """
    items = sorted(signals, key=lambda s: s.raw_score)
    if len(items) < min_samples:
        return IsotonicCalibration(sample_size=len(items), weights_version=weights_version)

    # Group into ~10 equal-width bins on raw_score.
    raw_scores = np.array([s.raw_score for s in items])
    outcomes = np.array([1.0 if s.target_hit else 0.0 for s in items])

    n_bins = min(10, max(3, len(items) // 10))
    edges = np.linspace(raw_scores.min(), raw_scores.max() + 1e-6, n_bins + 1)
    bins: list[dict] = []
    for i in range(n_bins):
        mask = (raw_scores >= edges[i]) & (raw_scores < edges[i + 1])
        if mask.sum() == 0:
            continue
        bins.append({
            "x": float(raw_scores[mask].mean()),
            "y": float(outcomes[mask].mean() * 100.0),  # in 0..100
            "n": int(mask.sum()),
        })

    if len(bins) < 2:
        return IsotonicCalibration(sample_size=len(items), weights_version=weights_version)

    # Pool Adjacent Violators: sweep left-to-right; whenever a bin's y < previous
    # bin's y, merge them by sample-weighted average. Repeat until monotone.
    changed = True
    while changed:
        changed = False
        i = 1
        while i < len(bins):
            if bins[i]["y"] < bins[i - 1]["y"]:
                a, b = bins[i - 1], bins[i]
                merged_n = a["n"] + b["n"]
                merged_y = (a["y"] * a["n"] + b["y"] * b["n"]) / merged_n
                merged_x = (a["x"] * a["n"] + b["x"] * b["n"]) / merged_n
                bins[i - 1] = {"x": merged_x, "y": merged_y, "n": merged_n}
                bins.pop(i)
                changed = True
            else:
                i += 1

    return IsotonicCalibration(
        x_breaks=[b["x"] for b in bins],
        y_values=[b["y"] for b in bins],
        sample_size=len(items),
        weights_version=weights_version,
    )


def reliability_diagram(
    signals: Iterable[CompletedSignal],
    *,
    n_bins: int = 10,
) -> list[dict]:
    """Reliability points: each bin's mean predicted probability vs empirical hit rate.

    Returns a list of {"predicted": x, "actual": y, "samples": n} suitable for
    a frontend scatter / line plot. Perfect calibration would have y == x for
    every point.
    """
    items = list(signals)
    if not items:
        return []
    raw_scores = np.array([s.raw_score for s in items])
    outcomes = np.array([1.0 if s.target_hit else 0.0 for s in items])
    edges = np.linspace(0.0, 100.0, n_bins + 1)
    out: list[dict] = []
    for i in range(n_bins):
        mask = (raw_scores >= edges[i]) & (raw_scores < edges[i + 1])
        if mask.sum() < MIN_SAMPLES_PER_BUCKET:
            continue
        out.append(
            {
                "predicted": round(float(raw_scores[mask].mean()), 2),
                "actual": round(float(outcomes[mask].mean() * 100.0), 2),
                "samples": int(mask.sum()),
            }
        )
    return out
