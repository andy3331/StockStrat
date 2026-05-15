"""S1 — VWAP Reclaim with band confirmation.

Mechanism
---------
Institutional desks benchmark execution against VWAP. A stock that opens weak,
sells off below VWAP, then reclaims VWAP on volume often signals algorithmic
buyers stepping in around their average price. Adding a "near VWAP, not
extended" check (≤ 0.5σ above) filters out buy-the-blowoff entries.

Trigger (5m, current ET session)
- Prior 5+ session bars: at least 4 closed below VWAP.
- Current bar: closes ≥ VWAP and ≥ open.
- relative_volume on reclaim bar > 1.5.
- Distance from VWAP at the reclaim ≤ 0.5σ (using the per-session VWAP std).
- Higher-tf bias non-bearish: daily close > sma_50 OR sma_50 slope ≥ 0.

Trade plan
- Entry: reclaim bar close.
- Stop: min(reclaim bar low, VWAP) − 0.25 × ATR_5m.
- Target1: VWAP + 1σ band (or 2R, whichever is closer to entry).
- Target2: VWAP + 2σ band.
- Max hold: 24 5m bars (~2h) or session close.

Setup quality (0..15)
+4  reclaim bar close in upper 30% of its range
+3  number of bars below VWAP before reclaim ∈ [5, 30]
+2  rel_volume vs same-time-of-day 20-day baseline > 1.5  (intraday seasonality)
+2  no bar in last 10 closed > vwap_upper_1sigma (not extended already)
+2  reclaim bar's close > prior swing high (double confirmation)
+1  σ band widening (dispersion picking up)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from app.models.enums import Horizon, StrategyType
from app.services.strategies import register
from app.services.strategies.base import (
    StrategyBaseV2,
    candle_close_location,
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


class VWAPReclaimStrategy(StrategyBaseV2):
    name = "VWAP Reclaim"
    horizon = Horizon.SHORT
    strategy_type = StrategyType.VWAP_RECLAIM
    required_timeframes = ["5m", "1d"]
    primary_timeframe = "5m"
    benchmark_required = False

    MAX_HOLD_BARS = 24      # ≈ 2 hours
    MIN_REL_VOL = 1.5
    MAX_DIST_VWAP_SIGMA = 0.5

    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        intraday = ctx.indicators.get(self.primary_timeframe)
        if intraday is None or intraday.empty:
            return self.empty_result("No 5m indicators")

        session = session_indicators(intraday)
        if len(session) < 6:
            return self.empty_result("Less than 6 RTH bars in current session")

        row = session.iloc[-1]
        prior_5 = session.iloc[-6:-1]

        vwap = safe_float(row.get("vwap"))
        if vwap <= 0:
            return self.empty_result("VWAP unavailable")

        bars_below = int((prior_5["close"] < prior_5["vwap"]).sum())
        if bars_below < 4:
            return self.empty_result(f"Only {bars_below}/5 prior bars below VWAP")

        close = safe_float(row.get("close"))
        open_ = safe_float(row.get("open"))
        if close < vwap or close < open_:
            return self.empty_result("Reclaim bar didn't close above VWAP and above its open")

        rel_vol = safe_float(row.get("relative_volume"))
        if rel_vol < self.MIN_REL_VOL:
            return self.empty_result(f"Rel vol {rel_vol:.2f} below {self.MIN_REL_VOL}")

        # Distance from VWAP in σ — keeps us out of blow-off entries.
        sigma = safe_float(row.get("vwap_upper_1sigma")) - vwap
        if sigma > 0:
            dist_in_sigma = (close - vwap) / sigma
            if dist_in_sigma > self.MAX_DIST_VWAP_SIGMA:
                return self.empty_result(
                    f"Reclaim is {dist_in_sigma:.2f}σ above VWAP (>{self.MAX_DIST_VWAP_SIGMA}σ extended)"
                )
        else:
            dist_in_sigma = 0.0

        # HTF non-bearish bias check.
        htf = ctx.indicators.get("1d")
        if htf is not None and not htf.empty:
            htf_row = htf.iloc[-1]
            htf_close = safe_float(htf_row.get("close"))
            htf_sma50 = safe_float(htf_row.get("sma_50"))
            sma50_slope = float(np.polyfit(np.arange(20), htf["sma_50"].dropna().tail(20), 1)[0]) if len(htf) >= 30 else 0.0
            if htf_close <= htf_sma50 and sma50_slope < 0:
                return self.empty_result("Daily trend bearish; skip VWAP reclaim long")

        # ---- Trade plan ----
        atr = safe_float(row.get("atr_14"))
        low = safe_float(row.get("low"))
        stop_raw = min(low, vwap) - max(atr * 0.25, 0.10)
        stop = round(stop_raw, 2)
        if stop >= close:
            return self.empty_result("Computed stop above entry — skipping")

        upper_1 = safe_float(row.get("vwap_upper_1sigma")) or close * 1.005
        upper_2 = safe_float(row.get("vwap_upper_2sigma")) or close * 1.01
        risk = close - stop
        # target1 = closer of (vwap + 1σ, entry + 2R)
        target1 = round(min(upper_1, close + 2 * risk), 2) if upper_1 > close else round(close + 2 * risk, 2)
        target2 = round(max(upper_2, close + 3 * risk), 2)

        # ---- Setup quality scoring ----
        sq = 0.0
        if candle_close_location(row) >= 0.7:
            sq += 4
        if 5 <= bars_below <= 30:
            sq += 3
        # Best-effort intraday-seasonality check: compare rel_vol to 20-day same-bar median.
        sq += self._intraday_seasonality_bonus(intraday, row)
        if (session["close"].tail(10) > session["vwap_upper_1sigma"].tail(10)).sum() == 0:
            sq += 2
        # Double confirmation: above prior swing high in current session.
        prior_swing_high = float(session["high"].iloc[:-1].max()) if len(session) > 1 else close
        if close > prior_swing_high:
            sq += 2
        # Band widening — dispersion picking up.
        if len(session) >= 5:
            band_width_now = upper_1 - vwap
            band_width_5_ago = safe_float(session.iloc[-5].get("vwap_upper_1sigma")) - safe_float(session.iloc[-5].get("vwap"))
            if band_width_5_ago > 0 and band_width_now > band_width_5_ago * 1.05:
                sq += 1

        sq = float(min(sq, 15.0))

        reasoning = [
            Reason(factor="vwap_reclaim", detail=f"Reclaimed VWAP at {vwap:.2f} on close {close:.2f}.", value=close),
            Reason(factor="rel_volume", detail=f"Relative volume {rel_vol:.2f}× average.", value=rel_vol),
            Reason(factor="vwap_distance", detail=f"{dist_in_sigma:.2f}σ above VWAP — not extended."),
            Reason(factor="prior_below_count", detail=f"{bars_below} of the last 5 bars closed below VWAP.", value=bars_below),
        ]

        rules: list[InvalidationRule] = [
            close_below_level_rule("VWAP", vwap),
            InvalidationRule(rule="Two consecutive 5m bars close below VWAP", is_time_based=False),
            InvalidationRule(rule=f"Three bars close below reclaim low ({low:.2f})", is_time_based=False),
            time_stop_rule(self.MAX_HOLD_BARS, "5m"),
        ]

        features = {
            "rsi": safe_float(row.get("rsi_14")),
            "macd_hist": safe_float(row.get("macd_hist")),
            "rel_volume": rel_vol,
            "atr": atr,
            "vwap": vwap,
            "reclaim_low": low,
            "vwap_upper_1sigma": upper_1,
            "vwap_upper_2sigma": upper_2,
            "distance_from_vwap": float((close - vwap) / vwap * 100) if vwap > 0 else 0.0,
            "distance_from_vwap_sigma": dist_in_sigma,
            "bars_below_vwap": bars_below,
            "close_location_in_range": candle_close_location(row),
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
            disqualified=False,
        )

    @staticmethod
    def _intraday_seasonality_bonus(intraday: pd.DataFrame, row: pd.Series) -> float:
        """+2 if today's reclaim-bar volume > 1.5× the median volume of the same
        time-of-day across the last 20 sessions. Returns 0 if there isn't enough
        history to compute reliably."""
        if "timestamp" not in intraday.columns or intraday.empty:
            return 0.0

        ts_now = pd.to_datetime(row.get("timestamp"), utc=True)
        if pd.isna(ts_now):
            return 0.0
        try:
            target_minute = ts_now.tz_convert("America/New_York")
        except (TypeError, AttributeError):
            return 0.0

        ts_all = pd.to_datetime(intraday["timestamp"], utc=True).dt.tz_convert("America/New_York")
        same_slot = (ts_all.dt.hour == target_minute.hour) & (ts_all.dt.minute == target_minute.minute)
        same_slot_vol = intraday.loc[same_slot.index[same_slot]].tail(20)["volume"]
        if len(same_slot_vol) < 5:
            return 0.0
        median_vol = float(same_slot_vol.median())
        if median_vol <= 0:
            return 0.0
        if float(row.get("volume", 0)) >= median_vol * 1.5:
            return 2.0
        return 0.0


# Self-register on import.
register(VWAPReclaimStrategy())
