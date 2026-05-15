"""S4 — Bull Flag Continuation (5m).

Mechanism
---------
Strong impulse leg ("flagpole") → tight 3–10 bar consolidation ("flag") →
breakout of flag-high. Works because absorption during the flag transfers
shares from weak to strong hands; the breakout draws the latecomers.

Trigger (5m)
- Pole: 5m sequence within last ~10 bars where price moved ≥ 1.5 × ATR_5m
  in ≤ 6 bars, with a majority of bars green.
- Flag: 3-10 bars after the pole where range ≤ 0.4 × pole-range and slope
  is flat or down.
- Trigger bar: first bar that closes above flag-high on rel_vol > 1.3.

Trade plan
- Entry: trigger bar close.
- Stop: lower of (flag-low, pole 50% retrace).
- Target1: entry + pole-range × 0.8 (measured-move).
- Target2: entry + pole-range × 1.5.
- Max hold: 18 5m bars.

Setup quality (0..15)
+4  flag length 4-8 bars (ideal range)
+3  flag highs descending (textbook flag tilt)
+3  pole/flag volume ratio > 2.0 (volume dries up in flag)
+2  flag stayed above pole 50% retrace
+2  trigger bar range ≥ 0.7 × ATR
+1  daily trend up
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


class BullFlag5mStrategy(StrategyBaseV2):
    name = "Bull Flag Continuation 5m"
    horizon = Horizon.SHORT
    strategy_type = StrategyType.BULL_FLAG_5M
    required_timeframes = ["5m", "1d"]
    primary_timeframe = "5m"

    MAX_HOLD_BARS = 18

    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        ind = ctx.indicators.get(self.primary_timeframe)
        if ind is None or len(ind) < 25:
            return self.empty_result("Need 25+ 5m bars")

        row = ind.iloc[-1]
        atr = safe_float(row.get("atr_14"))
        if atr <= 0:
            return self.empty_result("ATR unavailable")

        pole = self._find_pole(ind, atr)
        if pole is None:
            return self.empty_result("No qualifying pole in last 16 bars")

        pole_end_idx, pole_high, pole_low = pole
        pole_range = pole_high - pole_low

        # Flag = bars between pole_end and the trigger bar (last bar).
        flag_start = pole_end_idx + 1
        if flag_start >= len(ind) - 1:
            return self.empty_result("No flag bars between pole and current bar")
        flag_bars = ind.iloc[flag_start:-1]
        if not (3 <= len(flag_bars) <= 10):
            return self.empty_result(f"Flag length {len(flag_bars)} outside 3-10")

        flag_high = float(flag_bars["high"].max())
        flag_low = float(flag_bars["low"].min())
        flag_range = flag_high - flag_low
        if flag_range > 0.4 * pole_range:
            return self.empty_result("Flag range > 40% of pole range — too wide")

        # Slope check: flag highs flat or down (slight tilt OK).
        if len(flag_bars) >= 3:
            x = np.arange(len(flag_bars), dtype=float)
            slope = float(np.polyfit(x, flag_bars["high"].to_numpy(), 1)[0])
        else:
            slope = 0.0
        if slope > 0.05 * pole_range / max(len(flag_bars), 1):
            return self.empty_result("Flag highs sloping up — not a clean flag")

        # Trigger bar: closes above flag_high on volume.
        close = safe_float(row.get("close"))
        if close <= flag_high:
            return self.empty_result(f"Close {close:.2f} not above flag-high {flag_high:.2f}")
        rel_vol = safe_float(row.get("relative_volume"))
        if rel_vol < 1.3:
            return self.empty_result(f"Rel vol {rel_vol:.2f} < 1.3")

        # ---- Trade plan ----
        pole_50pct = pole_low + 0.5 * pole_range
        stop = round(min(flag_low, pole_50pct) - max(atr * 0.1, 0.05), 2)
        if stop >= close:
            return self.empty_result("Computed stop above entry")

        entry = close
        target1 = round(entry + pole_range * 0.8, 2)
        target2 = round(entry + pole_range * 1.5, 2)

        # ---- Setup quality ----
        sq = 0.0
        if 4 <= len(flag_bars) <= 8:
            sq += 4
        if slope < 0:
            sq += 3
        # Volume ratio: pole avg vs flag avg.
        pole_bars = ind.iloc[max(0, pole_end_idx - 5):pole_end_idx + 1]
        if not pole_bars.empty and not flag_bars.empty:
            ratio = float(pole_bars["volume"].mean()) / max(float(flag_bars["volume"].mean()), 1.0)
            if ratio > 2.0:
                sq += 3
        if flag_low > pole_50pct:
            sq += 2
        bar_range = safe_float(row.get("high")) - safe_float(row.get("low"))
        if atr > 0 and bar_range >= 0.7 * atr:
            sq += 2
        if self._daily_trend_up(ctx):
            sq += 1

        sq = float(min(sq, 15.0))

        reasoning = [
            Reason(factor="pole", detail=f"Pole height ${pole_range:.2f} ({pole_low:.2f}->{pole_high:.2f}).", value=pole_range),
            Reason(factor="flag", detail=f"Flag length {len(flag_bars)} bars, range ${flag_range:.2f}."),
            Reason(factor="breakout", detail=f"Closed {close:.2f} above flag-high {flag_high:.2f} on rel-vol {rel_vol:.2f}.", value=close),
        ]

        rules: list[InvalidationRule] = [
            InvalidationRule(rule=f"Close back below flag-low ({flag_low:.2f})", is_time_based=False),
            InvalidationRule(rule=f"Lose pole 50% retrace ({pole_50pct:.2f})", is_time_based=False),
            time_stop_rule(self.MAX_HOLD_BARS, "5m"),
        ]

        features = {
            "pole_range": pole_range,
            "flag_length": len(flag_bars),
            "flag_range": flag_range,
            "pole_flag_ratio": pole_range / max(flag_range, 1e-6),
            "rel_volume": rel_vol,
            "atr": atr,
            "flag_slope": slope,
            "rsi": safe_float(row.get("rsi_14")),
        }

        return StrategyResult(
            triggered=True,
            entry=entry,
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
        """Locate the most recent flagpole: ≥ 1.5×ATR move in ≤ 6 bars."""
        if len(ind) < 8:
            return None
        # Search ending positions from len-2 (one bar before current) backwards up to 12 bars.
        for end_offset in range(2, min(len(ind), 14)):
            end_idx = len(ind) - 1 - end_offset
            if end_idx < 5:
                break
            for length in (3, 4, 5, 6):
                start_idx = end_idx - length + 1
                if start_idx < 0:
                    continue
                segment = ind.iloc[start_idx:end_idx + 1]
                move = float(segment["close"].iloc[-1] - segment["close"].iloc[0])
                if move < 1.5 * atr:
                    continue
                # Majority green
                green = int((segment["close"] > segment["open"]).sum())
                if green < length // 2 + 1:
                    continue
                pole_high = float(segment["high"].max())
                pole_low = float(segment["low"].min())
                return end_idx, pole_high, pole_low
        return None

    @staticmethod
    def _daily_trend_up(ctx: ScanContext) -> bool:
        daily = ctx.indicators.get("1d")
        if daily is None or daily.empty:
            return False
        row = daily.iloc[-1]
        return safe_float(row.get("close")) > safe_float(row.get("ema_50")) > 0


register(BullFlag5mStrategy())
