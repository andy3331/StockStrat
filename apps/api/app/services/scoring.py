"""Score assembly.

Takes the seven metric inputs (six computed centrally + setup_quality from the
strategy), multiplies each by its strategy weight / max ratio, and sums to a
raw 0..~95 confidence.

The displayed confidence is the *calibrated* score, not the raw one. Calibration
is fitted from historical (raw_score → empirical win rate) per strategy and
stored in `StrategyCalibration` (Phase 4). Until enough samples exist, raw and
calibrated are identical and the response is flagged `is_calibrated=False`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from app.services.features import (
    MAX_HISTORICAL_STRATEGY_PERFORMANCE,
    MAX_MARKET_CONTEXT,
    MAX_RECENT_BIAS,
    MAX_RISK_REWARD,
    MAX_SETUP_QUALITY,
    MAX_TREND_ALIGNMENT,
    MAX_VOLUME_CONFIRMATION,
)


__all__ = ["calculate_weighted_score", "apply_calibration", "ScoreResult", "COMPONENT_MAXES"]


# Mapping of metric key → max value. Mirrors features.py.
COMPONENT_MAXES = {
    "trend_alignment": MAX_TREND_ALIGNMENT,
    "volume_confirmation": MAX_VOLUME_CONFIRMATION,
    "setup_quality": MAX_SETUP_QUALITY,
    "risk_reward": MAX_RISK_REWARD,
    "recent_bias": MAX_RECENT_BIAS,
    "market_context": MAX_MARKET_CONTEXT,
    "historical_strategy_performance": MAX_HISTORICAL_STRATEGY_PERFORMANCE,
}

# Hard cap on raw confidence — we never claim certainty.
DISPLAY_SCORE_CEILING = 95.0


@dataclass
class ScoreResult:
    """Output of the scorer.

    `total_score` is what we display. `raw_score` is what we persist for later
    calibration. Until calibration is fitted (Phase 4) they are equal.
    """

    total_score: float
    raw_score: float
    score_breakdown: dict
    explanation_bullets: list[str]
    warnings: list[str]
    invalidation_conditions: list[str]
    is_calibrated: bool = False
    calibration_version: int | None = None


def calculate_weighted_score(
    metrics: dict,
    weights: dict,
    invalidation_conditions: list[str],
) -> ScoreResult:
    """Combine metric inputs with strategy weights into a 0..95 raw score.

    Each component's contribution is `metric_value × weight / component_max`. So
    if `trend_alignment = 18` (out of 25) with `weight = 25`, that contributes
    18 × 25 / 25 = 18 points to the total.
    """
    breakdown: dict[str, float] = {}
    for key, max_val in COMPONENT_MAXES.items():
        metric = float(metrics.get(key, 0))
        weight = float(weights.get(key, 0))
        if max_val <= 0 or weight <= 0:
            breakdown[key] = 0.0
            continue
        breakdown[key] = round(metric * weight / max_val, 2)

    raw_total = sum(breakdown.values())
    capped_total = min(raw_total, DISPLAY_SCORE_CEILING)

    # Build the explanation list with all seven components — not just the top three —
    # so the UI can show why the score is what it is.
    explanations: list[str] = []
    for key, contribution in sorted(breakdown.items(), key=lambda kv: kv[1], reverse=True):
        # Skip zero contributions to keep the list focused.
        if contribution <= 0:
            continue
        label = key.replace("_", " ").title()
        explanations.append(f"{label} contributes {contribution:.1f} points.")

    warnings: list[str] = []
    if capped_total < 40:
        warnings.append("Low-confidence setup. Monitor rather than prioritize.")
    data_age = float(metrics.get("data_age_minutes", 0))
    if data_age > 20:
        warnings.append("Data freshness warning: source bars may be stale.")
        capped_total = min(capped_total, 70)
    sample_size = int(metrics.get("sample_size", 0))
    if 0 < sample_size < 20:
        warnings.append("Backtest sample size is limited.")

    # Calibration is applied in a separate step (see apply_calibration), so by
    # default total = raw. Phase 4 populates is_calibrated when enough samples
    # exist for the strategy + version cohort.
    return ScoreResult(
        total_score=round(capped_total, 2),
        raw_score=round(raw_total, 2),
        score_breakdown=breakdown,
        explanation_bullets=explanations,
        warnings=warnings,
        invalidation_conditions=invalidation_conditions,
        is_calibrated=False,
        calibration_version=None,
    )


def apply_calibration(
    result: ScoreResult,
    *,
    calibrated_score: float,
    calibration_version: int,
) -> ScoreResult:
    """Replace `total_score` on a ScoreResult with the isotonic-fit calibrated
    score. Called by Phase 4 once a per-strategy calibration model exists.

    `calibrated_score` should be the empirical win rate corresponding to this
    raw score's bucket, expressed as a 0..100 percent.
    """
    return ScoreResult(
        total_score=round(min(calibrated_score, DISPLAY_SCORE_CEILING), 2),
        raw_score=result.raw_score,
        score_breakdown=result.score_breakdown,
        explanation_bullets=result.explanation_bullets,
        warnings=result.warnings,
        invalidation_conditions=result.invalidation_conditions,
        is_calibrated=True,
        calibration_version=calibration_version,
    )
