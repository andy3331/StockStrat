"""S5 — Prior-Day-Level Reaction (PDL bounce, long).

Mechanism
---------
Prior day's high (PDH) and low (PDL) are the most-watched intraday levels.
Reactions there have measurable edge — either rejection (fade) or break-and-go.
This strategy plays the BOUNCE off PDL with daily trend up.

Trigger (5m, current ET session, between 10:00 and 15:30)
- Daily trend up: close > sma_50.
- Latest bar: low traded within 0.2 × ATR_daily of prior day's low (level test).
- Close back above PDL on relative_volume > 1.2.
- Time-of-day filter: 10:00 ≤ now ≤ 15:30 ET.

Trade plan
- Entry: reclaim bar close.
- Stop: PDL − 0.2 × ATR_daily.
- Target1: VWAP if above, else day's open.
- Target2: PDH if reachable.
- Max hold: rest of session (≈30 5m bars).

Setup quality (0..15)
+4  reclaim bar close in upper 30% of range
+3  PDL has been tested ≥2x today before reclaim
+3  prior-day range > 1× ATR_daily (level is meaningful, not drift)
+2  reversal candle: hammer or bullish engulfing
+2  RSI_5m < 40 at the test
+1  daily ADX > 18 (genuine trend, not chop)
"""
from __future__ import annotations

import pandas as pd

from app.models.enums import Horizon, StrategyType
from app.services.strategies import register
from app.services.strategies.base import (
    NEW_YORK_TZ,
    StrategyBaseV2,
    candle_close_location,
    safe_float,
    session_indicators,
    time_stop_rule,
)
from app.services.strategy_types import (
    InvalidationRule,
    Reason,
    ScanContext,
    StrategyResult,
)


