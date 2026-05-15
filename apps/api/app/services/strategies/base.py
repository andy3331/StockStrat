"""Base class + shared helpers for Phase 3 (V2) strategies.

Every strategy under `app/services/strategies/` subclasses `StrategyBaseV2`,
declares its primary timeframe + required timeframes, and implements
`evaluate(ctx) -> StrategyResult`.

Helpers in this module (session_frame, ATR-relative R targets, candle metrics)
are reused across multiple strategies — keep the math here, not duplicated in
each strategy module.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from app.models.enums import Horizon, StrategyType
from app.services.strategy_types import (
    InvalidationRule,
    Reason,
    ScanContext,
    StrategyResult,
)


NEW_YORK_TZ = ZoneInfo("America/New_York")


class StrategyBaseV2(ABC):
    """Abstract base for Phase 3 strategies.

    Subclasses must set:
      - name: human-friendly name (also displayed in UI)
      - horizon: Horizon enum
      - strategy_type: StrategyType enum (matches DB)
      - required_timeframes: list of timeframe strings (e.g. ["5m", "1d"])
      - primary_timeframe: which timeframe the trigger is evaluated on
    """

    name: str = ""
    horizon: Horizon = Horizon.SHORT
    strategy_type: StrategyType
    required_timeframes: list[str] = ["1d"]
    primary_timeframe: str = "1d"
    benchmark_required: bool = False

    @abstractmethod
    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        """Return a StrategyResult — `triggered=False` if no setup, else fully filled."""

    # ---- shared helpers ----

    def empty_result(self, reason: str) -> StrategyResult:
        return StrategyResult(
            triggered=False,
            entry=0.0,
            stop=0.0,
            target1=0.0,
            target2=None,
            max_hold_bars=0,
            reasoning=[Reason(factor=self.strategy_type.value, detail=reason)],
            invalidation_rules=[],
            features={},
            setup_quality=0.0,
        )

    @staticmethod
    def r_targets(entry: float, stop: float, rr1: float = 2.0, rr2: float | None = 3.0) -> tuple[float, float | None]:
        """Compute symmetric target1 / target2 from an entry/stop and R-multiples."""
        risk = max(entry - stop, 0.01)
        t1 = round(entry + risk * rr1, 2)
        t2 = round(entry + risk * rr2, 2) if rr2 is not None else None
        return t1, t2


# ---------------------------------------------------------------------------
# Session helpers (intraday)
# ---------------------------------------------------------------------------


def session_indicators(indicators: pd.DataFrame) -> pd.DataFrame:
    """Filter an intraday indicator frame to the LATEST regular-trading-hours
    session in ET. Returns an empty frame if there are no RTH bars.
    """
    if "timestamp" not in indicators.columns or indicators.empty:
        return indicators.iloc[0:0]
    frame = indicators.copy()
    ts = pd.to_datetime(frame["timestamp"], utc=True).dt.tz_convert(NEW_YORK_TZ)
    frame = frame.assign(_et=ts)

    rth = frame[
        ((frame["_et"].dt.hour > 9) | ((frame["_et"].dt.hour == 9) & (frame["_et"].dt.minute >= 30)))
        & (
            (frame["_et"].dt.hour < 16)
            | ((frame["_et"].dt.hour == 16) & (frame["_et"].dt.minute == 0))
        )
    ]
    if rth.empty:
        return rth.drop(columns=["_et"], errors="ignore")
    last_date = rth["_et"].dt.date.iloc[-1]
    last_session = rth[rth["_et"].dt.date == last_date].drop(columns=["_et"], errors="ignore").reset_index(drop=True)
    return last_session


def candle_close_location(row: pd.Series) -> float:
    """Where in the bar's range did the close land? 1.0 = top, 0.0 = bottom."""
    high = float(row.get("high", 0))
    low = float(row.get("low", 0))
    close = float(row.get("close", 0))
    rng = max(high - low, 1e-9)
    return float(np.clip((close - low) / rng, 0.0, 1.0))


def safe_float(value, default: float = 0.0) -> float:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return default
    return f if np.isfinite(f) else default


# ---------------------------------------------------------------------------
# Standard invalidation rule presets — strategies reference these instead of
# typing them out by hand so the UI can group/style them consistently.
# ---------------------------------------------------------------------------


def time_stop_rule(max_hold_bars: int, timeframe: str) -> InvalidationRule:
    return InvalidationRule(
        rule=f"Time stop after {max_hold_bars} {timeframe} bars without target hit",
        is_time_based=True,
    )


def close_below_level_rule(level_name: str, level_value: float) -> InvalidationRule:
    return InvalidationRule(
        rule=f"Close below {level_name} ({level_value:.2f})",
        is_time_based=False,
    )
