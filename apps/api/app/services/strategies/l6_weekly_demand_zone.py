"""L6 — Weekly Demand Zone (positional DBR / RBR).

Mechanism
---------
Weekly-significance demand zones are where the largest institutional buyers
sit. They form much less frequently than daily zones, but when they get
revisited the bounce probability is the highest of any tier in the supply/
demand framework.

We use the daily timeframe with a longer lookback (252 bars ≈ 1 year) so the
zone detector sees genuinely multi-month bases rather than any 5-bar
consolidation. Quality scoring tightens base-count and freshness criteria.

Trigger (daily, with weekly-grade thresholds)
- Demand zone formed in last 252 bars:
  - departure leg ≥ 2 × ATR_daily (i.e. an ERC strong enough to constitute
    a weekly impulse)
  - base 1-6 NRC daily candles
- Latest 1-3 bars: low has touched the zone.
- Latest close > zone_high on rel_vol > 1.3.
- close > sma_200 (long-term filter).
- 200 SMA slope ≥ 0.

Trade plan
- Entry: latest close.
- Stop: zone_low − 0.75 × ATR_daily (wider for weekly entries).
- Target1: prior 6-month high.
- Target2: + 1.5 × departure measured-move.
- Max hold: 40 days.

Setup quality (0..15)
+5  departure leg > 3× ATR (true weekly impulse — premium)
+3  base 1-3 candles
+3  freshness — untouched zone
+2  daily trend up (close > sma_50 > sma_200)
+1  reaction candle (hammer / engulfing)
+1  zone is at least 30 bars old (settled, not freshly formed)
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


class WeeklyDemandZoneStrategy(StrategyBaseV2):
    name = "Weekly Demand Zone"
    horizon = Horizon.LONG
    strategy_type = StrategyType.WEEKLY_DEMAND_ZONE
    required_timeframes = ["1d"]
    primary_timeframe = "1d"

    MAX_HOLD_BARS = 40
    MIN_REL_VOL = 1.3
    _detector = DemandZone5mStrategy()

    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        ind = ctx.indicators.get(self.primary_timeframe)
        if ind is None or len(ind) < 252:
            return self.empty_result("Need 252+ daily bars")

        atr = safe_float(ind.iloc[-1].get("atr_14"))
        if atr <= 0:
            return self.empty_result("ATR unavailable")

        zone: DemandZone | None = self._detector._find_freshest_demand_zone(ind, atr, max_lookback=252)
        if zone is None or zone.departure_atr_multiple < 2.0:
            return self.empty_result("No weekly-grade demand zone (≥ 2× ATR departure) in last 252 bars")

        row = ind.iloc[-1]
        close = safe_float(row.get("close"))
        sma_200 = safe_float(row.get("sma_200"))
        if sma_200 <= 0 or close <= sma_200:
            return self.empty_result("Close not above sma_200 — skip weekly DZ")

        slope_200 = float(np.polyfit(np.arange(30), ind["sma_200"].dropna().tail(30).to_numpy(), 1)[0])
        if slope_200 < 0:
            return self.empty_result("200 SMA slope negative")

        # Touch + reclaim.
        touch_window = ind.iloc[-3:]
        touched = bool((touch_window["low"] <= zone.zone_high).any() and (touch_window["low"] >= zone.zone_low - 0.75 * atr).any())
        if not touched:
            return self.empty_result("Latest bars haven't touched the weekly zone")
        if close <= zone.zone_high:
            return self.empty_result(f"Close {close:.2f} below zone-high {zone.zone_high:.2f}")

        rel_vol = safe_float(row.get("relative_volume"))
        if rel_vol < self.MIN_REL_VOL:
            return self.empty_result(f"Rel vol {rel_vol:.2f} < {self.MIN_REL_VOL}")

        # ---- Trade plan ----
        entry = close
        stop = round(zone.zone_low - 0.75 * atr, 2)
        if stop >= entry:
            return self.empty_result("Stop above entry")
        risk = entry - stop

        prior_6mo_high = float(ind["high"].iloc[-126:].max()) if len(ind) >= 126 else entry * 1.05
        target1 = round(max(prior_6mo_high, entry + 2 * risk), 2)
        target2 = round(entry + zone.departure_atr_multiple * atr * 1.5, 2)
        if target2 <= target1:
            target2 = round(target1 + 1.5 * risk, 2)

        # ---- Setup quality ----
        sq = 0.0
        if zone.departure_atr_multiple > 3.0:
            sq += 5
        elif zone.departure_atr_multiple > 2.0:
            sq += 3

        if zone.base_candle_count <= 3:
            sq += 3
        elif zone.base_candle_count <= 6:
            sq += 1

        if zone.times_retested == 0:
            sq += 3
        elif zone.times_retested == 1:
            sq += 1

        sma_50 = safe_float(row.get("sma_50"))
        if close > sma_50 > sma_200 > 0:
            sq += 2

        if self._detector._is_reaction_candle(ind):
            sq += 1

        bars_since_formation = len(ind) - 1 - zone.formation_idx
        if bars_since_formation >= 30:
            sq += 1

        sq = float(min(sq, 15.0))

        reasoning = [
            Reason(factor="weekly_zone", detail=f"Weekly demand zone {zone.zone_low:.2f}-{zone.zone_high:.2f} "
                                                  f"(base={zone.base_candle_count}, departure={zone.departure_atr_multiple:.1f}× ATR)."),
            Reason(factor="freshness", detail=f"Zone retested {zone.times_retested} time(s) before this touch."),
            Reason(factor="trend_filter", detail=f"Close {close:.2f} above 200 SMA ({sma_200:.2f}); slope positive."),
            Reason(factor="reaction", detail=f"Reclaim close on rel-vol {rel_vol:.2f}."),
        ]
        rules: list[InvalidationRule] = [
            InvalidationRule(rule=f"Daily close below zone-low ({zone.zone_low:.2f})", is_time_based=False),
            InvalidationRule(rule="Two consecutive daily closes back inside zone", is_time_based=False),
            time_stop_rule(self.MAX_HOLD_BARS, "1d"),
        ]
        features = {
            "zone_high": zone.zone_high,
            "zone_low": zone.zone_low,
            "departure_atr_multiple": zone.departure_atr_multiple,
            "base_candle_count": zone.base_candle_count,
            "times_retested": zone.times_retested,
            "bars_since_formation": bars_since_formation,
            "rel_volume": rel_vol,
            "sma_200": sma_200,
            "sma_200_slope": slope_200,
            "atr": atr,
            "rsi": safe_float(row.get("rsi_14")),
            "pullback_reference_label": "Weekly demand zone support",
            "pullback_reference_value": zone.zone_high,
            "invalidation_level": zone.zone_low,
            "target1_type": "structure_based" if prior_6mo_high >= entry + 2 * risk else "risk_multiple",
            "target1_reason": (
                f"First target leans on the prior 6-month high at {target1:.2f}."
                if prior_6mo_high >= entry + 2 * risk
                else f"Fallback 2R weekly bounce objective at {target1:.2f}."
            ),
            "target2_type": "measured_move_extension",
            "target2_reason": f"Extended measured move using 1.5x the departure impulse ({target2:.2f}).",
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


register(WeeklyDemandZoneStrategy())
