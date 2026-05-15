"""M5 — Earnings Beat Continuation (Post-Earnings Drift).

Status
------
**STUB** — registration is intentionally NOT performed. Wiring the trigger
requires an earnings calendar provider (Polygon corporate-actions, FMP, or
Alpaca corporate-actions endpoint). Once that lands, change the bottom of this
file to call `register(EarningsBeatContinuationStrategy())` and update the
`evaluate` method to use the calendar lookup.

The mechanism (PEAD) is one of the most-documented anomalies in academic
finance. Stocks that gap up on earnings and hold the gap drift for weeks. The
trade plan and quality scorers below are kept as a placeholder for that
implementation so a future PR is just a calendar lookup + enable.

Trigger sketch (when provider is available)
- 1-5 sessions ago: an earnings event for this symbol.
- That session's open gap up ≥ 3% AND closed in top 40% of range.
- Latest bar: close > earnings-day close AND > prior 5-day high.

Trade plan
- Entry: latest close.
- Stop: earnings-day low − 0.5 × ATR.
- Target1: entry + 1.5 × earnings-day range.
- Target2: entry + 3 × earnings-day range.
- Max hold: 30 days.
"""
from __future__ import annotations

from app.models.enums import Horizon, StrategyType
from app.services.strategies.base import StrategyBaseV2
from app.services.strategy_types import ScanContext, StrategyResult


class EarningsBeatContinuationStrategy(StrategyBaseV2):
    name = "Earnings Beat Continuation"
    horizon = Horizon.MEDIUM
    strategy_type = StrategyType.EARNINGS_BEAT_CONTINUATION
    required_timeframes = ["1d"]
    primary_timeframe = "1d"

    MAX_HOLD_BARS = 30

    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        return self.empty_result("Earnings provider not wired up — strategy disabled")


# NOT registered until earnings calendar is wired.
# register(EarningsBeatContinuationStrategy())
