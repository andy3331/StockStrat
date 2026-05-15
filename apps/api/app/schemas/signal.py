from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.models.enums import Horizon, SignalStatus


class ScoreBreakdown(BaseModel):
    trend_alignment: float = 0
    volume_confirmation: float = 0
    setup_quality: float = 0
    risk_reward: float = 0
    recent_bias: float = 0
    market_context: float = 0
    historical_strategy_performance: float = 0


class ChartPoint(BaseModel):
    time: datetime
    close: float


class SignalChartBar(BaseModel):
    time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float | int


class IndicatorLinePoint(BaseModel):
    time: datetime
    value: float


class IndicatorLine(BaseModel):
    key: str
    label: str
    color: str
    points: list[IndicatorLinePoint]


class ThresholdOverlay(BaseModel):
    key: str
    label: str
    value: float
    color: str


class IndicatorSummaryItem(BaseModel):
    label: str
    value: float
    tone: str


class TradePlan(BaseModel):
    action_state: str
    summary: str
    entry_zone_low: float
    entry_zone_high: float
    current_price: float
    risk_per_share: float
    reward_per_share: float
    remaining_reward_per_share: float
    remaining_risk_per_share: float
    remaining_reward_to_risk: float
    reference_label: str
    reference_value: float
    is_too_late: bool
    guidance: list[str]


class ConfidenceCapItem(BaseModel):
    cap: int
    reason: str
    triggered: bool = True


class StrategyDecisionTarget(BaseModel):
    price: float
    type: str
    r_multiple: float | None = None
    reason: str
    confidence: float | None = None


class RiskRewardSummary(BaseModel):
    risk_per_share: float
    stop_distance_percent: float
    target1_r: float
    target2_r: float | None = None
    is_acceptable: bool


class StrategyDecisionExplanation(BaseModel):
    summary: str
    why_setup_exists: list[str] = []
    why_actionable_or_not: list[str] = []
    risk_explanation: str
    invalidation_explanation: str
    management_explanation: str | None = None


class StrategyDecisionPayload(BaseModel):
    trade_state: str
    suggested_action: str
    entry_quality: str | None = None
    setup_quality_score: float
    trade_quality_score: float
    confidence_score: float
    confidence_label: str
    legacy_confidence_score: float
    confidence_caps: list[ConfidenceCapItem] = []
    targets: list[StrategyDecisionTarget] = []
    risk_reward_summary: RiskRewardSummary
    explanation: StrategyDecisionExplanation


class ManagementTrigger(BaseModel):
    kind: str
    title: str
    detail: str


class ChartOverlays(BaseModel):
    indicator_lines: list[IndicatorLine]
    entry_zone_low: float | None
    entry_zone_high: float | None
    threshold_overlays: list[ThresholdOverlay] = []


class OutcomeDetails(BaseModel):
    outcome_label: str
    exit_reason: str | None
    exit_reason_label: str | None
    exit_summary: str
    close_trigger: str
    exit_time: datetime | None
    exit_price: float | None
    held_bars: int | None
    realized_pnl_pct: float | None
    max_gain_pct: float | None
    max_loss_pct: float | None
    was_partial: bool = False


class RankedSignalResponse(BaseModel):
    id: int
    strategy_id: int
    symbol: str
    strategy: str
    strategy_type: str
    strategy_tags: list[str] = []
    horizon: Horizon
    signal_time: datetime
    confidence: float
    entry: float
    stop: float
    target1: float
    target2: float | None
    risk_reward: float
    reasoning: list[str]
    warnings: list[str]
    status: SignalStatus
    score_breakdown: ScoreBreakdown
    chart_preview: list[ChartPoint]
    data_source: str
    scan_batch_id: str | None
    timeframe: str | None
    source_bar_time: str | None
    latest_market_price: float | None
    price_gap_pct: float | None
    data_age_minutes: int | None
    is_stale: bool
    signal_active: bool
    confirmation_state: str
    confidence_delta: float
    last_refreshed_at: str | None
    hard_invalidation: bool = False
    trigger_failures: list[str] = []
    invalidation_evidence: list[str] = []
    action_state: str
    is_too_late: bool
    entry_zone_low: float | None
    entry_zone_high: float | None
    raw_score: float | None = None
    is_calibrated: bool = False
    suggested_position_size_pct: float | None = None
    regime_score: float | None = None
    max_hold_bars: int | None = None
    management_state: str = "monitor"
    recommended_action: str = "hold"
    management_summary: str = ""
    management_guidance: list[str] = []
    management_trigger: ManagementTrigger | None = None
    watched: bool = False
    watched_at: datetime | None = None
    strategy_decision: StrategyDecisionPayload


class SignalDetailResponse(RankedSignalResponse):
    invalidation_conditions: list[str]
    similar_historical_signals: list[dict]
    backtest_summary: dict
    feature_snapshot: dict
    indicator_summary: list[IndicatorSummaryItem]
    trade_plan: TradePlan
    strategy_decision: StrategyDecisionPayload
    chart_overlays: ChartOverlays
    chart_series: list[SignalChartBar]
    outcome_details: OutcomeDetails | None = None


class WatchSignalResponse(BaseModel):
    signal_id: int
    watched: bool
    watched_at: datetime | None = None


class BacktestRequest(BaseModel):
    strategy_id: int
    symbol_list: list[str]
    lookback_days: int = Field(default=30, ge=1, le=730)
    timeframe: Literal["5m", "15m", "1d", "1w"] = "1d"


class BacktestTradeChartBar(BaseModel):
    time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float | int


class BacktestTradeIndicatorLinePoint(BaseModel):
    time: datetime
    value: float


class BacktestTradeIndicatorLine(BaseModel):
    key: str
    label: str
    color: str
    points: list[BacktestTradeIndicatorLinePoint]


class BacktestTradeThresholdOverlay(BaseModel):
    key: str
    label: str
    value: float
    color: str


class BacktestTradeRecord(BaseModel):
    symbol: str
    trigger_time: datetime | None
    exit_time: datetime | None
    entry: float
    stop: float
    target1: float
    target2: float | None
    exit_price: float | None
    exit_reason: str
    realized_pnl_pct: float | None
    held_bars: int | None
    confidence: float
    effective_confidence: float
    confidence_label: str
    entry_quality: str | None = None
    trade_state: str
    suggested_action: str
    target1_type: str | None = None
    target2_type: str | None = None
    was_partial: bool = False
    regime_trend: str | None = None
    setup_type: str | None = None
    signal_mode: str | None = None
    playbit_state: str | None = None
    setup_gate_failures: list[str] = []
    chart_series: list[BacktestTradeChartBar] = []
    indicator_lines: list[BacktestTradeIndicatorLine] = []
    threshold_overlays: list[BacktestTradeThresholdOverlay] = []
    entry_zone_low: float | None = None
    entry_zone_high: float | None = None


class BacktestResponse(BaseModel):
    run_id: int
    total_signals: int
    win_rate: float
    profitable_trade_rate: float | None = None
    full_target_win_rate: float | None = None
    partial_profit_rate: float | None = None
    average_gain: float
    average_loss: float
    expectancy: float
    confidence_bucket_accuracy: list[dict]
    diagnostics: dict | None = None
    walk_forward: dict | None = None
    execution_model: dict | None = None
    trades: list[BacktestTradeRecord] = []
    notes: list[str]


class StrategyWeightUpdateRequest(BaseModel):
    weights: ScoreBreakdown


class ScanRequest(BaseModel):
    horizon: Horizon | None = None
    replace_existing: bool = True
