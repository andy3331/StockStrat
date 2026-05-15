from datetime import datetime

from pydantic import BaseModel


class RecentSignalItem(BaseModel):
    id: int
    symbol: str
    strategy: str
    horizon: str
    signal_time: datetime
    confidence: float
    status: str
    target_hit: bool
    stop_hit: bool
    max_gain_pct: float | None
    max_loss_pct: float | None
    realized_pnl_pct: float | None
    exit_reason: str | None
    outcome_label: str
