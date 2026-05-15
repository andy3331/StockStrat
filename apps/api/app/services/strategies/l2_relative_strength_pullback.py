"""L2 — Relative Strength Pullback (top-quartile RS to 50 SMA).

Mechanism (Bill O'Neil-style)
-----------------------------
Top-quartile RS names that pull back to their 50 SMA in an uptrending market
are statistically the highest-edge swing entries. The 50 SMA is the rallying
point for institutional accumulation in stage-2 trends.

Trigger (daily)
- 6-month stock return ≥ benchmark + 5% (RS in upper tier).
- close pulled back to within 1 × ATR of sma_50 in last 1-6 sessions.
- Pullback held above sma_50 on closing basis throughout.
- Latest bar: close > prior bar's high AND > 50 SMA.
- SPY > 200 SMA.

Trade plan
- Entry: latest close.
- Stop: pullback low − 0.5 × ATR.
- Target1: prior 6-month high.
- Target2: + measured-move from base.
- Max hold: 30 days.

Setup quality (0..15)
+4  RS excess vs SPY > 15% (vs 5% required)
+3  pullback duration ≤ 4 sessions
+3  pullback volume declined ≥ 30% vs trend volume
+2  no daily close below sma_50
+2  ADX(14) > 20
+1  RSI in [40, 55] at the pullback low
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


class RelativeStrengthPullbackStrategy(StrategyBaseV2):
    name = "Relative Strength Pullback"
    horizon = Horizon.LONG
    strategy_type = StrategyType.RELATIVE_STRENGTH_PULLBACK
    required_timeframes = ["1d"]
    primary_timeframe = "1d"

    MAX_HOLD_BARS = 30
    LOOKBACK_RS_BARS = 126  # ~6 months

    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        ind = ctx.indicators.get(self.primary_timeframe)
        if ind is None or len(ind) < 252:
            return self.empty_result("Need 252+ daily bars")
        bench = ctx.benchmark_indicators
        if bench is None or len(bench) < 200:
            return self.empty_result("Benchmark history insufficient")

        row = ind.iloc[-1]
        prev = ind.iloc[-2]
        close = safe_float(row.get("close"))
        sma_50 = safe_float(row.get("sma_50"))
        atr = safe_float(row.get("atr_14"))

        if sma_50 <= 0 or close <= sma_50:
            return self.empty_result("Close not above sma_50")

        # SPY > 200 SMA filter.
        bench_row = bench.iloc[-1]
        if safe_float(bench_row.get("close")) <= safe_float(bench_row.get("sma_200")) > 0:
            return self.empty_result("SPY below 200 SMA — skip")

        # 6-month RS check.
        if len(ind) < self.LOOKBACK_RS_BARS or len(bench) < self.LOOKBACK_RS_BARS:
            return self.empty_result("Not enough 6-month history")
        stock_ret = (close / float(ind["close"].iloc[-self.LOOKBACK_RS_BARS])) - 1
        bench_ret = (float(bench["close"].iloc[-1]) / float(bench["close"].iloc[-self.LOOKBACK_RS_BARS])) - 1
        rs_excess = stock_ret - bench_ret
        if rs_excess < 0.05:
            return self.empty_result(f"RS excess {rs_excess:+.1%} below 5%")

        # Pullback in last 1-6 sessions: any low within 1× ATR of 50 SMA AND
        # all closes ≥ sma_50.
        window = ind.iloc[-7:-1]  # exclude trigger bar
        if window.empty:
            return self.empty_result("Insufficient pullback window")
        within_atr = (window["low"] <= window["sma_50"] + atr) & (window["low"] >= window["sma_50"] - atr)
        if not within_atr.any():
            return self.empty_result("No bar in last 6 pulled back to 50 SMA")
        if (window["close"] < window["sma_50"]).any():
            return self.empty_result("Pullback violated 50 SMA on closing basis")

        # Trigger: close > prior bar's high AND > 50 SMA (already checked).
        if close <= safe_float(prev.get("high")):
            return self.empty_result("Latest close not above prior bar's high")

        # ---- Trade plan ----
        pullback_low = float(window["low"].min())
        stop = round(pullback_low - 0.5 * atr, 2)
        if stop >= close:
            return self.empty_result("Stop above entry")
        risk = close - stop

        prior_6mo_high = float(ind["high"].iloc[-self.LOOKBACK_RS_BARS:].max())
        target1 = round(max(prior_6mo_high, close + 2 * risk), 2)
        target2 = round(close + 3.5 * risk, 2)

        # ---- Setup quality ----
        sq = 0.0
        if rs_excess > 0.15:
            sq += 4
        elif rs_excess > 0.10:
            sq += 2

        pullback_duration = int(within_atr.sum())
        if pullback_duration <= 4:
            sq += 3

        if len(ind) >= 13:
            trend_vol = float(ind["volume"].iloc[-13:-7].mean())
            pullback_vol = float(window["volume"].mean())
            if trend_vol > 0 and pullback_vol < 0.7 * trend_vol:
                sq += 3

        if (window["close"] >= window["sma_50"]).all():
            sq += 2
        if safe_float(row.get("adx_14")) > 20:
            sq += 2
        pullback_idx = window["low"].idxmin()
        rsi_at_low = safe_float(ind.loc[pullback_idx].get("rsi_14"))
        if 40 <= rsi_at_low <= 55:
            sq += 1

        sq = float(min(sq, 15.0))

        reasoning = [
            Reason(factor="rs", detail=f"6-mo RS excess {rs_excess:+.1%} (top-tier leader)."),
            Reason(factor="pullback", detail=f"Pulled back {pullback_duration} bar(s) to 50 SMA, held above on close."),
            Reason(factor="trigger", detail=f"Closed {close:.2f} above prior bar's high."),
            Reason(factor="market", detail="SPY above 200 SMA (long bias enabled)."),
        ]
        rules: list[InvalidationRule] = [
            InvalidationRule(rule=f"Daily close below 50 SMA ({sma_50:.2f})", is_time_based=False),
            InvalidationRule(rule="RS excess turns negative vs SPY for 30+ bars", is_time_based=True),
            time_stop_rule(self.MAX_HOLD_BARS, "1d"),
        ]
        features = {
            "rs_excess_6mo": rs_excess,
            "stock_return_6mo": stock_ret,
            "spy_return_6mo": bench_ret,
            "sma_50": sma_50,
            "atr": atr,
            "pullback_duration": pullback_duration,
            "pullback_reference_label": "50 SMA support zone",
            "pullback_reference_value": sma_50,
            "invalidation_level": sma_50,
            "pullback_low": pullback_low,
            "target1_type": "structure_based",
            "target1_reason": f"Target 1 is the prior 6-month high at {prior_6mo_high:.2f}.",
            "target2_type": "measured_move",
            "target2_reason": "Target 2 extends the swing as a measured continuation objective.",
            "rsi_at_pullback_low": rsi_at_low,
            "adx": safe_float(row.get("adx_14")),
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


register(RelativeStrengthPullbackStrategy())
