"""M6 — Daily Demand Zone Bounce (DBR / RBR, supply/demand swing).

Mechanism
---------
The daily-timeframe analogue of S6. A multi-day base after a strong rally OR
following a sell-off becomes the institutional accumulation level. Returns to
that level — when fresh — bounce with high probability.

Implementation reuses the same ERC-departure / NRC-base detection as S6 but
calibrated for daily ranges, and uses a longer max-hold so the swing has time
to play out.

Trigger (daily)
- Find the freshest demand zone in the last 120 daily bars.
- Latest 1-3 bars: low has touched the zone.
- Latest close > zone_high on rel_vol > 1.2.
- Daily SMA-50 slope non-negative (no falling knives).

Trade plan
- Entry: latest close.
- Stop: zone_low − 0.5 × ATR_daily.
- Target1: prior 30-day swing high OR entry + 2R.
- Target2: + departure-leg measured-move.
- Max hold: 10 days.

Setup quality (0..15)
+4  departure leg > 2× ATR
+3  base 1-3 candles (tighter base, stronger zone)
+3  freshness — untouched > 1 retest > 2+
+2  daily trend up
+2  reaction candle (hammer / engulfing)
+1  zone formed within last 30 days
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
from app.services.strategies.s6_demand_zone_5m import DemandZone, DemandZone5mStrategy
from app.services.strategy_types import (
    InvalidationRule,
    Reason,
    ScanContext,
    StrategyResult,
)


class DailyDemandZoneStrategy(StrategyBaseV2):
    name = "Daily Demand Zone"
    horizon = Horizon.MEDIUM
    strategy_type = StrategyType.DAILY_DEMAND_ZONE
    required_timeframes = ["1d"]
    primary_timeframe = "1d"

    MAX_HOLD_BARS = 10
    MIN_REL_VOL = 1.2
    MIN_DEPARTURE_X_ATR = 1.5

    # Reuse the S6 detector's ERC/NRC math.
    _detector = DemandZone5mStrategy()

    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        ind = ctx.indicators.get(self.primary_timeframe)
        if ind is None or len(ind) < 60:
            return self.empty_result("Need 60+ daily bars")

        atr = safe_float(ind.iloc[-1].get("atr_14"))
        if atr <= 0:
            return self.empty_result("ATR unavailable")

        # Reuse zone detection logic from the 5m demand-zone strategy.
        zone: DemandZone | None = self._detector._find_freshest_demand_zone(ind, atr, max_lookback=120)
        if zone is None:
            return self.empty_result("No qualifying daily demand zone in last 120 bars")

        row = ind.iloc[-1]
        close = safe_float(row.get("close"))

        # Touch in last 1-3 bars.
        touch_window = ind.iloc[-3:]
        touched = bool((touch_window["low"] <= zone.zone_high).any() and (touch_window["low"] >= zone.zone_low - 0.5 * atr).any())
        if not touched:
            return self.empty_result("Latest bars haven't touched the zone")
        if close <= zone.zone_high:
            return self.empty_result(f"Close {close:.2f} not above zone-high {zone.zone_high:.2f}")

        rel_vol = safe_float(row.get("relative_volume"))
        if rel_vol < self.MIN_REL_VOL:
            return self.empty_result(f"Rel vol {rel_vol:.2f} < {self.MIN_REL_VOL}")

        # SMA-50 slope check.
        if len(ind) >= 30:
            sma_tail = ind["sma_50"].dropna().tail(20).to_numpy()
            slope = float(np.polyfit(np.arange(len(sma_tail)), sma_tail, 1)[0]) if len(sma_tail) >= 2 else 0.0
            if slope < 0:
                return self.empty_result("Daily 50 SMA slope negative — skip")

        # ---- Trade plan ----
        entry = close
        stop = round(zone.zone_low - 0.5 * atr, 2)
        if stop >= entry:
            return self.empty_result("Stop above entry")
        risk = entry - stop

        prior_30_high = float(ind["high"].iloc[-31:-3].max()) if len(ind) >= 31 else entry * 1.05
        target1 = round(max(prior_30_high, entry + 2 * risk), 2)
        target2 = round(entry + zone.departure_atr_multiple * atr * 0.8, 2)
        if target2 <= target1:
            target2 = round(target1 + risk, 2)

        # ---- Setup quality ----
        sq = 0.0
        if zone.departure_atr_multiple > 2.0:
            sq += 4
        elif zone.departure_atr_multiple > 1.5:
            sq += 2

        if zone.base_candle_count <= 3:
            sq += 3
        elif zone.base_candle_count <= 6:
            sq += 1

        if zone.times_retested == 0:
            sq += 3
        elif zone.times_retested == 1:
            sq += 1

        if close > safe_float(row.get("sma_50")) > 0:
            sq += 2
        if self._detector._is_reaction_candle(ind):
            sq += 2
        bars_since_formation = len(ind) - 1 - zone.formation_idx
        if bars_since_formation <= 30:
            sq += 1

        sq = float(min(sq, 15.0))

        reasoning = [
            Reason(factor="zone", detail=f"Daily demand zone {zone.zone_low:.2f} - {zone.zone_high:.2f} "
                                          f"(base={zone.base_candle_count} candles, departure={zone.departure_atr_multiple:.1f}× ATR)."),
            Reason(factor="freshness", detail=f"Zone retested {zone.times_retested} time(s) before this touch."),
            Reason(factor="reaction", detail=f"Reclaimed zone-high on close {close:.2f} with rel-vol {rel_vol:.2f}.", value=close),
        ]

        rules: list[InvalidationRule] = [
            InvalidationRule(rule=f"Close below zone-low ({zone.zone_low:.2f})", is_time_based=False),
            InvalidationRule(rule="Two daily closes back inside zone", is_time_based=False),
            time_stop_rule(self.MAX_HOLD_BARS, "1d"),
        ]

        features = {
            "zone_high": zone.zone_high,
            "zone_low": zone.zone_low,
            "departure_atr_multiple": zone.departure_atr_multiple,
            "base_candle_count": zone.base_candle_count,
            "times_retested": zone.times_retested,
            "bars_since_formation": bars_since_formation,
            "pullback_reference_label": "Demand zone support",
            "pullback_reference_value": zone.zone_high,
            "invalidation_level": zone.zone_low,
            "target1_type": "structure_based",
            "target1_reason": f"Target 1 is the prior 30-day swing high at {prior_30_high:.2f}.",
            "target2_type": "measured_move",
            "target2_reason": "Target 2 extends the departure leg as a measured move.",
            "rel_volume": rel_vol,
            "atr": atr,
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


register(DailyDemandZoneStrategy())
