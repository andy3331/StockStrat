"""M2 — Volatility Contraction Breakout (NR7 + Bollinger squeeze).

Mechanism
---------
Volatility is mean-reverting. Periods of compression (NR7, BB-width at lows)
are followed by expansion. Combined with prior-trend bias, the expansion
direction is predictable.

Trigger (daily)
- Past 7 bars: each ATR(7-bar mean) reading below 30-day median ATR.
- Latest bar's range = the smallest of the last 7 (NR7).
- Bollinger band width at 6-month low.
- Latest close > prior 7-bar high on rel_volume > 1.5.

Trade plan
- Entry: latest close.
- Stop: lower of (7-bar low − 0.25 × ATR, lower BB).
- Target1: prior 30-day swing high; if no clear swing, entry + 2R.
- Target2: entry + 3.5R.
- Max hold: 10 days.

Setup quality (0..15)
+4  BB width vs 252-day percentile < 10
+3  base length 10-25 bars, slope flat or up
+3  daily MACD histogram crossed positive in last 3 bars
+2  trigger bar close > BB upper band
+2  sector RS positive (deferred — needs sector data)
+1  trigger bar volume > 200% of base avg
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


class VolatilityContractionBreakoutStrategy(StrategyBaseV2):
    name = "Volatility Contraction Breakout"
    horizon = Horizon.MEDIUM
    strategy_type = StrategyType.VOLATILITY_CONTRACTION_BREAKOUT
    required_timeframes = ["1d"]
    primary_timeframe = "1d"

    MAX_HOLD_BARS = 10

    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        ind = ctx.indicators.get(self.primary_timeframe)
        if ind is None or len(ind) < 260:
            return self.empty_result("Need 260+ daily bars")

        row = ind.iloc[-1]
        close = safe_float(row.get("close"))

        # Compression check: each of last 7 bars' ATR < 30-day median ATR.
        atr_series = ind["atr_14"].dropna()
        if len(atr_series) < 30:
            return self.empty_result("ATR series too short")
        median_atr_30 = float(atr_series.tail(30).median())
        last_7_atr = atr_series.tail(7)
        if not (last_7_atr < median_atr_30).all():
            return self.empty_result("Last 7 ATR readings not all below 30-day median")

        # NR7
        ranges = ind["high"].tail(7) - ind["low"].tail(7)
        if float(ranges.iloc[-1]) > float(ranges.iloc[:-1].min()):
            return self.empty_result("Latest bar not the smallest range of last 7")

        # BB width at 6-month low.
        bb_width = ind["bb_width_20"].dropna()
        if len(bb_width) < 130:
            return self.empty_result("Not enough BB-width history (need ~6 months)")
        bb_now = float(bb_width.iloc[-1])
        bb_min_6mo = float(bb_width.tail(126).min())
        if bb_now > bb_min_6mo * 1.05:
            return self.empty_result("BB width not at 6-month low")

        # Trigger: close > prior 7-bar high.
        prior_7_high = float(ind["high"].iloc[-8:-1].max())
        if close <= prior_7_high:
            return self.empty_result(f"Close {close:.2f} not above prior 7-bar high {prior_7_high:.2f}")

        rel_vol = safe_float(row.get("relative_volume"))
        if rel_vol < 1.5:
            return self.empty_result(f"Rel volume {rel_vol:.2f} < 1.5")

        # ---- Trade plan ----
        seven_bar_low = float(ind["low"].iloc[-8:-1].min())
        atr = safe_float(row.get("atr_14"))
        bb_lower = safe_float(row.get("bb_lower_20"))
        stop = round(min(seven_bar_low - 0.25 * atr, bb_lower), 2)
        if stop >= close or stop <= 0:
            return self.empty_result("Stop above entry or invalid")
        risk = close - stop

        prior_30_high = float(ind["high"].iloc[-31:-1].max())
        target1 = round(max(prior_30_high, close + 2 * risk), 2)
        target2 = round(close + 3.5 * risk, 2)

        # ---- Setup quality ----
        sq = 0.0
        bb_pct = float(((bb_width.tail(252) <= bb_now).sum() / min(252, len(bb_width))) * 100)
        if bb_pct < 10:
            sq += 4

        # Base length / slope from rolling-20 close.
        base = ind["close"].iloc[-25:-1]
        if len(base) >= 10:
            x = np.arange(len(base), dtype=float)
            slope = float(np.polyfit(x, base.to_numpy(), 1)[0])
            base_pct_range = float((base.max() - base.min()) / max(base.mean(), 1e-9))
            if base_pct_range < 0.10 and slope >= 0:
                sq += 3

        # MACD histogram crossed positive in last 3 bars.
        hist = ind["macd_hist"].iloc[-4:].to_numpy()
        if len(hist) >= 4 and any(hist[i - 1] <= 0 < hist[i] for i in range(1, len(hist))):
            sq += 3

        bb_upper = safe_float(row.get("bb_upper_20"))
        if close > bb_upper:
            sq += 2

        base_avg_volume = float(ind["volume"].iloc[-25:-1].mean()) if len(ind) >= 25 else 0
        if base_avg_volume > 0 and safe_float(row.get("volume")) > 2.0 * base_avg_volume:
            sq += 1

        sq = float(min(sq, 15.0))

        reasoning = [
            Reason(factor="compression", detail=f"NR7 with BB width at 6-mo low ({bb_pct:.1f}th pct)."),
            Reason(factor="breakout", detail=f"Close {close:.2f} > prior 7-bar high {prior_7_high:.2f} on rel-vol {rel_vol:.2f}."),
            Reason(factor="atr_squeeze", detail=f"7-bar ATR all below 30-day median ({median_atr_30:.2f})."),
        ]

        rules: list[InvalidationRule] = [
            InvalidationRule(rule=f"Close back inside 7-bar range below {prior_7_high:.2f}", is_time_based=False),
            InvalidationRule(rule=f"Break below {seven_bar_low:.2f}", is_time_based=False),
            time_stop_rule(self.MAX_HOLD_BARS, "1d"),
        ]

        features = {
            "bb_width": bb_now,
            "bb_width_percentile_252d": bb_pct,
            "atr": atr,
            "median_atr_30d": median_atr_30,
            "prior_7_high": prior_7_high,
            "seven_bar_low": seven_bar_low,
            "bb_lower": bb_lower,
            "rel_volume": rel_vol,
            "rsi": safe_float(row.get("rsi_14")),
            "macd_hist": safe_float(row.get("macd_hist")),
            "pullback_reference_label": "7-bar breakout pivot",
            "pullback_reference_value": prior_7_high,
            "invalidation_level": seven_bar_low,
            "target1_type": "structure_based" if prior_30_high >= close + 2 * risk else "risk_multiple",
            "target1_reason": (
                f"First target leans on the prior 30-day swing high at {target1:.2f}."
                if prior_30_high >= close + 2 * risk
                else f"Fallback 2R volatility expansion target at {target1:.2f}."
            ),
            "target2_type": "risk_multiple",
            "target2_reason": f"Extended expansion objective at 3.5R ({target2:.2f}).",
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


register(VolatilityContractionBreakoutStrategy())
