from __future__ import annotations

from pydantic import BaseModel

from app.models.enums import Horizon, StrategyType
from app.schemas.signal import RankedSignalResponse


class StrategyDefinitionResponse(BaseModel):
    id: int
    name: str
    horizon: Horizon
    strategy_type: StrategyType
    strategy_tags: list[str] = []
    user_defined: bool = False
    description: str
    parameters_json: dict
    weights_json: dict
    enabled: bool
    sample_size: int = 0
    win_rate: float = 0
    below_threshold: bool = False
    meaningful_sample: bool = False
    current_guidance: str = ""
    management_coverage: str = "legacy"
    reliability_grade: str = "unverified"
    reliability_reason: str = ""
    backtest_engine: str = "legacy"


class StrategyToggleResponse(BaseModel):
    id: int
    enabled: bool
    current_guidance: str = ""


class StrategyScheduleItem(BaseModel):
    job_id: str
    label: str
    cadence: str
    next_run_hint: str


class StrategyScheduleResponse(BaseModel):
    timezone: str
    items: list[StrategyScheduleItem]


class CalibrationPayload(BaseModel):
    fitted_at: str | None = None
    sample_size: int = 0
    is_valid: bool = False
    brier_score: float | None = None
    bucket_accuracy: list[dict] = []
    reliability_diagram: list[dict] = []
    weights_version: int = 1


class LatestBacktestPayload(BaseModel):
    run_time: str | None = None
    total_signals: int = 0
    win_rate: float = 0
    expectancy: float = 0
    engine: str = "legacy"
    management_exit_rate: float = 0
    hard_management_exit_rate: float = 0
    soft_management_exit_rate: float = 0
    early_failure_rate: float = 0
    capped_rate: float = 0
    mean_test_win_rate: float = 0
    mean_test_expectancy: float = 0


class StrategyDetailResponse(StrategyDefinitionResponse):
    signals_count: int = 0
    avg_gain: float = 0
    avg_loss: float = 0
    calibration: CalibrationPayload | None = None
    latest_backtest: LatestBacktestPayload | None = None
    recent_samples: list[RankedSignalResponse] = []


class LearningMonitorResponse(BaseModel):
    strategy_id: int
    strategy_name: str
    horizon: Horizon
    current_weights: dict
    proposed_weight_changes: dict
    signals_count: int
    sample_size: int
    win_rate: float
    avg_gain: float
    avg_loss: float
    below_threshold: bool
    meaningful_sample: bool
    reason: str
    calibration: CalibrationPayload | None = None
