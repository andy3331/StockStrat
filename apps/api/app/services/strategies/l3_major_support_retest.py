"""L3 — Major Support Retest at 200 SMA (Weinstein stage analysis).

Mechanism
---------
In stage-2 uptrends, tests of major weekly support (200-day SMA / 30-week MA)
are buyable; failure of those tests is a decisive sell signal. Combined with
a bullish reversal candle and volume confirmation, the bounce is high-edge.

Trigger (daily)
- close has been > sma_200 for ≥ 60 consecutive sessions (established stage 2).
- 200 SMA slope ≥ 0 over last 30 bars.
- Latest 1-5 sessions: low touched within 0.5 × ATR of sma_200 BUT close > sma_200.
- Latest bar: bullish reversal — close > prior 3-bar midpoint, rel_vol > 1.2.

Trade plan
- Entry: latest close.
- Stop: sma_200 − 1 × ATR.
- Target1: prior 3-month high.
- Target2: entry + 3R.
- Max hold: 45 days.

Setup quality (0..15)
+4  number of prior successful 200 SMA tests in last 12 months
+3  test came after a 5-15% decline (meaningful test, not drift)
+3  reversal-bar volume > pullback-bar volume
+2  reversal candle is hammer / engulfing
+2  RSI_14 below 40 at the test (washed out)
+1  SPY > 200 SMA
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


class MajorSupportRetestStrategy(StrategyBaseV2):
    name = "Major Support Retest"
    horizon = Horizon.LONG
    strategy_type = StrategyType.MAJOR_SUPPORT_RETEST
    required_timeframes = ["1d"]
    primary_timeframe = "1d"

    MAX_HOLD_BARS = 45

    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        ind = ctx.indicators.get(self.primary_timeframe)
        if ind is None or len(ind) < 252:
            return self.empty_result("Need 252+ daily bars")

        row = ind.iloc[-1]
        close = safe_float(row.get("close"))
        sma_200 = safe_float(row.get("sma_200"))
        atr = safe_float(row.get("atr_14"))

        if sma_200 <= 0 or close <= sma_200:
            return self.empty_result("Close not above sma_200")

        # Stage-2 confirmation: ≥ 60 consecutive sessions above sma_200.
        recent_60 = ind.iloc[-60:]
        if not (recent_60["close"] > recent_60["sma_200"]).all():
            return self.empty_result("Stock not above sma_200 for 60+ consecutive sessions")

        # 200 SMA slope check.
        slope_200 = float(np.polyfit(np.arange(30), ind["sma_200"].dropna().tail(30).to_numpy(), 1)[0])
        if slope_200 < 0:
            return self.empty_result("200 SMA slope negative")

        # Last 1-5 sessions: tested sma_200 (low within 0.5×ATR) but closed above.
        window = ind.iloc[-5:]
        tested = (window["low"] - window["sma_200"]).abs() <= 0.5 * atr
        held_above_close = (window["close"] > window["sma_200"]).all()
        if not (tested.any() and held_above_close):
            return self.empty_result("No 200 SMA test in last 5 bars (or close violated)")

        # Bullish reversal trigger.
        midpoint_3 = float((ind["high"].iloc[-4:-1].max() + ind["low"].iloc[-4:-1].min()) / 2)
        if close <= midpoint_3:
            return self.empty_result("Trigger close not above prior 3-bar midpoint")
        rel_vol = safe_float(row.get("relative_volume"))
        if rel_vol < 1.2:
            return self.empty_result(f"Rel vol {rel_vol:.2f} < 1.2")

        # ---- Trade plan ----
        stop = round(sma_200 - 1.0 * atr, 2)
        if stop >= close:
            return self.empty_result("Stop above entry")
        risk = close - stop

        prior_3mo_high = float(ind["high"].iloc[-65:].max())
        target1 = round(max(prior_3mo_high, close + 2 * risk), 2)
        target2 = round(close + 3 * risk, 2)

        # ---- Setup quality ----
        sq = 0.0

        # Count prior successful 200-SMA tests in last 252 days. A "test" is a bar
        # whose low came within 0.5 × ATR of sma_200 followed within 5 bars by a
        # close ≥ 1.5 × ATR above sma_200.
        prior_year = ind.iloc[-252:-5]
        successful_tests = 0
        for i in range(len(prior_year)):
            row_i = prior_year.iloc[i]
            sma_i = safe_float(row_i.get("sma_200"))
            atr_i = safe_float(row_i.get("atr_14"))
            if sma_i <= 0 or atr_i <= 0:
                continue
            if abs(float(row_i["low"]) - sma_i) <= 0.5 * atr_i:
                tail = prior_year.iloc[i + 1:i + 6]
                if not tail.empty and (tail["close"] >= sma_i + 1.5 * atr_i).any():
                    successful_tests += 1
        if successful_tests >= 2:
            sq += 4
        elif successful_tests == 1:
            sq += 2

        # Test came after a 5-15% decline (reasonable shake, not bear).
        pre_test_high = float(ind["high"].iloc[-30:-5].max()) if len(ind) >= 30 else close
        decline_pct = (pre_test_high - float(window["low"].min())) / max(pre_test_high, 1e-9)
        if 0.05 <= decline_pct <= 0.15:
            sq += 3

        # Reversal-bar vol > pullback-bar vol.
        pullback_vol = float(window["volume"].iloc[:-1].mean()) if len(window) > 1 else 0.0
        if pullback_vol > 0 and safe_float(row.get("volume")) > pullback_vol:
            sq += 3

        # Hammer / engulfing pattern.
        if self._is_reversal(row, ind):
            sq += 2

        # Test happened with RSI_14 < 40.
        rsi_at_test = float(ind.iloc[-5:]["rsi_14"].min())
        if rsi_at_test < 40:
            sq += 2

        # SPY above 200 SMA.
        bench = ctx.benchmark_indicators
        if bench is not None and not bench.empty:
            b_row = bench.iloc[-1]
            if safe_float(b_row.get("close")) > safe_float(b_row.get("sma_200")) > 0:
                sq += 1

        sq = float(min(sq, 15.0))

        reasoning = [
            Reason(factor="stage_2", detail=f"Above 200 SMA for 60+ sessions; 200 SMA slope {slope_200:+.4f}/bar."),
            Reason(factor="test", detail=f"Tested sma_200 ({sma_200:.2f}) and held above on close."),
            Reason(factor="reversal", detail=f"Closed {close:.2f} above 3-bar midpoint on rel-vol {rel_vol:.2f}."),
            Reason(factor="prior_tests", detail=f"{successful_tests} prior successful 200 SMA tests in last 12 months."),
        ]
        rules: list[InvalidationRule] = [
            InvalidationRule(rule=f"Daily close below 200 SMA ({sma_200:.2f}) by 1× ATR", is_time_based=False),
            InvalidationRule(rule="200 SMA slope turns down for 30+ bars", is_time_based=True),
            time_stop_rule(self.MAX_HOLD_BARS, "1d"),
        ]
        features = {
            "sma_200": sma_200,
            "sma_200_slope": slope_200,
            "atr": atr,
            "successful_prior_tests_12mo": successful_tests,
            "decline_into_test_pct": decline_pct * 100,
            "rel_volume": rel_vol,
            "rsi_at_test": rsi_at_test,
            "midpoint_3": midpoint_3,
            "pullback_reference_label": "200 SMA support zone",
            "pullback_reference_value": sma_200,
            "invalidation_level": round(sma_200 - atr, 2),
            "target1_type": "structure_based" if prior_3mo_high >= close + 2 * risk else "risk_multiple",
            "target1_reason": (
                f"First target leans on the prior 3-month high at {target1:.2f}."
                if prior_3mo_high >= close + 2 * risk
                else f"Fallback 2R rebound objective at {target1:.2f}."
            ),
            "target2_type": "risk_multiple",
            "target2_reason": f"Stretch objective at 3R ({target2:.2f}).",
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
    def _is_reversal(row: pd.Series, ind: pd.DataFrame) -> bool:
        if len(ind) < 2:
            return False
        prev = ind.iloc[-2]
        open_ = safe_float(row.get("open"))
        close = safe_float(row.get("close"))
        high = safe_float(row.get("high"))
        low = safe_float(row.get("low"))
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


register(MajorSupportRetestStrategy())
