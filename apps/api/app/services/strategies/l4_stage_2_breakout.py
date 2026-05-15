"""L4 — Stage-2 Breakout (Weinstein-style base breakout).

Mechanism
---------
Multi-month base, then close above the base on volume — entry into the
lifetime of a primary uptrend. Bread-and-butter positional entry with the
strongest historical edge of any classical pattern.

Trigger (daily, with 30-week MA proxied as 150-day SMA)
- Prior 30+ sessions: range width < 18%.
- 150-day SMA flat-to-up over last 40 sessions.
- Latest bar: close > prior 30-session high on rel_volume > 1.5.
- close > sma_150 (proxy for 30-week MA).

Trade plan
- Entry: latest close.
- Stop: mid of base.
- Target1: entry + base-width × 1.0.
- Target2: entry + base-width × 2.0.
- Max hold: 90 days.

Setup quality (0..15)
+4  base length 60-260 days (premium length)
+3  base depth < 25% (orderly, not bear-shape)
+3  trigger volume > 200% of base avg
+2  RS excess vs SPY > 5%
+2  prior 30-week MA flat for 40+ bars (real stage-1 → stage-2 transition)
+1  index in confirmed uptrend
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


class Stage2BreakoutStrategy(StrategyBaseV2):
    name = "Stage-2 Breakout"
    horizon = Horizon.LONG
    strategy_type = StrategyType.STAGE_2_BREAKOUT
    required_timeframes = ["1d"]
    primary_timeframe = "1d"

    MAX_HOLD_BARS = 90

    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        ind = ctx.indicators.get(self.primary_timeframe)
        if ind is None or len(ind) < 260:
            return self.empty_result("Need 260+ daily bars")

        # Compute a 150-day SMA on the fly (we don't store sma_150).
        sma_150 = ind["close"].rolling(150).mean()

        row = ind.iloc[-1]
        close = safe_float(row.get("close"))
        sma_150_now = float(sma_150.iloc[-1]) if not pd.isna(sma_150.iloc[-1]) else 0.0
        if sma_150_now <= 0 or close <= sma_150_now:
            return self.empty_result("Close not above 150-day SMA (30-week proxy)")

        # 150 SMA flat-to-up over last 40 bars.
        if len(sma_150.dropna()) < 40:
            return self.empty_result("Not enough 150 SMA history")
        slope = float(np.polyfit(np.arange(40), sma_150.dropna().tail(40).to_numpy(), 1)[0])
        if slope < -0.001:
            return self.empty_result("150 SMA sloping down — not stage 2")

        # Base: prior 30 sessions excluding today. Range width < 18%.
        base = ind.iloc[-31:-1]
        base_high = float(base["high"].max())
        base_low = float(base["low"].min())
        base_mid = (base_high + base_low) / 2
        base_width_pct = (base_high - base_low) / max(base_mid, 1e-9)
        if base_width_pct >= 0.18:
            return self.empty_result(f"Base width {base_width_pct:.1%} ≥ 18%")

        # Trigger: close > prior 30-session high.
        if close <= base_high:
            return self.empty_result(f"Close {close:.2f} not above 30-session high {base_high:.2f}")

        rel_vol = safe_float(row.get("relative_volume"))
        if rel_vol < 1.5:
            return self.empty_result(f"Rel vol {rel_vol:.2f} < 1.5")

        # ---- Trade plan ----
        base_width = base_high - base_low
        stop = round(base_mid, 2)
        if stop >= close:
            return self.empty_result("Base midpoint above entry — degenerate base")

        target1 = round(close + base_width * 1.0, 2)
        target2 = round(close + base_width * 2.0, 2)

        # ---- Setup quality ----
        sq = 0.0

        # Find earliest qualifying base length (extending back from today).
        max_back = 260
        base_len = 30
        for length in (60, 90, 130, 180, 260):
            if length > len(ind):
                break
            slice_ = ind.iloc[-(length + 1):-1]
            slice_width = (slice_["high"].max() - slice_["low"].min()) / max(slice_["close"].mean(), 1e-9)
            if slice_width < 0.30:
                base_len = length
        if base_len >= 60:
            sq += 4
        if (base_high - base_low) / max(base_mid, 1e-9) < 0.25:
            sq += 3

        base_avg_vol = float(base["volume"].mean())
        if base_avg_vol > 0 and safe_float(row.get("volume")) > 2.0 * base_avg_vol:
            sq += 3

        # RS check.
        bench = ctx.benchmark_indicators
        if bench is not None and len(bench) >= 126 and len(ind) >= 126:
            stock_ret = (close / float(ind["close"].iloc[-126])) - 1
            bench_ret = (float(bench["close"].iloc[-1]) / float(bench["close"].iloc[-126])) - 1
            if (stock_ret - bench_ret) > 0.05:
                sq += 2

        # Prior 40-bar 150 SMA slope ≈ flat (≤ |slope| < 0.001 × close).
        if abs(slope) < 0.001 * close:
            sq += 2

        if bench is not None and not bench.empty:
            b = bench.iloc[-1]
            if safe_float(b.get("close")) > safe_float(b.get("sma_50")) > 0:
                sq += 1

        sq = float(min(sq, 15.0))

        reasoning = [
            Reason(factor="base", detail=f"30-bar base width {base_width_pct:.1%} (<18%)."),
            Reason(factor="breakout", detail=f"Close {close:.2f} > base-high {base_high:.2f} on rel-vol {rel_vol:.2f}.", value=close),
            Reason(factor="stage_2", detail=f"Above 150 SMA ({sma_150_now:.2f}); slope ≈ {slope:+.4f}/bar."),
        ]
        rules: list[InvalidationRule] = [
            InvalidationRule(rule=f"Close back below base-mid ({base_mid:.2f})", is_time_based=False),
            InvalidationRule(rule="150 SMA turns down for 30+ bars", is_time_based=True),
            time_stop_rule(self.MAX_HOLD_BARS, "1d"),
        ]
        features = {
            "base_high": base_high,
            "base_low": base_low,
            "base_mid": base_mid,
            "base_width_pct": base_width_pct * 100,
            "base_width": base_width,
            "base_length_proxy": base_len,
            "sma_150": sma_150_now,
            "sma_150_slope": slope,
            "rel_volume": rel_vol,
            "atr": safe_float(row.get("atr_14")),
            "pullback_reference_label": "Base breakout pivot",
            "pullback_reference_value": base_high,
            "invalidation_level": round(base_mid, 2),
            "target1_type": "measured_move",
            "target1_reason": f"First measured move projects one full base width to {target1:.2f}.",
            "target2_type": "measured_move_extension",
            "target2_reason": f"Second measured move projects two base widths to {target2:.2f}.",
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


register(Stage2BreakoutStrategy())
