"""S2 - Opening Range Breakout (ORB-30).

Mechanism
---------
The first 30 minutes of cash-session trading sets the day's price discovery.
A break above the OR-high on volume in trending markets has decades of
documented edge (Crabel's NR4/NR7 lineage, multiple modern replications).

Trigger (5m, current ET session, after 10:00 ET)
- OR-high = max(high) of first 6 5m bars in the session.
- OR-low  = min(low) of those bars.
- Latest 5m bar closes > OR-high.
- That bar's relative_volume > 1.5.
- Bar's range <= 1.5 x ATR_5m (no parabolic single-bar capitulation).
- Pre-breakout volatility (last 30 min before breakout) <= 0.6 x prior session ATR.

Trade plan
- Entry: breakout bar close.
- Stop: OR-mid (mid of OR range) - risk capped at 0.5 x OR-range.
- Target1: entry + 2R.
- Target2: prior-day high if higher, else +3R.
- Max hold: 18 5m bars (~90 min) or session close.

Setup quality (0..15)
+4  OR-range / ATR_daily in [0.4, 0.9]   (right-sized)
+3  daily trend up (close > sma_20 > sma_50)
+3  pre-breakout volatility tight (<= 0.6x prior session ATR)
+2  pre-market high < OR-high (no overnight blow-off)
+2  OR-range as % > 0.5%  (meaningful, not noise)
+1  rel_volume > 2.0
"""
from __future__ import annotations

import pandas as pd

