"""L5 — Sector Rotation Leader.

Status
------
**STUB** — registration is intentionally NOT performed. The trigger requires
sector-ETF data (XLK, XLF, XLE, XLV, XLY, XLP, XLI, XLU, XLB, XLRE, XLC) and
a sector mapping for each stock in the universe. Until that data is wired,
this strategy cannot evaluate.

Once sector data is available:
1. Compute each sector ETF's 1-month and 3-month returns.
2. Identify top-3 sectors by 1-mo and top-5 by 3-mo (intersection).
3. For each stock: check sector RS rank within the sector.
4. Trigger when stock close > 5-day midpoint AND > 5-day high AND sector
   ETF in top 3 AND stock RS rank inside sector ≤ 3.

Trade plan (kept here as documentation for the future implementation)
- Entry: latest close.
- Stop: 50 SMA − 1.5 × ATR.
- Target1: entry + 2.5R.
- Target2: trailing 50 SMA.
- Max hold: 45 days.

Setup quality (0..15)
+4  sector ETF RS rank vs S&P
+3  stock RS rank inside sector
+3  sector ETF in upper Bollinger half
+2  sector breadth >60% above 50 SMA
+2  stock 30-day correlation with sector > 0.6 (real participant)
+1  recent earnings beat
"""
from __future__ import annotations

from app.models.enums import Horizon, StrategyType
from app.services.strategies.base import StrategyBaseV2
from app.services.strategy_types import ScanContext, StrategyResult


class SectorRotationLeaderStrategy(StrategyBaseV2):
    name = "Sector Rotation Leader"
    horizon = Horizon.LONG
    strategy_type = StrategyType.SECTOR_ROTATION_LEADER
    required_timeframes = ["1d"]
    primary_timeframe = "1d"

    MAX_HOLD_BARS = 45

    def evaluate(self, ctx: ScanContext) -> StrategyResult:
        return self.empty_result("Sector ETF data not wired up — strategy disabled")


# NOT registered until sector ETF data is wired.
# register(SectorRotationLeaderStrategy())
