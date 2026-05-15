"""Type contracts for the Phase 2+ strategy framework.

Every strategy in `services/strategies/` consumes a `ScanContext` and returns a
`StrategyResult`. The score for that result is then assembled centrally by
`services/scoring.py` using `services/features.py` — strategies are NOT allowed
to invent their own metric scores beyond `setup_quality`.

Design rules:
- ScanContext is read-only data; strategies don't mutate it.
- StrategyResult contains ONLY what is strategy-specific: trigger flag, levels,
  reasoning, and a strategy-defined `setup_quality` (0–15). The other six score
  components (trend_alignment, volume_confirmation, risk_reward, recent_bias,
  market_context, historical_strategy_performance) are computed centrally so
  no strategy can fake them with a constant.
- `features` on StrategyResult is the raw measurement dump for persistence and
  later regression — store everything that influenced the decision.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Protocol

import pandas as pd

from app.models.enums import Horizon, StrategyType


# ---------------------------------------------------------------------------
# Market regime
# ---------------------------------------------------------------------------


class TrendRegime(str, Enum):
    BULL = "bull"
    NEUTRAL = "neutral"
    BEAR = "bear"


class VolatilityRegime(str, Enum):
    LOW = "low"        # realized vol bottom-tertile
    NORMAL = "normal"
    HIGH = "high"      # top-tertile, suppress most long-side strats
    SHOCK = "shock"    # >+3σ vs 1y; suppress all but defensive


@dataclass(frozen=True)
class MarketRegime:
    """Snapshot of market-wide context, computed once per scan.

    Stored alongside every signal so post-hoc analysis can ask "did strategy X
    underperform in high-vol regimes?".
    """

    trend: TrendRegime
    volatility: VolatilityRegime
    breadth_pct_above_50sma: float           # 0..100 (universe breadth proxy)
    spy_above_200sma: bool
    spy_50_200_slope_positive: bool
    vix_level: float | None                  # None until provider wired up
    score: float                             # 0..10 — feeds market_context metric

    def as_dict(self) -> dict:
        return {
            "trend": self.trend.value,
            "volatility": self.volatility.value,
            "breadth_pct_above_50sma": self.breadth_pct_above_50sma,
            "spy_above_200sma": self.spy_above_200sma,
            "spy_50_200_slope_positive": self.spy_50_200_slope_positive,
            "vix_level": self.vix_level,
            "score": self.score,
        }


# ---------------------------------------------------------------------------
# Strategy history (for historical_strategy_performance metric)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StrategyHistory:
    """Backwards-looking performance stats injected into ScanContext.

    Sample size is included so the central scorer can shrink confidence when
    we have few completed signals (we don't trust 80% win rate over 4 trades).
    """

    sample_size: int
    win_rate: float                  # 0..100
    avg_gain: float                  # signed % per winning trade
    avg_loss: float                  # signed % per losing trade
    expectancy: float                # signed % per trade

    @classmethod
    def empty(cls) -> "StrategyHistory":
        return cls(sample_size=0, win_rate=0.0, avg_gain=0.0, avg_loss=0.0, expectancy=0.0)


# ---------------------------------------------------------------------------
# ScanContext
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ScanContext:
    """Everything a strategy needs to evaluate a setup at a given moment.

    Strategies should read but not mutate this. Lookups by timeframe key
    (e.g. ctx.bars["5m"]) — strategies declare required_timeframes and the
    scanner guarantees those keys are present.
    """

    symbol: str
    horizon: Horizon
    now: datetime
    # Per-timeframe OHLCV bars and matching indicator frames. Indices align.
    bars: dict[str, pd.DataFrame]
    indicators: dict[str, pd.DataFrame]
    # Benchmark (always SPY) bars + indicators for the primary daily timeframe.
    benchmark_bars: pd.DataFrame
    benchmark_indicators: pd.DataFrame
    # Market regime computed once per scan.
    regime: MarketRegime
    # Per-strategy backwards-looking performance (for historical metric).
    strategy_history: StrategyHistory
    # Misc. provider info — never used in scoring directly, but useful for warnings
    # ("data is stale", "snapshot price differs from entry by X%").
    latest_market_price: float | None
    data_age_minutes: int
    data_source: str
    benchmark_frames: dict[str, pd.DataFrame] = field(default_factory=dict)
    benchmark_indicator_frames: dict[str, pd.DataFrame] = field(default_factory=dict)

    def primary_bars(self) -> pd.DataFrame:
        """Convenience: the bars frame for the strategy's primary timeframe.

        Strategies that override timeframe lookup can ignore this; otherwise it
        returns the timeframe with the smallest interval (the "trigger" tf).
        """
        # Sort intraday tfs first, then daily/weekly. 5m < 15m < 1h < 1d < 1w.
        order = ["1m", "5m", "15m", "30m", "1h", "1d", "1w"]
        for tf in order:
            if tf in self.bars and not self.bars[tf].empty:
                return self.bars[tf]
        # Fall back to whatever's there.
        for df in self.bars.values():
            if not df.empty:
                return df
        return pd.DataFrame()


# ---------------------------------------------------------------------------
# StrategyResult
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Reason:
    """A single human-readable explanation, optionally with a numeric value.

    Tagging reasons with `factor` lets the UI group them (chart pattern, volume,
    HTF context) and the learner correlate factor counts with outcomes.
    """

    factor: str         # e.g. "vwap_reclaim", "rel_volume", "htf_trend"
    detail: str         # human text
    value: float | None = None
    contribution: float | None = None  # optional: how many points this reason added


@dataclass(frozen=True)
class InvalidationRule:
    """Conditions that void the setup."""

    rule: str            # e.g. "close < vwap for 2 bars"
    is_time_based: bool  # True if it's a time stop, False for price-based


@dataclass(frozen=True)
class StrategyResult:
    """What a strategy returns to the scanner.

    The scanner combines this with ScanContext + central features to produce a
    fully-scored Signal. setup_quality is the ONLY score component a strategy
    can directly contribute; everything else is computed from chart data
    by `services/features.py`.
    """

    triggered: bool
    entry: float
    stop: float
    target1: float
    target2: float | None
    max_hold_bars: int
    reasoning: list[Reason]
    invalidation_rules: list[InvalidationRule]
    features: dict[str, float] = field(default_factory=dict)
    setup_quality: float = 0.0          # 0..15
    # Strategies can flag a hard-skip even after evaluation (e.g. earnings within
    # max_hold). When True, the scanner discards the result entirely.
    disqualified: bool = False
    disqualified_reason: str | None = None


# ---------------------------------------------------------------------------
# Strategy protocol
# ---------------------------------------------------------------------------


class StrategyV2(Protocol):
    """Phase 2+ strategy contract.

    Note: name `StrategyV2` is intentional — it does NOT collide with the legacy
    `Strategy` protocol in services/strategies.py during the migration. Once all
    strategies are ported, the legacy contract is deleted and this is renamed.
    """

    name: str
    horizon: Horizon
    strategy_type: StrategyType
    required_timeframes: list[str]
    primary_timeframe: str
    benchmark_required: bool

    def evaluate(self, ctx: ScanContext) -> StrategyResult: ...
