from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.schemas.signal import IndicatorLine, IndicatorSummaryItem, RankedSignalResponse


TickerAnalysisTimeframe = Literal["5m", "15m", "1d", "1w"]
TickerIndicatorKey = Literal[
    "playbit_ema",
    "ema_20",
    "ema_50",
    "ema_200",
    "sma_50",
    "sma_200",
    "vwap",
]


class TickerChartBar(BaseModel):
    time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float | int


class TickerIndicatorChoice(BaseModel):
    key: str
    label: str
    selected: bool


class TickerStateSummary(BaseModel):
    playbit_state: str | None = None
    prior_playbit_state: str | None = None
    bars_in_current_state: int | None = None
    last_state_change_time: datetime | None = None
    distance_above_top_percent: float | None = None
    distance_below_bottom_percent: float | None = None
    channel_width_percent: float | None = None


class TickerAnalysisResponse(BaseModel):
    ticker: str
    timeframe: TickerAnalysisTimeframe
    provider: str
    latest_price: float | None = None
    as_of: datetime | None = None
    warnings: list[str] = []
    selected_indicators: list[str]
    available_indicators: list[TickerIndicatorChoice]
    chart_series: list[TickerChartBar]
    indicator_lines: list[IndicatorLine]
    indicator_summary: list[IndicatorSummaryItem]
    state_summary: TickerStateSummary
    active_signals: list[RankedSignalResponse]