from app.models.enums import Horizon, StrategyType
from app.services.strategies import register
from app.services.strategies.base import (
    NEW_YORK_TZ,
    StrategyBaseV2,
    close_below_level_rule,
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


class OpeningRangeBreakoutStrategy(StrategyBaseV2):
    name = "Opening Range Breakout"
    horizon = Horizon.SHORT
    strategy_type = StrategyType.OPENING_RANGE_BREAKOUT
    required_timeframes = ["5m", "1d"]
    primary_timeframe = "5m"

    OR_BARS = 6  # 30 minutes at 5m
    MAX_HOLD_BARS = 18
    MIN_REL_VOL = 1.5
    MAX_BAR_RANGE_X_ATR = 1.5

    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        intraday = ctx.indicators.get(self.primary_timeframe)
        if intraday is None or intraday.empty:
            return self.empty_result("No 5m indicators")

        session = session_indicators(intraday)
        if len(session) < self.OR_BARS + 1:
            return self.empty_result(f"Need >{self.OR_BARS} session bars to define OR")

        opening = session.head(self.OR_BARS)
        or_high = float(opening["high"].max())
        or_low = float(opening["low"].min())
        or_range = or_high - or_low
        if or_range <= 0:
            return self.empty_result("OR range is zero")

        row = session.iloc[-1]
        prev = session.iloc[-2]
        close = safe_float(row.get("close"))
        if close <= or_high:
            return self.empty_result(f"Close {close:.2f} not above OR high {or_high:.2f}")
        if safe_float(prev.get("close")) > or_high:
            return self.empty_result("Breakout already occurred earlier; no fresh trigger")

        rel_vol = safe_float(row.get("relative_volume"))
        if rel_vol < self.MIN_REL_VOL:
            return self.empty_result(f"Rel volume {rel_vol:.2f} below {self.MIN_REL_VOL}")

        atr_5m = safe_float(row.get("atr_14"))
        bar_range = safe_float(row.get("high")) - safe_float(row.get("low"))
        if atr_5m > 0 and bar_range > self.MAX_BAR_RANGE_X_ATR * atr_5m:
            return self.empty_result(
                f"Breakout bar range {bar_range:.2f} > {self.MAX_BAR_RANGE_X_ATR}x ATR - likely climactic"
            )

        pre_breakout = session.iloc[-7:-1] if len(session) >= 7 else session.iloc[:-1]
        prior_session_atr = self._prior_session_atr(ctx)
        pre_breakout_tight = False
        if not pre_breakout.empty and prior_session_atr and prior_session_atr > 0:
            pre_range = float((pre_breakout["high"] - pre_breakout["low"]).mean())
            if pre_range > 0.6 * prior_session_atr:
                return self.empty_result(
                    f"Pre-breakout volatility {pre_range:.2f} exceeded 0.6x prior-session ATR {prior_session_atr:.2f}"
                )
            pre_breakout_tight = True

        entry = close
        stop = round((or_high + or_low) / 2, 2)
        if stop >= entry:
            return self.empty_result("Stop above entry; OR-mid invalid for this setup")
        risk = entry - stop
        target1 = round(entry + 2 * risk, 2)
        prior_day_high = self._prior_day_high(ctx)
        target2 = max(round(prior_day_high, 2) if prior_day_high else 0, round(entry + 3 * risk, 2))

        sq = 0.0
        daily_atr = self._daily_atr(ctx)
        if daily_atr and 0.4 * daily_atr <= or_range <= 0.9 * daily_atr:
            sq += 4
        if self._daily_trend_up(ctx):
            sq += 3
        if pre_breakout_tight:
            sq += 3
        premarket_high = self._premarket_high(ctx)
        if premarket_high is not None and premarket_high < or_high:
            sq += 2
        if entry > 0 and (or_range / entry) > 0.005:
            sq += 2
        if rel_vol > 2.0:
            sq += 1

        sq = float(min(sq, 15.0))

        reasoning = [
            Reason(factor="orb_break", detail=f"Closed {close:.2f} above OR-high {or_high:.2f}.", value=close),
            Reason(factor="rel_volume", detail=f"Relative volume {rel_vol:.2f}x average.", value=rel_vol),
            Reason(factor="or_range", detail=f"Opening range = {or_range:.2f} ({or_low:.2f} - {or_high:.2f})."),
        ]
        if pre_breakout_tight and prior_session_atr:
            reasoning.append(
                Reason(
                    factor="tight_base",
                    detail=f"Tight pre-breakout consolidation relative to prior-session ATR {prior_session_atr:.2f}.",
                )
            )
        if premarket_high is not None and premarket_high < or_high:
            reasoning.append(
                Reason(
                    factor="premarket_context",
                    detail=f"Premarket high {premarket_high:.2f} stayed below OR-high {or_high:.2f}.",
                    value=premarket_high,
                )
            )

        rules: list[InvalidationRule] = [
            close_below_level_rule("OR-mid stop", stop),
            InvalidationRule(rule=f"Close back below OR-high {or_high:.2f}", is_time_based=False),
            InvalidationRule(rule=f"Break below OR-low {or_low:.2f}", is_time_based=False),
            time_stop_rule(self.MAX_HOLD_BARS, "5m"),
        ]

        features = {
            "or_high": or_high,
            "or_low": or_low,
            "or_range": or_range,
            "or_range_pct": (or_range / entry * 100) if entry > 0 else 0.0,
            "atr": atr_5m,
            "rel_volume": rel_vol,
            "rsi": safe_float(row.get("rsi_14")),
            "breakout_bar_range_x_atr": (bar_range / atr_5m) if atr_5m > 0 else 0.0,
            "prior_session_atr": prior_session_atr or 0.0,
            "premarket_high": premarket_high or 0.0,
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
    def _prior_day_high(ctx: ScanContext) -> float | None:
        daily = ctx.indicators.get("1d")
        if daily is None or len(daily) < 2:
            return None
        return float(daily["high"].iloc[-2])

    @staticmethod
    def _daily_atr(ctx: ScanContext) -> float | None:
        daily = ctx.indicators.get("1d")
        if daily is None or daily.empty:
            return None
        return safe_float(daily.iloc[-1].get("atr_14")) or None

    @staticmethod
    def _daily_trend_up(ctx: ScanContext) -> bool:
        daily = ctx.indicators.get("1d")
        if daily is None or daily.empty:
            return False
        row = daily.iloc[-1]
        close = safe_float(row.get("close"))
        sma_20 = safe_float(row.get("sma_20"))
        sma_50 = safe_float(row.get("sma_50"))
        return close > sma_20 > sma_50 > 0

    @staticmethod
    def _premarket_high(ctx: ScanContext) -> float | None:
        intraday = ctx.bars.get("5m")
        if intraday is None or intraday.empty or "timestamp" not in intraday.columns:
            return None

        frame = intraday.copy()
        frame["_et"] = pd.to_datetime(frame["timestamp"], utc=True).dt.tz_convert(NEW_YORK_TZ)
        session_date = frame["_et"].dt.date.iloc[-1]
        premarket = frame[
            (frame["_et"].dt.date == session_date)
            & (
                (frame["_et"].dt.hour < 9)
                | ((frame["_et"].dt.hour == 9) & (frame["_et"].dt.minute < 30))
            )
        ]
        if premarket.empty:
            return None
        return float(premarket["high"].max())

    @staticmethod
    def _prior_session_atr(ctx: ScanContext) -> float | None:
        intraday = ctx.indicators.get("5m")
        if intraday is None or intraday.empty or "timestamp" not in intraday.columns:
            return None

        frame = intraday.copy()
        frame["_et"] = pd.to_datetime(frame["timestamp"], utc=True).dt.tz_convert(NEW_YORK_TZ)
        rth = frame[
            ((frame["_et"].dt.hour > 9) | ((frame["_et"].dt.hour == 9) & (frame["_et"].dt.minute >= 30)))
            & ((frame["_et"].dt.hour < 16) | ((frame["_et"].dt.hour == 16) & (frame["_et"].dt.minute == 0)))
        ]
        if rth.empty:
            return None

        session_dates = list(pd.unique(rth["_et"].dt.date))
        if len(session_dates) < 2:
            return None

        prior_date = session_dates[-2]
        prior_session = rth[rth["_et"].dt.date == prior_date]
        if prior_session.empty:
            return None
        return safe_float(prior_session.iloc[-1].get("atr_14")) or None


register(OpeningRangeBreakoutStrategy())
