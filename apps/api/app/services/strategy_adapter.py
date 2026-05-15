"""Adapter from the legacy `Strategy.detect_setup(symbol, bars, indicators, market_context)`
contract to the new `StrategyV2.evaluate(ScanContext)` contract.

Why an adapter rather than rewriting the legacy strategies in place:
- Phase 3 implements 18 native V2 strategies that fully replace the legacy ones.
- Until then, we still want the OLD strategies to score *correctly* — i.e. their
  fake hardcoded metric_inputs (`"setup_quality": 12`, `"recent_bias": 7`, etc.)
  must NOT reach the scorer.
- The adapter throws those hardcoded metric_inputs away and lets the central
  feature pipeline compute the real ones from chart data. setup_quality is
  preserved (since it IS strategy-specific), clamped to [0, 15].
- The adapter feeds the legacy strategy its primary-timeframe bars + indicators,
  matching the old API exactly so legacy code paths are untouched.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import pandas as pd

from app.services.strategy_types import (
    InvalidationRule,
    Reason,
    ScanContext,
    StrategyResult,
)


class _LegacyStrategy(Protocol):
    """Subset of the legacy Strategy contract this adapter relies on."""

    name: str
    required_timeframes: list[str]

    def detect_setup(
        self,
        symbol: str,
        bars: pd.DataFrame,
        indicators: pd.DataFrame,
        market_context: dict,
    ): ...


@dataclass
class LegacyStrategyAdapter:
    """Wraps a legacy Strategy so it can be evaluated through the V2 pipeline."""

    legacy: _LegacyStrategy
    primary_timeframe: str
    benchmark_required: bool = False

    @property
    def name(self) -> str:
        return self.legacy.name

    @property
    def required_timeframes(self) -> list[str]:
        return list(self.legacy.required_timeframes)

    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        bars = ctx.bars.get(self.primary_timeframe, pd.DataFrame())
        indicators = ctx.indicators.get(self.primary_timeframe, pd.DataFrame())
        if bars.empty or indicators.empty:
            return _empty_result(reason="No bars available for legacy strategy primary timeframe")

        # The legacy contract expects a flat market_context dict; provide an
        # informational view derived from the regime. The legacy strategy may
        # use these values internally for triggering, but its emitted
        # metric_inputs will be discarded — only setup_quality survives.
        market_context = {
            "market_score": ctx.regime.score,
            "strategy_hit_rate_score": _hit_rate_to_legacy_score(ctx.strategy_history.win_rate),
            "relative_strength_vs_spy": 0.0,
            "sample_size": ctx.strategy_history.sample_size,
            "data_age_minutes": ctx.data_age_minutes,
            "latest_market_price": ctx.latest_market_price,
        }

        candidate = self.legacy.detect_setup(ctx.symbol, bars, indicators, market_context)

        reasoning = [Reason(factor="legacy", detail=text) for text in candidate.reasoning]
        rules = [
            InvalidationRule(rule=text, is_time_based=False)
            for text in candidate.invalidation_conditions
        ]

        # Pull setup_quality out of legacy metric_inputs (clamped 0..15) — it's the
        # one strategy-specific contribution we still respect. Everything else in
        # candidate.metric_inputs is intentionally ignored: the central pipeline
        # recomputes those values from the chart so no strategy can sneak in a
        # constant.
        setup_quality = float(candidate.metric_inputs.get("setup_quality", 0))
        setup_quality = max(0.0, min(setup_quality, 15.0))

        # Default max_hold_bars from the legacy strategy's parameters (set by
        # seed.py); the scanner will override per-signal from strategy_def.
        max_hold = int(candidate.metric_inputs.get("max_hold_bars", 0)) or 20

        return StrategyResult(
            triggered=bool(candidate.triggered),
            entry=float(candidate.entry),
            stop=float(candidate.stop),
            target1=float(candidate.target1),
            target2=float(candidate.target2) if candidate.target2 is not None else None,
            max_hold_bars=max_hold,
            reasoning=reasoning,
            invalidation_rules=rules,
            features=dict(candidate.feature_snapshot),
            setup_quality=setup_quality,
            disqualified=False,
            disqualified_reason=None,
        )


def _empty_result(reason: str) -> StrategyResult:
    return StrategyResult(
        triggered=False,
        entry=0.0,
        stop=0.0,
        target1=0.0,
        target2=None,
        max_hold_bars=0,
        reasoning=[Reason(factor="adapter", detail=reason)],
        invalidation_rules=[],
        features={},
        setup_quality=0.0,
    )


def _hit_rate_to_legacy_score(win_rate: float) -> float:
    """Approximate the legacy strategy_hit_rate_score (0..10) from a real win rate.

    Strategies that gate themselves on `market_context["strategy_hit_rate_score"]`
    expect 0..10. We translate so they keep working without code changes.
    """
    # 50% → 5. 75% → 10. 25% → 0.
    return float(max(0.0, min(10.0, (win_rate - 25.0) / 5.0)))
