"""Per-strategy weight learner — closes the self-improvement loop.

What it does
------------
For each strategy with enough completed signals, fit a logistic regression of
(metric_inputs at trigger time) → (favorable realized outcome). The fitted coefficients tell us
which metrics historically separated profitable resolutions from poor ones. We renormalize those
coefficients into a weight distribution and blend with the current weights via
EWMA so the system can't whipsaw on a noisy week.

Why logistic regression specifically:
- Outputs are well-calibrated probabilities (so each metric's coefficient maps
  cleanly to "this much more likely to win").
- Trains in milliseconds on ≤ 10k samples — perfect for a nightly cron.
- Coefficients are interpretable, which the auto-disable + health dashboard
  rely on.

Why EWMA blend at 15% (not 100% replace):
- Weight changes that fully replace the prior model on each refit make every
  week feel like a regime change. 15% blend means 1 month for a meaningfully
  different signal to dominate, 3 months to fully turn over — close to the
  actual time it takes for performance changes to be statistically real.

Why we still gate at sample_size >= 50:
- 50 outcomes is the floor at which logistic-regression standard errors are
  meaningful. Below that, the regression's "best estimate" is dominated by
  noise and we should not adjust weights.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np
from sqlalchemy.orm import Session

from app.models.entities import (
    Signal,
    SignalFeature,
    SignalOutcome,
    StrategyDefinition,
)

logger = logging.getLogger(__name__)


# The metric column names + the SignalFeature column they live in.
METRIC_COLUMNS = [
    "trend_alignment",
    "volume_confirmation",
    "setup_quality",
    "risk_reward",
    "recent_bias",
    "market_context",
    "historical_strategy_performance",
]


# Hyperparameters
MIN_SAMPLES_TO_FIT = 50
EWMA_ALPHA = 0.15            # how much of the new fit replaces the old (per refit)
WEIGHT_FLOOR = 3.0
WEIGHT_CEIL = 35.0
WEIGHT_TOTAL = 105.0         # sum of metric maxes; preserved by renormalization

# Auto-disable thresholds.
ROLLING_WIN_RATE_FLOOR = 40.0     # below this over MIN_SAMPLES → disable
DISABLE_SAMPLE_SIZE = 50


@dataclass
class WeightLearnResult:
    strategy_id: int
    strategy_name: str
    weights_before: dict[str, float]
    weights_after: dict[str, float]
    coefficients: dict[str, float]
    sample_size: int
    refit: bool
    reason: str


def _gather_training_set(db: Session, strategy_id: int, weights_version: int) -> tuple[np.ndarray, np.ndarray]:
    """Pull (X, y) for one strategy + version cohort.

    X = feature matrix of metric_*_input values, normalized to [0, 1] per column.
    y = 1 if outcome finished with a positive realized result, 0 otherwise.
    """
    rows = (
        db.query(SignalFeature, Signal, SignalOutcome)
        .join(Signal, Signal.id == SignalFeature.signal_id)
        .join(SignalOutcome, SignalOutcome.signal_id == Signal.id)
        .filter(Signal.strategy_id == strategy_id)
        .filter(Signal.strategy_version == weights_version)
        .filter(SignalOutcome.outcome_score.isnot(None))
        .all()
    )

    if not rows:
        return np.zeros((0, len(METRIC_COLUMNS))), np.zeros((0,))

    X = []
    y = []
    for feat, _signal, outcome in rows:
        record = []
        valid = True
        for key in METRIC_COLUMNS:
            value = getattr(feat, f"metric_{key}", None)
            if value is None:
                valid = False
                break
            record.append(float(value))
        if not valid:
            continue
        X.append(record)
        win = 1.0 if (outcome.realized_pnl_pct or 0.0) > 0 else 0.0
        y.append(win)

    return np.asarray(X, dtype=float), np.asarray(y, dtype=float)


def _fit_logistic(X: np.ndarray, y: np.ndarray, *, max_iter: int = 200, l2: float = 0.5) -> np.ndarray:
    """Tiny in-house logistic-regression fitter (no sklearn dep needed for MVP).

    Uses gradient descent with L2 regularization. Returns the coefficient
    vector (n_features,). No intercept — we want each metric's signed pull on
    P(win) so the renormalization step can interpret them directly.
    """
    n_samples, n_features = X.shape
    if n_samples == 0:
        return np.zeros(n_features)

    # Standardize columns (zero mean, unit variance) so regularization doesn't
    # disproportionately shrink features with large native ranges.
    means = X.mean(axis=0)
    stds = X.std(axis=0)
    stds[stds < 1e-9] = 1.0
    Xs = (X - means) / stds

    beta = np.zeros(n_features)
    lr = 0.1
    for _ in range(max_iter):
        z = Xs @ beta
        # Numerically-stable sigmoid.
        z_clipped = np.clip(z, -30, 30)
        p = 1.0 / (1.0 + np.exp(-z_clipped))
        gradient = (Xs.T @ (p - y)) / n_samples + l2 * beta / n_samples
        beta -= lr * gradient
        # Decay learning rate every few hundred iterations.
        if np.linalg.norm(gradient) < 1e-5:
            break
    return beta / np.where(stds < 1e-9, 1.0, stds)


def _coefficients_to_weights(
    coefficients: np.ndarray,
    current_weights: dict[str, float],
) -> dict[str, float]:
    """Translate raw logistic coefficients into a new weight distribution.

    Steps:
    1. Rectify negatives — a metric whose coefficient is < 0 historically hurt
       the strategy, so its weight should shrink (but not invert sign — these
       are POSITIVE-only weights in the scoring system).
    2. Add a small floor to avoid degenerate zero weights.
    3. Renormalize so the sum equals WEIGHT_TOTAL.
    4. Clip each weight to [WEIGHT_FLOOR, WEIGHT_CEIL].
    5. Renormalize again after clipping.
    """
    raw = np.maximum(coefficients, 0.0) + 0.5    # +0.5 ensures every weight is positive
    if raw.sum() <= 0:
        # Degenerate — keep current weights.
        return dict(current_weights)

    # Iterative clip + renormalize: a single round of renormalize-after-clip can
    # push some weights back above WEIGHT_CEIL (when others were clipped at floor).
    # Repeat until stable or for a bounded number of iterations.
    proposed = raw * (WEIGHT_TOTAL / raw.sum())
    for _ in range(10):
        clipped = np.clip(proposed, WEIGHT_FLOOR, WEIGHT_CEIL)
        if abs(clipped.sum() - WEIGHT_TOTAL) < 1e-3:
            proposed = clipped
            break
        # Distribute residual across the unclipped weights.
        unclipped_mask = (clipped > WEIGHT_FLOOR + 1e-9) & (clipped < WEIGHT_CEIL - 1e-9)
        if not unclipped_mask.any():
            proposed = clipped
            break
        residual = WEIGHT_TOTAL - clipped.sum()
        proposed = clipped.copy()
        proposed[unclipped_mask] += residual / unclipped_mask.sum()

    proposed = np.clip(proposed, WEIGHT_FLOOR, WEIGHT_CEIL)
    return {key: float(round(proposed[i], 2)) for i, key in enumerate(METRIC_COLUMNS)}


def _ewma_blend(current: dict[str, float], proposed: dict[str, float], alpha: float = EWMA_ALPHA) -> dict[str, float]:
    """alpha * proposed + (1-alpha) * current — gentle drift, never whipsaw."""
    out = {}
    for key in METRIC_COLUMNS:
        cur = float(current.get(key, 0))
        prop = float(proposed.get(key, cur))
        out[key] = round(alpha * prop + (1 - alpha) * cur, 2)
    # Renormalize to preserve total weight.
    total = sum(out.values())
    if total > 0:
        scale = WEIGHT_TOTAL / total
        out = {k: round(v * scale, 2) for k, v in out.items()}
    return out


def fit_strategy_weights(db: Session, strategy: StrategyDefinition) -> WeightLearnResult:
    """Fit logistic regression for one strategy and update its weights via EWMA blend."""
    weights_before = dict(strategy.weights_json or {})
    X, y = _gather_training_set(db, strategy.id, strategy.weights_version)

    if len(y) < MIN_SAMPLES_TO_FIT:
        return WeightLearnResult(
            strategy_id=strategy.id,
            strategy_name=strategy.name,
            weights_before=weights_before,
            weights_after=weights_before,
            coefficients={key: 0.0 for key in METRIC_COLUMNS},
            sample_size=int(len(y)),
            refit=False,
            reason=f"Sample size {len(y)} below threshold {MIN_SAMPLES_TO_FIT}",
        )

    coefficients = _fit_logistic(X, y)
    coefs_dict = {key: float(round(coefficients[i], 4)) for i, key in enumerate(METRIC_COLUMNS)}
    proposed = _coefficients_to_weights(coefficients, weights_before)
    blended = _ewma_blend(weights_before, proposed)

    strategy.weights_json = blended
    strategy.weights_version = (strategy.weights_version or 1) + 1
    db.add(strategy)

    return WeightLearnResult(
        strategy_id=strategy.id,
        strategy_name=strategy.name,
        weights_before=weights_before,
        weights_after=blended,
        coefficients=coefs_dict,
        sample_size=int(len(y)),
        refit=True,
        reason=f"Refit on {len(y)} samples; EWMA-blended at alpha={EWMA_ALPHA}",
    )


def auto_disable_underperformers(db: Session) -> list[StrategyDefinition]:
    """Disable any strategy with ≥ DISABLE_SAMPLE_SIZE completed signals AND
    rolling win rate below ROLLING_WIN_RATE_FLOOR. Records `disabled_reason`
    so the UI can surface why."""
    strategies = db.query(StrategyDefinition).filter(StrategyDefinition.enabled.is_(True)).all()
    disabled: list[StrategyDefinition] = []
    for strategy in strategies:
        completed = (
            db.query(SignalOutcome)
            .join(Signal, Signal.id == SignalOutcome.signal_id)
            .filter(Signal.strategy_id == strategy.id)
            .filter(SignalOutcome.outcome_score.isnot(None))
            .all()
        )
        if len(completed) < DISABLE_SAMPLE_SIZE:
            continue
        # Use the most recent 50 outcomes for "rolling" (proxy — by id ordering).
        recent = sorted(completed, key=lambda o: o.signal_id, reverse=True)[:DISABLE_SAMPLE_SIZE]
        wins = sum(1 for o in recent if (o.realized_pnl_pct or 0.0) > 0)
        win_rate = (wins / len(recent)) * 100
        if win_rate < ROLLING_WIN_RATE_FLOOR:
            strategy.enabled = False
            strategy.disabled_reason = (
                f"Auto-disabled: rolling 50-trade win rate {win_rate:.1f}% < {ROLLING_WIN_RATE_FLOOR:.1f}% floor"
            )
            db.add(strategy)
            disabled.append(strategy)
            logger.warning("Auto-disabled strategy %s (%s)", strategy.name, strategy.disabled_reason)
    return disabled


def run_weight_learning_job(db: Session) -> list[WeightLearnResult]:
    """Top-level entry called by the scheduler each evening.

    Order of operations:
      1. Auto-disable underperformers FIRST (so we don't update weights on a
         strategy that's about to get disabled — saves churn on
         strategy_version).
      2. Fit + EWMA-blend weights for each remaining enabled strategy.
      3. Commit once at the end.
    """
    auto_disable_underperformers(db)
    db.commit()

    strategies = db.query(StrategyDefinition).filter(StrategyDefinition.enabled.is_(True)).all()
    results: list[WeightLearnResult] = []
    for strategy in strategies:
        try:
            result = fit_strategy_weights(db, strategy)
            results.append(result)
            if result.refit:
                logger.info(
                    "Weight refit: %s n=%s alpha=%s before=%s after=%s",
                    result.strategy_name, result.sample_size, EWMA_ALPHA,
                    result.weights_before, result.weights_after,
                )
        except Exception:
            logger.exception("Weight fit failed for strategy=%s", strategy.name)
    db.commit()
    return results
