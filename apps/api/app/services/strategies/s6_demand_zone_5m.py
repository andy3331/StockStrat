"""S6 — Demand Zone Reaction (5m), supply/demand framework.

Mechanism (Sam Seiden / institutional supply/demand)
----------------------------------------------------
A "demand zone" is the basing area where strong buyers absorbed supply before
price rallied hard away. The strongest zones come from a steep rally that
leaves a small base behind (DBR — Drop-Base-Rally — or RBR — Rally-Base-Rally).
When price returns to the zone, the same institutional buyers tend to step in
again, producing the bounce.

Detection
---------
- ERC departure: an Extended Range Candle (body ≥ 75% of range) that closed
  green and exceeded 1.5 × ATR_5m of upward move.
- Base: 1-6 NRC (Narrow Range Candle, body ≤ 50%) bars immediately preceding
  the ERC, all overlapping the same price area.
- Zone = (high of base, low of base).
- Untouched: price has NOT traded back into the zone since formation.

Trigger
- Latest 1-3 bars: low has touched the zone.
- Latest bar: closes back above zone-high on rel_volume > 1.2 — the reaction.
- Daily trend non-bearish (close > sma_50 OR sma_50 slope ≥ 0).

Trade plan
- Entry: reaction bar close.
- Stop: zone-low − 0.5 × ATR_5m.
- Target1: prior 5m swing high (last 30 bars).
- Target2: + measured-move from departure leg.
- Max hold: 24 5m bars (~2h).

Setup quality (0..15) — Seiden's three odds enhancers + extras
+4  departure strength: leg-out > 2 × ATR_5m
+3  base candle count 1-3 (tighter base = stronger zone); 4-6 = +1
+3  freshness: untouched zone scores full; 1 retest = 1; 2+ = 0
+2  reaction candle quality (hammer or bullish engulfing)
+2  daily trend up (close > sma_50)
+1  zone formed within last 30 bars (recent, still hot)
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from app.models.enums import Horizon, StrategyType
from app.services.strategies import register
from app.services.strategies.base import (
    StrategyBaseV2,
    candle_close_location,
    safe_float,
    time_stop_rule,
)
from app.services.strategy_types import (
    InvalidationRule,
    Reason,
    ScanContext,
    StrategyResult,
)


@dataclass(frozen=True)
class DemandZone:
    """A detected demand zone."""

    zone_high: float
    zone_low: float
    departure_atr_multiple: float    # how many ATRs the departure leg moved
    base_candle_count: int           # 1..6
    formation_idx: int               # bar index where the ERC departure occurred
    times_retested: int              # touches of the zone since formation, excluding latest


class DemandZone5mStrategy(StrategyBaseV2):
    name = "Demand Zone Reaction 5m"
    horizon = Horizon.SHORT
    strategy_type = StrategyType.DEMAND_ZONE_5M
    required_timeframes = ["5m", "1d"]
    primary_timeframe = "5m"

    MAX_HOLD_BARS = 24
    ERC_BODY_PCT = 0.75
    NRC_BODY_PCT = 0.50
    MIN_DEPARTURE_X_ATR = 1.5
    MIN_REL_VOL = 1.2

    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        ind = ctx.indicators.get(self.primary_timeframe)
        if ind is None or len(ind) < 40:
            return self.empty_result("Need 40+ 5m bars")

        atr = safe_float(ind.iloc[-1].get("atr_14"))
        if atr <= 0:
            return self.empty_result("ATR unavailable")

        zone = self._find_freshest_demand_zone(ind, atr, max_lookback=120)
        if zone is None:
            return self.empty_result("No qualifying demand zone in last 120 bars")

        row = ind.iloc[-1]
        close = safe_float(row.get("close"))
        low = safe_float(row.get("low"))

        # Has the latest 1-3 bars touched the zone?
        touch_window = ind.iloc[-3:]
        touched = bool((touch_window["low"] <= zone.zone_high).any() and (touch_window["low"] >= zone.zone_low - 0.5 * atr).any())
        if not touched:
            return self.empty_result("Latest bars haven't touched the zone")

        if close <= zone.zone_high:
            return self.empty_result(f"Close {close:.2f} not back above zone-high {zone.zone_high:.2f}")

        rel_vol = safe_float(row.get("relative_volume"))
        if rel_vol < self.MIN_REL_VOL:
            return self.empty_result(f"Rel vol {rel_vol:.2f} < {self.MIN_REL_VOL}")

        # HTF non-bearish bias.
        daily = ctx.indicators.get("1d")
        if daily is not None and not daily.empty:
            d_row = daily.iloc[-1]
            d_close = safe_float(d_row.get("close"))
            d_sma_50 = safe_float(d_row.get("sma_50"))
            if d_sma_50 > 0 and d_close < d_sma_50:
                # Tolerate if 50 SMA slope is non-negative.
                if len(daily) >= 30:
                    slope = float(np.polyfit(np.arange(20), daily["sma_50"].dropna().tail(20).to_numpy(), 1)[0])
                    if slope < 0:
                        return self.empty_result("Daily trend bearish — skip demand-zone long")

        # ---- Trade plan ----
        entry = close
        stop = round(zone.zone_low - max(atr * 0.5, 0.10), 2)
        if stop >= entry:
            return self.empty_result("Stop above entry — zone too far from price")

        # Target1: prior 5m swing high (last 30 bars excluding current/touch).
        lookback = ind.iloc[max(0, len(ind) - 33):-3]
        prior_swing_high = float(lookback["high"].max()) if not lookback.empty else entry * 1.01
        target1 = round(max(prior_swing_high, entry + (entry - stop) * 1.5), 2)
        # Target2: + measured-move from departure leg (zone_low + 1.5 × ATR×depart).
        target2 = round(entry + zone.departure_atr_multiple * atr * 0.8, 2)
        if target2 <= target1:
            target2 = round(target1 + (entry - stop), 2)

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

        if self._is_reaction_candle(ind):
            sq += 2

        if daily is not None and not daily.empty:
            d_row = daily.iloc[-1]
            if safe_float(d_row.get("close")) > safe_float(d_row.get("sma_50")) > 0:
                sq += 2

        bars_since_formation = len(ind) - 1 - zone.formation_idx
        if bars_since_formation <= 30:
            sq += 1

        sq = float(min(sq, 15.0))

        reasoning = [
            Reason(factor="zone", detail=f"Demand zone {zone.zone_low:.2f} - {zone.zone_high:.2f} "
                                          f"(base={zone.base_candle_count} candles, departure={zone.departure_atr_multiple:.1f}× ATR)."),
            Reason(factor="freshness", detail=f"Zone retested {zone.times_retested} time(s) before this touch."),
            Reason(factor="reaction", detail=f"Reclaimed zone-high on close {close:.2f} with rel-vol {rel_vol:.2f}.", value=close),
        ]

        rules: list[InvalidationRule] = [
            InvalidationRule(rule=f"Close below zone-low ({zone.zone_low:.2f})", is_time_based=False),
            InvalidationRule(rule=f"Two consecutive bars below zone-high ({zone.zone_high:.2f})", is_time_based=False),
            time_stop_rule(self.MAX_HOLD_BARS, "5m"),
        ]

        features = {
            "zone_high": zone.zone_high,
            "zone_low": zone.zone_low,
            "zone_height": zone.zone_high - zone.zone_low,
            "departure_atr_multiple": zone.departure_atr_multiple,
            "base_candle_count": zone.base_candle_count,
            "times_retested": zone.times_retested,
            "bars_since_formation": bars_since_formation,
            "rel_volume": rel_vol,
            "atr": atr,
            "close_location": candle_close_location(row),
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

    # ---- detection helpers ----

    def _find_freshest_demand_zone(
        self, ind: pd.DataFrame, atr: float, max_lookback: int
    ) -> DemandZone | None:
        """Scan recent bars for the freshest valid DBR / RBR demand zone."""
        end_idx = len(ind) - 4    # ignore the most recent 3 bars (those are the touch)
        start_idx = max(2, len(ind) - 1 - max_lookback)

        zones: list[DemandZone] = []
        i = end_idx
        while i >= start_idx:
            row = ind.iloc[i]
            if not self._is_erc(row, atr):
                i -= 1
                continue
            # Departure from the bar prior to ERC.
            departure_low = float(ind.iloc[i - 1]["low"])
            departure_close = safe_float(row.get("close"))
            departure_open = safe_float(row.get("open"))
            if departure_close <= departure_open:    # ERC must be GREEN to be a demand departure
                i -= 1
                continue
            departure_height = departure_close - departure_low
            if departure_height < self.MIN_DEPARTURE_X_ATR * atr:
                i -= 1
                continue

            # Base: 1..6 NRC bars immediately before the ERC.
            base_start = i - 1
            base_count = 0
            base_low_acc = float("inf")
            base_high_acc = float("-inf")
            j = base_start
            while j >= 0 and base_count < 6:
                base_row = ind.iloc[j]
                if not self._is_nrc(base_row, atr):
                    break
                base_count += 1
                base_low_acc = min(base_low_acc, float(base_row["low"]))
                base_high_acc = max(base_high_acc, float(base_row["high"]))
                j -= 1
            if base_count < 1:
                i -= 1
                continue

            zone_low = base_low_acc
            zone_high = base_high_acc

            # Count subsequent retests of the zone before "now".
            after = ind.iloc[i + 1: -3] if i + 1 < len(ind) - 3 else ind.iloc[0:0]
            if not after.empty:
                # A retest = bar low entered the zone interior.
                retests = int(((after["low"] <= zone_high) & (after["low"] >= zone_low)).sum())
            else:
                retests = 0

            zones.append(
                DemandZone(
                    zone_high=zone_high,
                    zone_low=zone_low,
                    departure_atr_multiple=departure_height / atr,
                    base_candle_count=base_count,
                    formation_idx=i,
                    times_retested=retests,
                )
            )
            i = j  # continue scanning before the base

        if not zones:
            return None
        # Return the FRESHEST (most recent) qualifying zone — that's the one
        # being touched now.
        return zones[0]

    @staticmethod
    def _is_erc(row: pd.Series, atr: float) -> bool:
        high = safe_float(row.get("high"))
        low = safe_float(row.get("low"))
        open_ = safe_float(row.get("open"))
        close = safe_float(row.get("close"))
        rng = max(high - low, 1e-9)
        body = abs(close - open_)
        return body / rng >= 0.75 and rng >= 0.5 * atr

    @staticmethod
    def _is_nrc(row: pd.Series, atr: float) -> bool:
        high = safe_float(row.get("high"))
        low = safe_float(row.get("low"))
        open_ = safe_float(row.get("open"))
        close = safe_float(row.get("close"))
        rng = max(high - low, 1e-9)
        body = abs(close - open_)
        return body / rng <= 0.50 and rng <= atr

    @staticmethod
    def _is_reaction_candle(ind: pd.DataFrame) -> bool:
        """Hammer or bullish engulfing on the latest bar."""
        if len(ind) < 2:
            return False
        row = ind.iloc[-1]
        prev = ind.iloc[-2]
        open_, close = safe_float(row.get("open")), safe_float(row.get("close"))
        high, low = safe_float(row.get("high")), safe_float(row.get("low"))
        body = abs(close - open_)
        rng = max(high - low, 1e-9)
        lower_wick = min(open_, close) - low
        is_hammer = lower_wick > 2 * body and (high - max(open_, close)) < body and close >= open_
        prev_open, prev_close = safe_float(prev.get("open")), safe_float(prev.get("close"))
        is_engulf = (
            prev_close < prev_open
            and close > open_
            and close >= prev_open
            and open_ <= prev_close
        )
        return bool(is_hammer or is_engulf)


register(DemandZone5mStrategy())
