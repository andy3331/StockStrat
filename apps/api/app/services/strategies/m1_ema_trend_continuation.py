"""M1 — EMA Trend Continuation (Pullback to 20 EMA on daily).

Mechanism
---------
In strong uptrends, pullbacks to the 20 EMA are buyable. The 50 EMA filter
keeps you out of weak trends; the ADX gate avoids dead chop.

Trigger (daily)
- close > ema_20 > ema_50 > sma_200 (full alignment).
- ADX(14) > 20.
- Last 1-4 bars: a pullback that touched within 0.5 × ATR of 20 EMA AND
  closed >= 20 EMA on each pullback bar.
- Latest bar: close > prior day's high (the trigger).

Trade plan
- Entry: latest close.
- Stop: lower of (pullback low − 0.5 × ATR, 20 EMA − ATR).
- Target1: prior swing high (last 30 bars) OR entry + 2R.
- Target2: entry + 3R.
- Max hold: 5 days.

Setup quality (0..15)
+4  ADX 20-35 (trending but not climactic; >40 penalized)
+3  pullback length 2-5 bars
+3  pullback low > ema_50 (didn't damage trend)
+2  volume on pullback < volume on prior advance
+2  trigger bar close in top 30% of range
+1  no earnings within next 5 sessions  (deferred until earnings provider)
"""
from __future__ import annotations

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


class EmaTrendContinuationStrategy(StrategyBaseV2):
    name = "EMA Trend Continuation"
    horizon = Horizon.MEDIUM
    strategy_type = StrategyType.EMA_TREND_CONTINUATION
    required_timeframes = ["1d"]
    primary_timeframe = "1d"

    MAX_HOLD_BARS = 5
    MIN_ADX = 20

    @staticmethod
    def _slope_positive(series: pd.Series, lookback: int = 3) -> bool:
        sample = series.dropna().tail(lookback)
        if len(sample) < 2:
            return False
        return bool(sample.iloc[-1] > sample.iloc[0])

    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        ind = ctx.indicators.get(self.primary_timeframe)
        if ind is None or len(ind) < 220:
            return self.empty_result("Need 220+ daily bars")

        row = ind.iloc[-1]
        close = safe_float(row.get("close"))
        ema_20 = safe_float(row.get("ema_20"))
        ema_50 = safe_float(row.get("ema_50"))
        sma_200 = safe_float(row.get("sma_200"))
        adx = safe_float(row.get("adx_14"))
        atr = safe_float(row.get("atr_14"))

        if not (close > ema_20 > ema_50 > sma_200 > 0):
            return self.empty_result("Daily trend not fully aligned (close > 20 > 50 > 200)")
        if adx < self.MIN_ADX:
            return self.empty_result(f"ADX {adx:.1f} < {self.MIN_ADX}")

        # Pullback in last 1-4 bars: any bar whose low came within 0.5 × ATR of 20 EMA.
        last_5 = ind.iloc[-5:]
        pullback_window = last_5.iloc[:-1]   # exclude the trigger bar
        if pullback_window.empty:
            return self.empty_result("Insufficient bars for pullback window")
        touched_ema = pullback_window["low"] <= (pullback_window["ema_20"] + 0.5 * atr)
        held_above = pullback_window["close"] >= pullback_window["ema_20"]
        pullback_count = int((touched_ema & held_above).sum())
        if pullback_count < 1:
            return self.empty_result("No qualifying pullback to 20 EMA in last 4 bars")

        # Trigger bar must close above prior day's high.
        if close <= safe_float(ind.iloc[-2].get("high")):
            return self.empty_result("Latest bar didn't close above prior day's high")

        # ---- Trade plan ----
        pullback_low = float(pullback_window["low"].min())
        stop = round(min(pullback_low - 0.5 * atr, ema_20 - atr), 2)
        if stop >= close:
            return self.empty_result("Computed stop above entry")
        risk = close - stop

        prior_swing_high = float(ind["high"].iloc[-30:-1].max()) if len(ind) >= 30 else close
        target1_from_r = close + 2 * risk
        target1 = round(max(prior_swing_high, target1_from_r), 2)
        target2 = round(close + 3 * risk, 2)
        entry = close
        target1_uses_structure = prior_swing_high >= target1_from_r
        ema20_slope_positive = self._slope_positive(ind["ema_20"])
        ema50_slope_positive = self._slope_positive(ind["ema_50"])
        close_location = candle_close_location(row)

        # ---- Setup quality ----
        sq = 0.0
        if 20 <= adx <= 35:
            sq += 4
        elif 35 < adx <= 40:
            sq += 2
        if 2 <= pullback_count <= 5:
            sq += 3
        if pullback_low > ema_50:
            sq += 3
        # Volume comparison: pullback avg vs prior 5-bar advance avg.
        volume_contracted = False
        if len(ind) >= 12:
            prior_advance = ind.iloc[-12:-7]
            pullback_volume = float(pullback_window["volume"].mean())
            prior_volume = float(prior_advance["volume"].mean())
            if prior_volume > 0 and pullback_volume < 0.85 * prior_volume:
                volume_contracted = True
                sq += 2
        if close_location >= 0.7:
            sq += 2
        # +1 reserved for earnings filter once provider is wired.

        sq = float(min(sq, 15.0))

        reasoning = [
            Reason(factor="trend_align", detail=f"Close {close:.2f} > 20EMA {ema_20:.2f} > 50EMA {ema_50:.2f} > 200SMA {sma_200:.2f}."),
            Reason(factor="adx", detail=f"ADX {adx:.1f} indicates a real trend.", value=adx),
            Reason(factor="pullback", detail=f"{pullback_count} qualifying pullback bar(s) tested 20 EMA."),
            Reason(factor="trigger", detail=f"Closed {close:.2f} above prior day's high."),
        ]

        rules: list[InvalidationRule] = [
            InvalidationRule(rule=f"Daily close below 20 EMA ({ema_20:.2f})", is_time_based=False),
            InvalidationRule(rule="20 EMA loses upward slope", is_time_based=False),
            time_stop_rule(self.MAX_HOLD_BARS, "1d"),
        ]

        features = {
            "ema_20": ema_20,
            "ema_50": ema_50,
            "sma_200": sma_200,
            "adx": adx,
            "atr": atr,
            "pullback_count": pullback_count,
            "pullback_low": pullback_low,
            "pullback_reference_label": "20 EMA retest zone",
            "pullback_reference_value": ema_20,
            "invalidation_level": ema_20,
            "ema20_slope_positive": 1.0 if ema20_slope_positive else 0.0,
            "ema50_slope_positive": 1.0 if ema50_slope_positive else 0.0,
            "trigger_close_location": close_location,
            "pullback_volume_contracted": 1.0 if volume_contracted else 0.0,
            "prior_swing_high": prior_swing_high,
            "target1_type": "structure_based" if target1_uses_structure else "r_multiple",
            "target1_reason": (
                f"Target 1 is the prior 30-bar swing high at {prior_swing_high:.2f}."
                if target1_uses_structure
                else "Target 1 is the first 2R objective from the pullback trigger."
            ),
            "target2_type": "r_multiple",
            "target2_reason": "Target 2 is the 3R continuation objective for the runner.",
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


register(EmaTrendContinuationStrategy())
