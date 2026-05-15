"""M4 — Daily Bull Flag (measured-move continuation).

Mechanism (same as S4 but on the daily timeframe)
-------------------------------------------------
Multi-day flag patterns have well-documented measured-move statistics. Volume
typically dries up in the flag, then expands on the breakout — institutional
re-accumulation pattern.

Trigger (daily)
- Pole: ≥ 5 sessions where total move ≥ 8% AND ≥ 2 × ATR_20.
- Flag: 3-10 sessions, range ≤ 35% of pole, slope flat to slightly down.
- Trigger: close > flag-high on rel_vol > 1.3.

Trade plan
- Entry: trigger close.
- Stop: flag-low or pole 38.2% Fib retrace, whichever closer to entry.
- Target1: entry + pole × 0.8.
- Target2: entry + pole × 1.3.
- Max hold: 15 days.

Setup quality (0..15)
+4  flag length 4-8 days
+3  flag volume / pole volume < 0.7
+3  flag highs descending
+2  no flag bar closed below pole 50% retrace
+2  daily trend aligned (close > 50 SMA)
+1  RSI ∈ [50, 65] at trigger
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from app.models.enums import Horizon, StrategyType
from app.services.strategies import register
from app.services.strategies.base import (
    StrategyBaseV2,
    safe_float,
    time_stop_rule,
)
from app.services.strategy_types import (
    InvalidationRule,
    Reason,
    ScanContext,
    StrategyResult,
)


class DailyBullFlagStrategy(StrategyBaseV2):
    name = "Daily Bull Flag"
    horizon = Horizon.MEDIUM
    strategy_type = StrategyType.DAILY_BULL_FLAG
    required_timeframes = ["1d"]
    primary_timeframe = "1d"

    MAX_HOLD_BARS = 15
    MIN_REL_VOL = 1.3

    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        ind = ctx.indicators.get(self.primary_timeframe)
        if ind is None or len(ind) < 60:
            return self.empty_result("Need 60+ daily bars")

        row = ind.iloc[-1]
        atr = safe_float(row.get("atr_14"))
        if atr <= 0:
            return self.empty_result("ATR unavailable")

        pole = self._find_pole(ind, atr)
        if pole is None:
            return self.empty_result("No qualifying pole in last 25 bars")

        pole_end_idx, pole_high, pole_low = pole
        pole_range = pole_high - pole_low

        flag_start = pole_end_idx + 1
        if flag_start >= len(ind) - 1:
            return self.empty_result("No flag bars between pole and current bar")
        flag_bars = ind.iloc[flag_start:-1]
        if not (3 <= len(flag_bars) <= 10):
            return self.empty_result(f"Flag length {len(flag_bars)} outside 3-10")

        flag_high = float(flag_bars["high"].max())
        flag_low = float(flag_bars["low"].min())
        flag_range = flag_high - flag_low
        if flag_range > 0.35 * pole_range:
            return self.empty_result("Flag range > 35% of pole")

        x = np.arange(len(flag_bars), dtype=float)
        slope = float(np.polyfit(x, flag_bars["high"].to_numpy(), 1)[0])
        if slope > 0.05 * pole_range / max(len(flag_bars), 1):
            return self.empty_result("Flag slope tilting up — disqualified")

        close = safe_float(row.get("close"))
        if close <= flag_high:
            return self.empty_result(f"Close {close:.2f} not above flag-high {flag_high:.2f}")
        rel_vol = safe_float(row.get("relative_volume"))
        if rel_vol < self.MIN_REL_VOL:
            return self.empty_result(f"Rel vol {rel_vol:.2f} < {self.MIN_REL_VOL}")

        # ---- Trade plan ----
        pole_38_2 = pole_high - 0.382 * pole_range
        stop = round(min(flag_low, pole_38_2) - 0.25 * atr, 2)
        if stop >= close:
            return self.empty_result("Stop above entry")

        target1 = round(close + pole_range * 0.8, 2)
        target2 = round(close + pole_range * 1.3, 2)

        # ---- Setup quality ----
        sq = 0.0
        if 4 <= len(flag_bars) <= 8:
            sq += 4
        # Pole volume vs flag volume.
        pole_bars = ind.iloc[max(0, pole_end_idx - 8):pole_end_idx + 1]
        if not pole_bars.empty:
            ratio = float(flag_bars["volume"].mean()) / max(float(pole_bars["volume"].mean()), 1.0)
            if ratio < 0.7:
                sq += 3
        if slope < 0:
            sq += 3
        pole_50 = pole_low + 0.5 * pole_range
        if (flag_bars["close"] >= pole_50).all():
            sq += 2
        if close > safe_float(row.get("sma_50")) > 0:
            sq += 2
        rsi = safe_float(row.get("rsi_14"))
        if 50 <= rsi <= 65:
            sq += 1

        sq = float(min(sq, 15.0))

        reasoning = [
            Reason(factor="pole", detail=f"Pole height ${pole_range:.2f} ({pole_low:.2f}->{pole_high:.2f}).", value=pole_range),
            Reason(factor="flag", detail=f"{len(flag_bars)}-day flag, range ${flag_range:.2f}."),
            Reason(factor="breakout", detail=f"Closed {close:.2f} above flag-high {flag_high:.2f} on rel-vol {rel_vol:.2f}.", value=close),
        ]
        rules: list[InvalidationRule] = [
            InvalidationRule(rule=f"Close back below flag-low ({flag_low:.2f})", is_time_based=False),
            InvalidationRule(rule=f"Lose pole 38.2% retrace ({pole_38_2:.2f})", is_time_based=False),
            time_stop_rule(self.MAX_HOLD_BARS, "1d"),
        ]
        features = {
            "pole_range": pole_range,
            "pole_38_2": pole_38_2,
            "flag_length": len(flag_bars),
            "flag_range": flag_range,
            "flag_high": flag_high,
            "flag_low": flag_low,
            "pole_flag_ratio": pole_range / max(flag_range, 1e-6),
            "rel_volume": rel_vol,
            "atr": atr,
            "rsi": rsi,
            "flag_slope": slope,
            "pullback_reference_label": "Flag breakout pivot",
            "pullback_reference_value": flag_high,
            "invalidation_level": min(flag_low, pole_38_2),
            "target1_type": "measured_move",
            "target1_reason": f"Measured-move target using 0.8x the flagpole ({target1:.2f}).",
            "target2_type": "measured_move_extension",
            "target2_reason": f"Extended measured move using 1.3x the flagpole ({target2:.2f}).",
        }

        return StrategyResult(
            triggered=True,
            entry=close,
            stop=stop,
            target1=target1,
            target2=target2,
            max_hold_bars=self.MAX_HOLD_BARS,
            reasoning=reasoning,
            invalidation_rules=rules,
            features=features,
            setup_quality=sq,
        )

    @staticmethod
    def _find_pole(ind: pd.DataFrame, atr: float) -> tuple[int, float, float] | None:
        """Locate the most recent flagpole: ≥ 8% AND ≥ 2×ATR over ≥ 5 bars."""
        if len(ind) < 12:
            return None
        for end_offset in range(2, min(len(ind), 25)):
            end_idx = len(ind) - 1 - end_offset
            if end_idx < 8:
                break
            for length in (5, 6, 7, 8):
                start_idx = end_idx - length + 1
                if start_idx < 0:
                    continue
                segment = ind.iloc[start_idx:end_idx + 1]
                start_close = float(segment["close"].iloc[0])
                end_close = float(segment["close"].iloc[-1])
                pct_move = (end_close - start_close) / max(start_close, 1e-9)
                abs_move = end_close - start_close
                if pct_move < 0.08 or abs_move < 2 * atr:
                    continue
                green = int((segment["close"] > segment["open"]).sum())
                if green < length // 2 + 1:
                    continue
                pole_high = float(segment["high"].max())
                pole_low = float(segment["low"].min())
                return end_idx, pole_high, pole_low
        return None


register(DailyBullFlagStrategy())
