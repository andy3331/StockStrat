"""M3 — RSI Reset in Uptrend.

Mechanism
---------
In trending markets RSI doesn't reach oversold; it cycles between ~40 and ~70.
A pullback that resets RSI to 38–52 then turns up is a high-quality re-entry
into the established trend.

Trigger (daily)
- close > sma_50 > sma_200 (uptrend confirmed).
- 3-8 bars ago: RSI_14 dipped into [38, 52] (the reset zone).
- During the reset, every bar held above sma_50 on closing basis.
- Latest bar: RSI_14 turned up vs prior bar AND close > prior bar's high.

Trade plan
- Entry: latest close.
- Stop: reset-zone low − 0.5 × ATR.
- Target1: prior swing high (last 30 bars) OR entry + 2R.
- Target2: entry + 3R.
- Max hold: 8 days.

Setup quality (0..15)
+4  reset depth: lower RSI bound — closer to 40 = stronger signal
+3  reset duration 3-6 bars
+3  pullback volume declined vs trend volume
+2  price made a higher-low vs prior swing low
+2  trigger bar close > 5-bar midpoint
+1  20 EMA still rising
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


class RsiResetStrategy(StrategyBaseV2):
    name = "RSI Reset"
    horizon = Horizon.MEDIUM
    strategy_type = StrategyType.RSI_RESET
    required_timeframes = ["1d"]
    primary_timeframe = "1d"

    MAX_HOLD_BARS = 8

    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        ind = ctx.indicators.get(self.primary_timeframe)
        if ind is None or len(ind) < 220:
            return self.empty_result("Need 220+ daily bars")

        row = ind.iloc[-1]
        prev = ind.iloc[-2]
        close = safe_float(row.get("close"))
        sma_50 = safe_float(row.get("sma_50"))
        sma_200 = safe_float(row.get("sma_200"))
        rsi = safe_float(row.get("rsi_14"))
        rsi_prev = safe_float(prev.get("rsi_14"))

        if not (close > sma_50 > sma_200 > 0):
            return self.empty_result("Not in confirmed uptrend (close > 50 > 200)")
        if rsi <= rsi_prev:
            return self.empty_result(f"RSI not turning up ({rsi:.1f} <= {rsi_prev:.1f})")
        if close <= safe_float(prev.get("high")):
            return self.empty_result("Latest close below prior bar's high")

        # Look back 3-8 bars: was there a reset to 38..52?
        reset_window = ind.iloc[-9:-2]
        reset_min_rsi = float(reset_window["rsi_14"].min()) if not reset_window.empty else 100.0
        if not (38 <= reset_min_rsi <= 52):
            return self.empty_result(f"Reset RSI low {reset_min_rsi:.1f} not in [38, 52]")

        # Held above sma_50 every bar during reset.
        if not (reset_window["close"] >= reset_window["sma_50"]).all():
            return self.empty_result("Reset window had a close below sma_50")

        # ---- Trade plan ----
        atr = safe_float(row.get("atr_14"))
        reset_low = float(reset_window["low"].min())
        stop = round(reset_low - 0.5 * atr, 2)
        if stop >= close:
            return self.empty_result("Computed stop above entry")
        risk = close - stop
        prior_swing_high = float(ind["high"].iloc[-30:-1].max())
        target1 = round(max(prior_swing_high, close + 2 * risk), 2)
        target2 = round(close + 3 * risk, 2)

        # ---- Setup quality ----
        sq = 0.0
        if reset_min_rsi <= 42:
            sq += 4
        elif reset_min_rsi <= 47:
            sq += 2

        reset_duration = int((reset_window["rsi_14"] <= 52).sum())
        if 3 <= reset_duration <= 6:
            sq += 3

        # Pullback volume declined vs prior trend volume.
        if len(ind) >= 16:
            trend_vol = float(ind["volume"].iloc[-16:-9].mean())
            reset_vol = float(reset_window["volume"].mean())
            if trend_vol > 0 and reset_vol < 0.85 * trend_vol:
                sq += 3

        # Higher low check.
        prior_swing_low = float(ind["low"].iloc[-30:-9].min()) if len(ind) >= 30 else reset_low
        if reset_low > prior_swing_low:
            sq += 2

        # Trigger bar close > 5-bar midpoint.
        five_bar_mid = float((ind["high"].iloc[-5:].max() + ind["low"].iloc[-5:].min()) / 2)
        if close > five_bar_mid:
            sq += 2

        # 20 EMA still rising.
        ema_series = ind["ema_20"].dropna().tail(10)
        if len(ema_series) >= 5:
            slope = float(np.polyfit(np.arange(len(ema_series)), ema_series.to_numpy(), 1)[0])
            if slope > 0:
                sq += 1

        sq = float(min(sq, 15.0))

        reasoning = [
            Reason(factor="trend", detail=f"Uptrend intact: close {close:.2f} > 50SMA {sma_50:.2f} > 200SMA {sma_200:.2f}."),
            Reason(factor="rsi_reset", detail=f"RSI dipped to {reset_min_rsi:.1f} during reset window."),
            Reason(factor="rsi_turn", detail=f"RSI turned up: {rsi_prev:.1f} -> {rsi:.1f}.", value=rsi),
            Reason(factor="trigger", detail=f"Closed {close:.2f} above prior bar's high."),
        ]

        rules: list[InvalidationRule] = [
            InvalidationRule(rule="RSI in reset zone for >10 bars (degrading trend)", is_time_based=True),
            InvalidationRule(rule=f"Close below 50 SMA ({sma_50:.2f})", is_time_based=False),
            time_stop_rule(self.MAX_HOLD_BARS, "1d"),
        ]

        features = {
            "rsi": rsi,
            "rsi_reset_min": reset_min_rsi,
            "reset_duration_bars": reset_duration,
            "atr": atr,
            "sma_50": sma_50,
            "sma_200": sma_200,
            "ema_20": safe_float(row.get("ema_20")),
            "reset_low": reset_low,
            "prior_swing_high": prior_swing_high,
            "pullback_reference_label": "RSI reset support zone",
            "pullback_reference_value": reset_low,
            "invalidation_level": sma_50,
            "target1_type": "structure_based" if prior_swing_high >= close + 2 * risk else "risk_multiple",
            "target1_reason": (
                f"First target leans on the prior 30-bar swing high at {target1:.2f}."
                if prior_swing_high >= close + 2 * risk
                else f"Fallback 2R continuation target at {target1:.2f}."
            ),
            "target2_type": "risk_multiple",
            "target2_reason": f"Stretch target at 3R ({target2:.2f}).",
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


register(RsiResetStrategy())
