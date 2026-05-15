"""S3 — High Relative Volume Momentum.

Mechanism
---------
Sudden volume + price expansion is the signature of order-flow imbalance —
typically news, sector rotation, or stop runs. Statistically these continue for
~30-60 minutes before mean-reverting; a tight reversion-stop with a 1.5R target
gives clean expectancy.

Trigger (5m)
- relative_volume > 2.0 vs 20-bar avg.
- Bar closes in top 25% of its range (commitment).
- MACD histogram > 0 and rising vs 3 bars ago.
- Bar range ∈ [0.8, 2.5] × ATR_5m (alive but not climactic).
- Last 3 bars not all green (avoid extended runs).

Trade plan
- Entry: trigger bar close.
- Stop: trigger bar low − 0.15 × ATR_5m.
- Target1: entry + 1.5R.
- Target2: entry + 2.5R.
- Max hold: 12 5m bars (~1h).

Setup quality (0..15)
+4  dollar-volume in trigger bar > 95th pct of last 30 sessions
+3  no opposite-color bar in last 4 (clean lead-in)
+2  daily trend up
+2  ATR_5m / price > 0.001 (liquid enough to move)
+2  not within 2% of 5-day high (room to run)
+2  rel_vol > 3.0 (extreme conviction)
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


class HighRelVolumeMomentumStrategy(StrategyBaseV2):
    name = "High Relative Volume Momentum"
    horizon = Horizon.SHORT
    strategy_type = StrategyType.HIGH_RELATIVE_VOLUME_MOMENTUM
    required_timeframes = ["5m", "1d"]
    primary_timeframe = "5m"

    MIN_REL_VOL = 2.0
    MIN_CLOSE_LOC = 0.75
    MIN_BAR_X_ATR = 0.8
    MAX_BAR_X_ATR = 2.5
    MAX_HOLD_BARS = 12

    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        ind = ctx.indicators.get(self.primary_timeframe)
        if ind is None or len(ind) < 30:
            return self.empty_result("Need 30+ 5m bars")

        row = ind.iloc[-1]
        rel_vol = safe_float(row.get("relative_volume"))
        if rel_vol < self.MIN_REL_VOL:
            return self.empty_result(f"Rel vol {rel_vol:.2f} below {self.MIN_REL_VOL}")

        if candle_close_location(row) < self.MIN_CLOSE_LOC:
            return self.empty_result("Close not in top 25% of range")

        macd_hist_now = safe_float(row.get("macd_hist"))
        macd_hist_prior = safe_float(ind.iloc[-4].get("macd_hist")) if len(ind) >= 4 else 0.0
        if macd_hist_now <= 0 or macd_hist_now <= macd_hist_prior:
            return self.empty_result("MACD histogram not positive and rising")

        atr = safe_float(row.get("atr_14"))
        bar_range = safe_float(row.get("high")) - safe_float(row.get("low"))
        if atr <= 0 or not (self.MIN_BAR_X_ATR * atr <= bar_range <= self.MAX_BAR_X_ATR * atr):
            return self.empty_result(f"Bar range {bar_range:.2f} outside [{self.MIN_BAR_X_ATR}-{self.MAX_BAR_X_ATR}]× ATR")

        # Avoid extended runs — last 3 bars all green is a fade signal.
        last3 = ind.iloc[-3:]
        all_green = ((last3["close"] > last3["open"]).sum() == 3)
        if all_green:
            return self.empty_result("Last 3 bars all green — likely extended")

        # ---- Trade plan ----
        entry = safe_float(row.get("close"))
        low = safe_float(row.get("low"))
        stop = round(low - max(atr * 0.15, 0.05), 2)
        if stop >= entry:
            return self.empty_result("Computed stop above entry")
        risk = entry - stop
        target1 = round(entry + 1.5 * risk, 2)
        target2 = round(entry + 2.5 * risk, 2)

        # ---- Setup quality ----
        sq = 0.0
        if "close" in ind.columns and "volume" in ind.columns:
            dv = (ind["close"] * ind["volume"]).dropna()
            if len(dv) >= 30:
                last_dv = float(dv.iloc[-1])
                p95 = float(dv.tail(30).quantile(0.95))
                if last_dv >= p95:
                    sq += 4

        # No opposite-color bar in last 4 (excluding current).
        last4_prev = ind.iloc[-5:-1] if len(ind) >= 5 else pd.DataFrame()
        if not last4_prev.empty and (last4_prev["close"] >= last4_prev["open"]).all():
            sq += 3

        if self._daily_trend_up(ctx):
            sq += 2

        if entry > 0 and atr / entry > 0.001:
            sq += 2

        # Room to run vs 5-day high (≈ 78 5m bars).
        five_day_high = float(ind["high"].tail(78).max()) if len(ind) >= 20 else float(ind["high"].max())
        if five_day_high > 0 and entry < five_day_high * 0.98:
            sq += 2

        if rel_vol >= 3.0:
            sq += 2

        sq = float(min(sq, 15.0))

        reasoning = [
            Reason(factor="rel_volume", detail=f"Relative volume {rel_vol:.2f}× — order-flow imbalance.", value=rel_vol),
            Reason(factor="close_location", detail=f"Close at {candle_close_location(row):.0%} of bar range."),
            Reason(factor="macd_hist", detail=f"MACD histogram positive and rising ({macd_hist_now:.4f}).", value=macd_hist_now),
        ]

        rules: list[InvalidationRule] = [
            InvalidationRule(rule=f"Trigger bar low ({low:.2f}) breaks", is_time_based=False),
            InvalidationRule(rule="MACD histogram reverses negative within 3 bars", is_time_based=False),
            time_stop_rule(self.MAX_HOLD_BARS, "5m"),
        ]

        features = {
            "rel_volume": rel_vol,
            "close_location": candle_close_location(row),
            "macd_hist": macd_hist_now,
            "atr": atr,
            "bar_range_x_atr": (bar_range / atr) if atr > 0 else 0,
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

    @staticmethod
    def _daily_trend_up(ctx: ScanContext) -> bool:
        daily = ctx.indicators.get("1d")
        if daily is None or daily.empty:
            return False
        row = daily.iloc[-1]
        return safe_float(row.get("close")) > safe_float(row.get("sma_50")) > 0


register(HighRelVolumeMomentumStrategy())
