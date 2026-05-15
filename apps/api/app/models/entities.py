from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Optional

from sqlalchemy import JSON, Boolean, Date, DateTime, Enum, Float, ForeignKey, Index, Integer, BigInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import Horizon, SignalStatus, StrategyType


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Symbol(Base):
    __tablename__ = "symbols"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ticker: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    sector: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class PriceBar(Base):
    __tablename__ = "price_bars"
    __table_args__ = (
        Index("ix_price_bars_symbol_timeframe_timestamp", "symbol_id", "timeframe", "timestamp", unique=True),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    symbol_id: Mapped[int] = mapped_column(ForeignKey("symbols.id"))
    timeframe: Mapped[str] = mapped_column(String(8), index=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[int] = mapped_column(BigInteger)


class StrategyDefinition(Base):
    __tablename__ = "strategy_definitions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    horizon: Mapped[Horizon] = mapped_column(Enum(Horizon))
    strategy_type: Mapped[StrategyType] = mapped_column(Enum(StrategyType))
    description: Mapped[str] = mapped_column(Text)
    parameters_json: Mapped[dict] = mapped_column(JSON)
    weights_json: Mapped[dict] = mapped_column(JSON)
    weights_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    disabled_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class Signal(Base):
    __tablename__ = "signals"
    __table_args__ = (
        Index("ix_signals_scan_batch_id", "scan_batch_id"),
        Index(
            "ix_signals_symbol_strategy_batch",
            "symbol_id",
            "strategy_id",
            "scan_batch_id",
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol_id: Mapped[int] = mapped_column(ForeignKey("symbols.id"))
    strategy_id: Mapped[int] = mapped_column(ForeignKey("strategy_definitions.id"))
    horizon: Mapped[Horizon] = mapped_column(Enum(Horizon))
    signal_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    # Identifies the scan run that produced this signal. Promoted from reasoning_json
    # to a real column so the latest batch can be queried via index and so we can
    # upsert by (symbol, strategy, batch) instead of deleting prior rows.
    scan_batch_id: Mapped[str] = mapped_column(String(64))
    # Cohort tag tracking the strategy weight version active at trigger time.
    # Required so calibration and learning don't mix cohorts when weights change.
    strategy_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    # Promoted from reasoning_json so we can filter by source/timeframe without
    # dialect-specific JSON path operators. JSON still holds the rich detail.
    data_source: Mapped[str] = mapped_column(String(32), default="mock", server_default="mock")
    timeframe: Mapped[str] = mapped_column(String(8), default="1d", server_default="1d")
    entry_price: Mapped[float] = mapped_column(Float)
    stop_price: Mapped[float] = mapped_column(Float)
    target_1: Mapped[float] = mapped_column(Float)
    target_2: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    confidence_score: Mapped[float] = mapped_column(Float)
    reasoning_json: Mapped[dict] = mapped_column(JSON)
    score_breakdown_json: Mapped[dict] = mapped_column(JSON)
    warnings_json: Mapped[list] = mapped_column(JSON)
    invalidation_json: Mapped[list] = mapped_column(JSON)
    status: Mapped[SignalStatus] = mapped_column(Enum(SignalStatus), default=SignalStatus.OPEN)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    symbol: Mapped[Symbol] = relationship()
    strategy: Mapped[StrategyDefinition] = relationship()
    features: Mapped[Optional["SignalFeature"]] = relationship(back_populates="signal", uselist=False)
    outcome: Mapped[Optional["SignalOutcome"]] = relationship(back_populates="signal", uselist=False)


class ScanRun(Base):
    __tablename__ = "scan_runs"
    __table_args__ = (
        Index("ix_scan_runs_completed_at", "completed_at"),
        Index("ix_scan_runs_source_completed_at", "source", "completed_at"),
        Index("ix_scan_runs_horizon_source_completed_at", "horizon", "source", "completed_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scan_batch_id: Mapped[str] = mapped_column(String(96), unique=True, index=True)
    source: Mapped[str] = mapped_column(String(16), index=True)  # manual | scheduled
    horizon: Mapped[Optional[Horizon]] = mapped_column(Enum(Horizon), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="running", server_default="running")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    signals_created: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    symbols_scanned: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    strategies_scanned: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class SignalFeature(Base):
    """Full chart + metric snapshot persisted at trigger time.

    Why both flat columns and JSON: flat columns let SQL queries filter / sort
    cheaply (e.g. "show me all signals with rsi < 35"), while the JSON dump is
    the lossless source for retraining. Phase 5's logistic regression reads the
    flat metric_*_input columns directly.
    """

    __tablename__ = "signal_features"

    signal_id: Mapped[int] = mapped_column(ForeignKey("signals.id"), primary_key=True)

    # Legacy chart features.
    rsi: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    macd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rel_volume: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    atr: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    distance_from_vwap: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    trend_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    market_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    risk_reward: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # Centralized metric inputs at trigger time (0..max for each component).
    # These are the columns the Phase 5 learner regresses against outcomes.
    metric_trend_alignment: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    metric_volume_confirmation: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    metric_setup_quality: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    metric_risk_reward: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    metric_recent_bias: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    metric_market_context: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    metric_historical_strategy_performance: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # MarketRegime snapshot at trigger time.
    regime_trend: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    regime_volatility: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    regime_breadth_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    regime_spy_above_200sma: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    regime_vix_level: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    regime_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # Suggested position size as a percent of account (1% risk default).
    suggested_position_size_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # The full lossless feature dump. Every chart-derived measurement that
    # influenced the trigger lives in here for retraining.
    feature_snapshot_json: Mapped[dict] = mapped_column(JSON)

    signal: Mapped[Signal] = relationship(back_populates="features")


class SignalOutcome(Base):
    __tablename__ = "signal_outcomes"

    signal_id: Mapped[int] = mapped_column(ForeignKey("signals.id"), primary_key=True)
    target_hit: Mapped[bool] = mapped_column(Boolean, default=False)
    stop_hit: Mapped[bool] = mapped_column(Boolean, default=False)
    max_gain_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    max_loss_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    outcome_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # Bar-walker fields. exit_reason ∈ {"target1","target2","stop","time_stop","ambiguous"}.
    exit_reason: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    exit_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    exit_time: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    held_bars: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    realized_pnl_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # True if a partial exit took place at target_1 before the rest closed at stop or
    # target_2 (so realized_pnl_pct reflects a blended fill rather than a single touch).
    was_partial: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    evaluated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    signal: Mapped[Signal] = relationship(back_populates="outcome")


class WatchlistEntry(Base):
    __tablename__ = "watchlist_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    signal_id: Mapped[int] = mapped_column(ForeignKey("signals.id"), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    signal: Mapped[Signal] = relationship()


class BacktestRun(Base):
    __tablename__ = "backtest_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    lookback_days: Mapped[int] = mapped_column(Integer)
    strategy_id: Mapped[int] = mapped_column(ForeignKey("strategy_definitions.id"))
    symbol_universe_json: Mapped[list] = mapped_column(JSON)
    timeframe: Mapped[str] = mapped_column(String(8))
    results_json: Mapped[dict] = mapped_column(JSON)


class StrategyPerformanceDaily(Base):
    __tablename__ = "strategy_performance_daily"
    __table_args__ = (Index("ix_strategy_performance_daily_strategy_date", "strategy_id", "as_of_date", unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    strategy_id: Mapped[int] = mapped_column(ForeignKey("strategy_definitions.id"))
    as_of_date: Mapped[date] = mapped_column(Date)
    signals_count: Mapped[int] = mapped_column(Integer)
    win_rate: Mapped[float] = mapped_column(Float)
    avg_gain: Mapped[float] = mapped_column(Float)
    avg_loss: Mapped[float] = mapped_column(Float)
    calibration_json: Mapped[dict] = mapped_column(JSON)
    proposed_weight_changes_json: Mapped[dict] = mapped_column(JSON)


class StrategyCalibration(Base):
    """Persisted isotonic calibration for one strategy + weights_version cohort.

    Phase 4 fits this nightly. The scanner consults the latest row per strategy
    when scoring a new signal so the displayed `confidence` is the *empirical*
    hit rate corresponding to that raw score, not the raw score itself.
    """

    __tablename__ = "strategy_calibrations"
    __table_args__ = (
        Index(
            "ix_strategy_calibrations_strategy_version",
            "strategy_id",
            "weights_version",
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    strategy_id: Mapped[int] = mapped_column(ForeignKey("strategy_definitions.id"))
    weights_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    fitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    sample_size: Mapped[int] = mapped_column(Integer, default=0)
    brier_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # Isotonic breakpoints: parallel lists of x (raw score) and y (empirical %).
    x_breaks_json: Mapped[list] = mapped_column(JSON)
    y_values_json: Mapped[list] = mapped_column(JSON)
    # Bucket accuracy table for the UI (list of {bucket, samples, accuracy, ...}).
    bucket_accuracy_json: Mapped[list] = mapped_column(JSON)
    # Reliability points for the diagram.
    reliability_diagram_json: Mapped[list] = mapped_column(JSON)
    is_valid: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
