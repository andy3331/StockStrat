"""L1 — Long-Term Trend Alignment (50/200 SMA + Relative Strength).

Mechanism
---------
The single most robust regime: stocks above the 200 SMA in uptrending markets
dramatically outperform. Adding positive relative strength vs SPY filters out
laggards trying to look like leaders.

Trigger (daily)
- close > sma_50 > sma_200, all three with positive 3-month slope.
- Stock 6-month return > SPY 6-month return.
- Latest bar: close > prior 20-day midpoint AND > 5-day high.

Trade plan
- Entry: latest close.
- Stop: sma_50 − 1.5 × ATR_20.
- Target1: entry + 3R (positional, slow).
- Target2: trailing — 50 SMA stop (no hard target).
- Max hold: 60 days.

Setup quality (0..15)
+4  RS rank vs S&P 500 > 80   (proxied via stock-vs-SPY 6-month return ratio)
+3  200 SMA 3-mo slope > 0
+3  drawdown from 52-week high < 10%  (leadership)
+2  base of last 30 days < 12% width  (orderly)
+2  no >5% gap-down in last 30 days
+1  current month volume > 90-day average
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


def _slope(series: pd.Series, window: int = 60) -> float:
    s = series.dropna().tail(window)
    if len(s) < 5:
        return 0.0
    x = np.arange(len(s), dtype=float)
    return float(np.polyfit(x, s.to_numpy(), 1)[0])


class LongTermTrendAlignmentStrategy(StrategyBaseV2):
    name = "Long-Term Trend Alignment"
    horizon = Horizon.LONG
    strategy_type = StrategyType.LONG_TERM_TREND_ALIGNMENT
    required_timeframes = ["1d"]
    primary_timeframe = "1d"

    MAX_HOLD_BARS = 60
    LOOKBACK_RS_BARS = 126  # ~6 months

    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        ind = ctx.indicators.get(self.primary_timeframe)
        if ind is None or len(ind) < 252:
            return self.empty_result("Need 252+ daily bars")

        bench = ctx.benchmark_indicators
        if bench is None or len(bench) < self.LOOKBACK_RS_BARS:
            return self.empty_result("Benchmark history insufficient for RS")

        row = ind.iloc[-1]
        close = safe_float(row.get("close"))
        sma_50 = safe_float(row.get("sma_50"))
        sma_200 = safe_float(row.get("sma_200"))
        atr = safe_float(row.get("atr_14"))
        if not (close > sma_50 > sma_200 > 0):
            return self.empty_result("Not aligned: close > sma_50 > sma_200 fails")

        slope_50 = _slope(ind["sma_50"], 60)
        slope_200 = _slope(ind["sma_200"], 60)
        if slope_50 <= 0 or slope_200 < 0:
            return self.empty_result("SMA slopes not positive")

        # 6-month relative strength vs benchmark.
        if len(ind) < self.LOOKBACK_RS_BARS or len(bench) < self.LOOKBACK_RS_BARS:
            return self.empty_result("Not enough history for 6-month RS")
        stock_return = (close / float(ind["close"].iloc[-self.LOOKBACK_RS_BARS])) - 1
        bench_return = (float(bench["close"].iloc[-1]) / float(bench["close"].iloc[-self.LOOKBACK_RS_BARS])) - 1
        rs_excess = stock_return - bench_return
        if rs_excess <= 0:
            return self.empty_result(f"6-mo RS not positive (stock {stock_return:.1%} vs SPY {bench_return:.1%})")

        # Trigger: close > prior 20-day midpoint AND > 5-day high.
        midpoint_20 = float((ind["high"].iloc[-21:-1].max() + ind["low"].iloc[-21:-1].min()) / 2)
        five_day_high = float(ind["high"].iloc[-6:-1].max())
        if close <= midpoint_20:
            return self.empty_result(f"Close not above prior 20-day midpoint {midpoint_20:.2f}")
        if close <= five_day_high:
            return self.empty_result(f"Close not above prior 5-day high {five_day_high:.2f}")

        # ---- Trade plan ----
        entry = close
        stop = round(sma_50 - 1.5 * atr, 2)
        if stop >= entry:
            return self.empty_result("Stop above entry — sma_50 too close to price")
        risk = entry - stop
        target1 = round(entry + 3 * risk, 2)
        # target2 represents trailing 50 SMA exit; we record a generous level so the
        # walker doesn't terminate early on a single touch — actual exit is via the
        # outcome walker time-stop or stop sequence.
        target2 = round(entry + 6 * risk, 2)

        # ---- Setup quality ----
        sq = 0.0

        # RS > 80th percentile within universe — proxy via stock_return / bench_return ratio
        # (without a per-strategy universe rank, we approximate by raw excess).
        if rs_excess > 0.10:        # +10% over SPY in 6 months — strong leader
            sq += 4
        elif rs_excess > 0.05:
            sq += 2

        if slope_200 > 0:
            sq += 3

        # Drawdown from 52-week high.
        high_52w = float(ind["high"].tail(252).max())
        if high_52w > 0:
            drawdown = (high_52w - close) / high_52w
            if drawdown < 0.10:
                sq += 3
            elif drawdown < 0.15:
                sq += 1

        # Base width (last 30 days).
        base = ind.iloc[-30:]
        base_pct = float((base["high"].max() - base["low"].min()) / max(base["close"].mean(), 1e-9))
        if base_pct < 0.12:
            sq += 2

        # No >5% gap-down in last 30 days.
        if len(ind) >= 31:
            gaps = ind["open"].iloc[-30:] / ind["close"].iloc[-31:-1].to_numpy() - 1
            if (gaps > -0.05).all():
                sq += 2

        # Current month volume vs 90-day avg.
        if len(ind) >= 110:
            recent_vol = float(ind["volume"].iloc[-22:].mean())
            avg_vol = float(ind["volume"].iloc[-110:-22].mean())
            if avg_vol > 0 and recent_vol > avg_vol:
                sq += 1

        sq = float(min(sq, 15.0))

        reasoning = [
            Reason(factor="trend", detail=f"Close {close:.2f} > 50SMA {sma_50:.2f} > 200SMA {sma_200:.2f}, all sloping up."),
            Reason(factor="rs", detail=f"6-mo return {stock_return:+.1%} vs SPY {bench_return:+.1%} (excess {rs_excess:+.1%})."),
            Reason(factor="trigger", detail=f"Closed above 20-day midpoint and 5-day high."),
        ]
        rules: list[InvalidationRule] = [
            InvalidationRule(rule=f"Close below 50 SMA ({sma_50:.2f}) by 1× ATR", is_time_based=False),
            InvalidationRule(rule="Relative strength turns negative vs SPY for 30+ bars", is_time_based=True),
            time_stop_rule(self.MAX_HOLD_BARS, "1d"),
        ]
        features = {
            "sma_50": sma_50,
            "sma_200": sma_200,
            "rs_excess_6mo": rs_excess,
            "stock_return_6mo": stock_return,
            "spy_return_6mo": bench_return,
            "atr": atr,
            "drawdown_from_52w_high_pct": ((float(ind['high'].tail(252).max()) - close) / float(ind['high'].tail(252).max()) * 100) if float(ind['high'].tail(252).max()) > 0 else 0,
            "rsi": safe_float(row.get("rsi_14")),
            "pullback_reference_label": "50 SMA support zone",
            "pullback_reference_value": sma_50,
            "invalidation_level": round(sma_50 - atr, 2),
            "target1_type": "risk_multiple",
            "target1_reason": f"Primary positional objective at 3R above entry ({target1:.2f}).",
            "target2_type": "trend_trail",
            "target2_reason": "Runner stays open while the 50 SMA trend support remains intact.",
            "trigger_level": five_day_high,
            "midpoint_20": midpoint_20,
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


register(LongTermTrendAlignmentStrategy())