class PriorDayLevelStrategy(StrategyBaseV2):
    name = "Prior-Day-Level Reaction"
    horizon = Horizon.SHORT
    strategy_type = StrategyType.PRIOR_DAY_LEVEL_REACTION
    required_timeframes = ["5m", "1d"]
    primary_timeframe = "5m"

    MAX_HOLD_BARS = 30

    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        intraday = ctx.indicators.get(self.primary_timeframe)
        daily = ctx.indicators.get("1d")
        if intraday is None or intraday.empty or daily is None or len(daily) < 2:
            return self.empty_result("Need both intraday and daily data")

        # Time of day filter (10:00 - 15:30 ET).
        session = session_indicators(intraday)
        if session.empty:
            return self.empty_result("No RTH session bars")
        last_ts = pd.to_datetime(session.iloc[-1].get("timestamp"), utc=True)
        if pd.isna(last_ts):
            return self.empty_result("Invalid timestamp")
        et = last_ts.tz_convert(NEW_YORK_TZ)
        minute_of_day = et.hour * 60 + et.minute
        if minute_of_day < 600 or minute_of_day > 930:    # 10:00 = 600, 15:30 = 930
            return self.empty_result(f"Time {et.strftime('%H:%M')} ET outside 10:00-15:30 window")

        # Daily trend up.
        daily_row = daily.iloc[-1]
        daily_close = safe_float(daily_row.get("close"))
        daily_sma_50 = safe_float(daily_row.get("sma_50"))
        if daily_close <= daily_sma_50 or daily_sma_50 <= 0:
            return self.empty_result("Daily trend not up (close ≤ sma_50)")

        # PDL = prior daily bar's low.
        pdl = float(daily.iloc[-2]["low"])
        pdh = float(daily.iloc[-2]["high"])
        prior_day_range = pdh - pdl
        atr_daily = safe_float(daily_row.get("atr_14"))
        if atr_daily <= 0:
            return self.empty_result("Daily ATR unavailable")

        row = session.iloc[-1]
        bar_low = safe_float(row.get("low"))
        bar_close = safe_float(row.get("close"))

        # Test condition: bar_low within 0.2 × ATR_daily of PDL.
        test_distance = bar_low - pdl
        if abs(test_distance) > 0.2 * atr_daily:
            return self.empty_result(f"Latest bar didn't test PDL ({pdl:.2f}); low={bar_low:.2f}")

        # Reclaim: closed back above PDL.
        if bar_close <= pdl:
            return self.empty_result(f"Close {bar_close:.2f} ≤ PDL {pdl:.2f} — not a reclaim")

        rel_vol = safe_float(row.get("relative_volume"))
        if rel_vol < 1.2:
            return self.empty_result(f"Rel vol {rel_vol:.2f} < 1.2")

        # ---- Trade plan ----
        entry = bar_close
        stop = round(pdl - 0.2 * atr_daily, 2)
        if stop >= entry:
            return self.empty_result("Computed stop above entry")

        # Target1: VWAP if above, else day's open.
        vwap_now = safe_float(row.get("vwap"))
        day_open = float(session.iloc[0]["open"])
        target1_candidate = vwap_now if vwap_now > entry else day_open
        if target1_candidate <= entry:
            risk = entry - stop
            target1 = round(entry + 1.5 * risk, 2)
        else:
            target1 = round(target1_candidate, 2)
        target2 = round(pdh, 2) if pdh > target1 else round(target1 + (target1 - entry), 2)

        # ---- Setup quality ----
        sq = 0.0
        if candle_close_location(row) >= 0.7:
            sq += 4

        # Count prior tests of PDL within today's session (excluding the current bar).
        prior_tests = int(((session["low"].iloc[:-1] - pdl).abs() <= 0.2 * atr_daily).sum())
        if prior_tests >= 2:
            sq += 3

        if prior_day_range > atr_daily:
            sq += 3

        # Hammer or bullish engulfing.
        if self._is_reversal_candle(row, session):
            sq += 2

        rsi_5m = safe_float(row.get("rsi_14"))
        if 0 < rsi_5m < 40:
            sq += 2

        if safe_float(daily_row.get("adx_14")) > 18:
            sq += 1

        sq = float(min(sq, 15.0))

        reasoning = [
            Reason(factor="pdl_test", detail=f"Tested prior-day low {pdl:.2f} (low={bar_low:.2f})."),
            Reason(factor="reclaim", detail=f"Closed back above PDL at {bar_close:.2f}.", value=bar_close),
            Reason(factor="rel_volume", detail=f"Rel volume {rel_vol:.2f}× on reclaim.", value=rel_vol),
            Reason(factor="trend", detail=f"Daily trend up (close {daily_close:.2f} > sma50 {daily_sma_50:.2f})."),
        ]

        rules: list[InvalidationRule] = [
            InvalidationRule(rule=f"Close back below PDL ({pdl:.2f})", is_time_based=False),
            InvalidationRule(rule=f"Break stop ({stop:.2f})", is_time_based=False),
            time_stop_rule(self.MAX_HOLD_BARS, "5m"),
        ]

        features = {
            "pdl": pdl,
            "pdh": pdh,
            "prior_day_range": prior_day_range,
            "atr_daily": atr_daily,
            "rel_volume": rel_vol,
            "rsi_5m": rsi_5m,
            "vwap": vwap_now,
            "close_location": candle_close_location(row),
            "prior_tests_today": prior_tests,
            "pullback_reference_label": "Prior-day low reclaim zone",
            "pullback_reference_value": pdl,
            "invalidation_level": pdl,
            "target1_type": "intraday_magnet" if target1_candidate > entry else "risk_multiple",
            "target1_reason": (
                f"Mean-reversion into VWAP at {target1:.2f}."
                if vwap_now > entry
                else (
                    f"Mean-reversion into the session open at {target1:.2f}."
                    if day_open > entry
                    else f"Fallback 1.5R objective at {target1:.2f} when no higher intraday magnet was available."
                )
            ),
            "target2_type": "prior_day_high" if pdh > target1 else "measured_extension",
            "target2_reason": (
                f"Stretch objective into the prior-day high at {target2:.2f}."
                if pdh > target1
                else f"Measured extension beyond target 1 to {target2:.2f}."
            ),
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
    def _is_reversal_candle(row: pd.Series, session: pd.DataFrame) -> bool:
        """Identify a hammer (long lower wick, small body) or bullish engulfing."""
        open_ = safe_float(row.get("open"))
        close = safe_float(row.get("close"))
        high = safe_float(row.get("high"))
        low = safe_float(row.get("low"))
        body = abs(close - open_)
        rng = max(high - low, 1e-9)
        lower_wick = min(open_, close) - low
        upper_wick = high - max(open_, close)

        # Hammer: lower wick > 2x body, upper wick small, closes green.
        is_hammer = (lower_wick > 2 * body) and (upper_wick < body) and (close >= open_)

        # Bullish engulfing: prior bar red, current bar green and engulfs prior body.
        if len(session) < 2:
            return is_hammer
        prev = session.iloc[-2]
        prev_open = safe_float(prev.get("open"))
        prev_close = safe_float(prev.get("close"))
        is_engulf = (
            prev_close < prev_open
            and close > open_
            and close >= prev_open
            and open_ <= prev_close
        )
        return bool(is_hammer or is_engulf)


register(PriorDayLevelStrategy())
