import os
from contextlib import asynccontextmanager
import logging

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session, joinedload

from app.db.base import Base
from app.db.session import engine, get_db
from app.models.entities import BacktestRun, ScanRun, Signal, StrategyDefinition, WatchlistEntry
from app.models.enums import Horizon, SignalStatus, StrategyType
from app.schemas.dashboard import RecentSignalItem
from app.schemas.signal import BacktestRequest, BacktestResponse, RankedSignalResponse, ScanRequest, SignalDetailResponse, WatchSignalResponse
from app.schemas.strategy import (
    LearningMonitorResponse,
    StrategyDefinitionResponse,
    StrategyDetailResponse,
    StrategyScheduleResponse,
    StrategyToggleResponse,
)
from app.schemas.ticker import TickerAnalysisResponse, TickerAnalysisTimeframe
from app.services.backtest import run_backtest
from app.services.learning import run_daily_learning_job
from app.services.market_data import get_market_data_source_name, get_market_data_status
from app.services.outcomes import evaluate_signal_outcomes, summarize_strategy_health
from app.services.scanner import run_scan
from app.services.seed import seed_reference_data
from app.services.serializers import serialize_signal
from app.services.signal_refresh import refresh_signal
from app.services.ticker_analysis import analyze_ticker
from app.jobs.scheduler import SCHEDULE_SUMMARY


# When the app is running on the mock provider (no Alpaca creds), refuse to run
# scans or backtests by default — every output is random-walk noise and should
# not be confused with real signals. Setting ALLOW_MOCK_RESULTS=true (env) opts
# in for tests / dev demos.
def _mock_results_allowed() -> bool:
    return os.environ.get("ALLOW_MOCK_RESULTS", "").lower() in {"1", "true", "yes"}


def _refuse_if_mock_active() -> None:
    if get_market_data_source_name() == "mock" and not _mock_results_allowed():
        raise HTTPException(
            status_code=412,
            detail=(
                "Refusing to run on mock data: set Alpaca API keys, or set the "
                "ALLOW_MOCK_RESULTS=true environment variable to override "
                "(testing/demo only — outputs are random)."
            ),
        )

logger = logging.getLogger(__name__)

NORMALIZED_MANAGEMENT_STRATEGIES = {
    StrategyType.VWAP_RECLAIM,
    StrategyType.OPENING_RANGE_BREAKOUT,
    StrategyType.EMA_TREND_CONTINUATION,
    StrategyType.RELATIVE_STRENGTH_PULLBACK,
    StrategyType.DAILY_DEMAND_ZONE,
    StrategyType.PRIOR_DAY_LEVEL_REACTION,
    StrategyType.LONG_TERM_TREND_ALIGNMENT,
    StrategyType.STAGE_2_BREAKOUT,
    StrategyType.VOLATILITY_CONTRACTION_BREAKOUT,
    StrategyType.RSI_RESET,
    StrategyType.DAILY_BULL_FLAG,
    StrategyType.PLAYBIT_EMA_LONG_SWING,
}

RELIABILITY_UNVERIFIED = "unverified"
RELIABILITY_LOGIC_VALIDATED = "logic_validated"
RELIABILITY_BACKTESTED = "backtested"
RELIABILITY_WALK_FORWARD_VALIDATED = "walk_forward_validated"
RELIABILITY_LIVE_PAPER_VALIDATED = "live_paper_validated"


def _strategy_tags(strategy: StrategyDefinition) -> list[str]:
    params = strategy.parameters_json or {}
    tags: list[str] = []
    if params.get("user_defined"):
        tags.append("user_defined")
    if params.get("scan_window") == "end_of_day":
        tags.append("end_of_day")
    family = params.get("strategy_family")
    if isinstance(family, str) and family:
        tags.append(family)
    return tags


def _recent_outcome_label(signal: Signal, outcome) -> str:
    if signal.status == SignalStatus.OPEN or outcome is None:
        return "Pending"

    exit_reason = outcome.exit_reason
    realized = outcome.realized_pnl_pct

    if exit_reason in {"target1", "target2"}:
        return "Successful"
    if exit_reason in {"stop", "ambiguous"}:
        return "Stopped out"
    if exit_reason == "time_stop":
        if realized is None or abs(realized) < 0.05:
            return "Expired flat"
        return "Expired gain" if realized > 0 else "Expired loss"

    if signal.status == SignalStatus.TARGET_HIT:
        return "Successful"
    if signal.status == SignalStatus.STOPPED:
        return "Stopped out"
    if signal.status == SignalStatus.EXPIRED:
        return "Expired"
    return "Pending"


def _strategy_management_coverage(strategy: StrategyDefinition) -> str:
    if strategy.strategy_type in NORMALIZED_MANAGEMENT_STRATEGIES:
        return "normalized"
    return "legacy"


def _strategy_reliability_grade(strategy: StrategyDefinition, summary: dict) -> str:
    sample_size = int(summary.get("sample_size", 0) or 0)
    meaningful_sample = bool(summary.get("meaningful_sample", False))
    calibration = summary.get("calibration") or {}
    calibration_valid = bool(calibration.get("is_valid")) if isinstance(calibration, dict) else False

    if strategy.strategy_type in NORMALIZED_MANAGEMENT_STRATEGIES:
        if calibration_valid and sample_size >= 50:
            return "backtested"
        if meaningful_sample or sample_size >= 15:
            return "logic_validated"
        return "logic_validated"
    return "unverified"


def _strategy_backtest_engine(strategy: StrategyDefinition) -> str:
    return "legacy"


def _latest_backtest_by_strategy(db: Session) -> dict[int, BacktestRun]:
    rows = db.query(BacktestRun).order_by(BacktestRun.run_time.desc()).all()
    latest: dict[int, BacktestRun] = {}
    for row in rows:
        latest.setdefault(row.strategy_id, row)
    return latest


def _strategy_backtest_engine_from_run(strategy: StrategyDefinition, latest_run: BacktestRun | None) -> str:
    if latest_run is None:
        return "transitioning" if strategy.strategy_type in NORMALIZED_MANAGEMENT_STRATEGIES else "legacy"
    results = latest_run.results_json or {}
    decision_model = results.get("decision_model") if isinstance(results, dict) else None
    if isinstance(decision_model, dict) and decision_model.get("enabled"):
        return "decision_aware"
    return "legacy"


def _latest_backtest_payload(strategy: StrategyDefinition, latest_run: BacktestRun | None) -> dict | None:
    if latest_run is None:
        return None
    results = latest_run.results_json or {}
    false_trigger = results.get("false_trigger_summary", {}) if isinstance(results, dict) else {}
    cap_impact = results.get("confidence_cap_impact", {}) if isinstance(results, dict) else {}
    walk_forward = results.get("walk_forward", {}) if isinstance(results, dict) else {}
    return {
        "run_time": latest_run.run_time.isoformat() if latest_run.run_time else None,
        "total_signals": int(results.get("total_signals", 0) or 0) if isinstance(results, dict) else 0,
        "win_rate": float(results.get("win_rate", 0) or 0) if isinstance(results, dict) else 0.0,
        "expectancy": float(results.get("expectancy", 0) or 0) if isinstance(results, dict) else 0.0,
        "engine": _strategy_backtest_engine_from_run(strategy, latest_run),
        "management_exit_rate": float(false_trigger.get("management_exit_rate", 0) or 0),
        "early_failure_rate": float(false_trigger.get("early_failure_rate", 0) or 0),
        "capped_rate": float(cap_impact.get("capped_rate", 0) or 0),
        "hard_management_exit_rate": float(false_trigger.get("hard_management_exit_rate", 0) or 0),
        "soft_management_exit_rate": float(false_trigger.get("soft_management_exit_rate", 0) or 0),
        "mean_test_win_rate": float(walk_forward.get("mean_test_win_rate", 0) or 0) if isinstance(walk_forward, dict) else 0.0,
        "mean_test_expectancy": float(walk_forward.get("mean_test_expectancy", 0) or 0) if isinstance(walk_forward, dict) else 0.0,
    }


def _live_paper_validation_ready(summary: dict) -> bool:
    sample_size = int(summary.get("sample_size", 0) or 0)
    meaningful_sample = bool(summary.get("meaningful_sample", False))
    return meaningful_sample and sample_size >= 20


def _strategy_reliability_grade_with_backtest(
    strategy: StrategyDefinition,
    summary: dict,
    latest_run: BacktestRun | None,
) -> str:
    sample_size = int(summary.get("sample_size", 0) or 0)
    meaningful_sample = bool(summary.get("meaningful_sample", False))
    calibration = summary.get("calibration") or {}
    calibration_valid = bool(calibration.get("is_valid")) if isinstance(calibration, dict) else False
    engine = _strategy_backtest_engine_from_run(strategy, latest_run)

    if engine == "decision_aware":
        run_results = latest_run.results_json or {}
        total_signals = int(run_results.get("total_signals", 0) or 0) if isinstance(run_results, dict) else 0
        false_trigger = run_results.get("false_trigger_summary", {}) if isinstance(run_results, dict) else {}
        early_failure_rate = float(false_trigger.get("early_failure_rate", 100) or 100)
        walk_forward = run_results.get("walk_forward", {}) if isinstance(run_results, dict) else {}
        mean_test_expectancy = float(walk_forward.get("mean_test_expectancy", 0) or 0) if isinstance(walk_forward, dict) else 0.0
        mean_test_win_rate = float(walk_forward.get("mean_test_win_rate", 0) or 0) if isinstance(walk_forward, dict) else 0.0

        if (
            calibration_valid
            and total_signals >= 50
            and mean_test_expectancy > 0
            and mean_test_win_rate >= 50
        ):
            if _live_paper_validation_ready(summary):
                return RELIABILITY_LIVE_PAPER_VALIDATED
            return RELIABILITY_WALK_FORWARD_VALIDATED
        if calibration_valid and total_signals >= 30 and early_failure_rate <= 35:
            return RELIABILITY_BACKTESTED
        return RELIABILITY_LOGIC_VALIDATED

    if strategy.strategy_type in NORMALIZED_MANAGEMENT_STRATEGIES:
        if meaningful_sample or sample_size >= 15:
            return RELIABILITY_LOGIC_VALIDATED
        return RELIABILITY_LOGIC_VALIDATED
    return RELIABILITY_UNVERIFIED


def _strategy_reliability_reason(
    strategy: StrategyDefinition,
    summary: dict,
    latest_run: BacktestRun | None,
) -> str:
    engine = _strategy_backtest_engine_from_run(strategy, latest_run)
    sample_size = int(summary.get("sample_size", 0) or 0)
    calibration = summary.get("calibration") or {}
    calibration_valid = bool(calibration.get("is_valid")) if isinstance(calibration, dict) else False

    if latest_run is not None and engine == "decision_aware":
        results = latest_run.results_json or {}
        total_signals = int(results.get("total_signals", 0) or 0) if isinstance(results, dict) else 0
        false_trigger = results.get("false_trigger_summary", {}) if isinstance(results, dict) else {}
        early_failure_rate = float(false_trigger.get("early_failure_rate", 0) or 0)
        walk_forward = results.get("walk_forward", {}) if isinstance(results, dict) else {}
        mean_test_expectancy = float(walk_forward.get("mean_test_expectancy", 0) or 0) if isinstance(walk_forward, dict) else 0.0
        mean_test_win_rate = float(walk_forward.get("mean_test_win_rate", 0) or 0) if isinstance(walk_forward, dict) else 0.0

        if (
            calibration_valid
            and total_signals >= 50
            and mean_test_expectancy > 0
            and mean_test_win_rate >= 50
        ):
            if _live_paper_validation_ready(summary):
                return "Walk-forward evidence is positive and this strategy also has a meaningful cohort of real paper-tracked outcomes in the live system."
            return "Decision-aware backtest, valid calibration, and positive walk-forward test expectancy are all in place."
        if calibration_valid and total_signals >= 30 and early_failure_rate <= 35:
            return "Decision-aware backtest evidence is available with acceptable early-failure behavior and a valid calibration cohort."
        return "Decision-aware backtest evidence exists, but it has not yet cleared the stronger calibration and walk-forward thresholds."

    if strategy.strategy_type in NORMALIZED_MANAGEMENT_STRATEGIES:
        if sample_size >= 15:
            return "Strategy logic and live-management rules are normalized, with enough resolved samples to treat it as logic-validated."
        return "Strategy logic and live-management rules are normalized, but reliability is still waiting on deeper backtest evidence."

    return "This strategy is still using the older legacy management and reliability model."


def _watch_lookup(db: Session) -> dict[int, WatchlistEntry]:
    return {entry.signal_id: entry for entry in db.query(WatchlistEntry).all()}


def _serialize_scan_run(run: ScanRun | None) -> dict | None:
    if run is None:
        return None
    return {
        "scan_batch_id": run.scan_batch_id,
        "source": run.source,
        "horizon": run.horizon.value if run.horizon else "all",
        "status": run.status,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        "signals_created": run.signals_created,
        "symbols_scanned": run.symbols_scanned,
        "strategies_scanned": run.strategies_scanned,
        "error_message": run.error_message,
    }


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup: ensure schema + seed reference data, then start the background
    scheduler that runs outcome eval, learning, and scheduled scans. Shutdown
    stops the scheduler cleanly."""
    Base.metadata.create_all(bind=engine)
    with Session(bind=engine) as db:
        seed_reference_data(db)

    # Build + start the scheduler. Disabled in tests via env flag.
    scheduler = None
    if os.environ.get("DISABLE_SCHEDULER", "").lower() not in {"1", "true", "yes"}:
        from app.jobs.scheduler import build_scheduler

        scheduler = build_scheduler()
        scheduler.start()
        logger.info("Background scheduler started; data source: %s", get_market_data_source_name())
    else:
        logger.info("Background scheduler disabled by env; data source: %s", get_market_data_source_name())

    try:
        yield
    finally:
        if scheduler is not None:
            scheduler.shutdown(wait=False)


app = FastAPI(title="StockStrat API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    # Lock down to local dev origins by default; override via env in deployment.
allow_origins=["http://localhost:3001", "http://127.0.0.1:3001"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def healthcheck():
    return {"status": "ok", "market_data_source": get_market_data_source_name()}


@app.get("/system/status")
def system_status(db: Session = Depends(get_db)):
    latest_completed = (
        db.query(ScanRun)
        .filter(ScanRun.status == "completed")
        .order_by(ScanRun.completed_at.desc())
        .first()
    )
    latest_manual = (
        db.query(ScanRun)
        .filter(ScanRun.status == "completed", ScanRun.source == "manual")
        .order_by(ScanRun.completed_at.desc())
        .first()
    )
    latest_scheduled = (
        db.query(ScanRun)
        .filter(ScanRun.status == "completed", ScanRun.source == "scheduled")
        .order_by(ScanRun.completed_at.desc())
        .first()
    )
    latest_scheduled_by_horizon = {}
    for horizon in Horizon:
        run = (
            db.query(ScanRun)
            .filter(ScanRun.status == "completed", ScanRun.source == "scheduled", ScanRun.horizon == horizon)
            .order_by(ScanRun.completed_at.desc())
            .first()
        )
        latest_scheduled_by_horizon[horizon.value] = _serialize_scan_run(run)
    return {
        "status": "ok",
        "market_data": get_market_data_status(),
        "last_scan_at": latest_completed.completed_at.isoformat() if latest_completed and latest_completed.completed_at else None,
        "last_completed_scan": _serialize_scan_run(latest_completed),
        "last_manual_scan": _serialize_scan_run(latest_manual),
        "last_scheduled_scan": _serialize_scan_run(latest_scheduled),
        "last_scheduled_scan_by_horizon": latest_scheduled_by_horizon,
    }


@app.get("/system/schedule", response_model=StrategyScheduleResponse)
def get_system_schedule():
    return {
        "timezone": "America/New_York",
        "items": SCHEDULE_SUMMARY,
    }


@app.get("/signals/top", response_model=list[RankedSignalResponse])
def get_top_signals(
    horizon: Horizon = Query(...),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    active_source = get_market_data_source_name()
    latest_batch_id = (
        db.query(ScanRun.scan_batch_id)
        .filter(ScanRun.status == "completed")
        .filter(ScanRun.horizon == horizon)
        .order_by(ScanRun.completed_at.desc())
        .limit(1)
        .scalar()
    )

    query = (
        db.query(Signal)
        .options(joinedload(Signal.symbol), joinedload(Signal.strategy), joinedload(Signal.features))
        .filter(Signal.horizon == horizon)
        .filter(Signal.data_source == active_source)
    )
    if latest_batch_id:
        query = query.filter(Signal.scan_batch_id == latest_batch_id)
    signals = query.order_by(Signal.confidence_score.desc()).limit(limit).all()
    watch_lookup = _watch_lookup(db)
    return [
        serialize_signal(
            signal,
            db=db,
            watched=signal.id in watch_lookup,
            watched_at=watch_lookup[signal.id].created_at if signal.id in watch_lookup else None,
        )
        for signal in signals
    ]


@app.get("/signals/recent", response_model=list[RecentSignalItem])
def get_recent_signals(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    status_filter: str | None = Query(default=None, pattern="^(open|resolved|all)$"),
    db: Session = Depends(get_db),
):
    # Outcomes are now refreshed on a 5-min schedule (see app/jobs/scheduler.py),
    # not on every list call — keeps the endpoint snappy and avoids hammering
    # the data provider per request.
    #
    # The tape prioritizes *resolved* signals (target hit, stopped, expired) so
    # that a fresh scan doesn't flood the tape with all-Pending entries, pushing
    # previously-visible outcomes out of the limit window.
    active_source = get_market_data_source_name()

    if status_filter == "open":
        # Only open/pending signals.
        signals = (
            db.query(Signal)
            .options(joinedload(Signal.symbol), joinedload(Signal.strategy), joinedload(Signal.outcome))
            .filter(Signal.data_source == active_source)
            .filter(Signal.status == SignalStatus.OPEN)
            .order_by(Signal.signal_time.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
    elif status_filter == "resolved":
        # Only resolved signals.
        signals = (
            db.query(Signal)
            .options(joinedload(Signal.symbol), joinedload(Signal.strategy), joinedload(Signal.outcome))
            .filter(Signal.data_source == active_source)
            .filter(Signal.status != SignalStatus.OPEN)
            .order_by(Signal.signal_time.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
    else:
        # Default: resolved first, then open to fill remaining slots.
        # When paginating (offset > 0), fall back to simple time-ordered.
        if offset > 0:
            signals = (
                db.query(Signal)
                .options(joinedload(Signal.symbol), joinedload(Signal.strategy), joinedload(Signal.outcome))
                .filter(Signal.data_source == active_source)
                .order_by(Signal.signal_time.desc())
                .offset(offset)
                .limit(limit)
                .all()
            )
        else:
            # First page: resolved first, then open.
            resolved = (
                db.query(Signal)
                .options(joinedload(Signal.symbol), joinedload(Signal.strategy), joinedload(Signal.outcome))
                .filter(Signal.data_source == active_source)
                .filter(Signal.status != SignalStatus.OPEN)
                .order_by(Signal.signal_time.desc())
                .limit(limit)
                .all()
            )
            remaining = limit - len(resolved)
            open_signals: list = []
            if remaining > 0:
                open_signals = (
                    db.query(Signal)
                    .options(joinedload(Signal.symbol), joinedload(Signal.strategy), joinedload(Signal.outcome))
                    .filter(Signal.data_source == active_source)
                    .filter(Signal.status == SignalStatus.OPEN)
                    .order_by(Signal.signal_time.desc())
                    .limit(remaining)
                    .all()
                )
            signals = resolved + open_signals
    items = []
    for signal in signals:
        outcome = signal.outcome
        outcome_label = _recent_outcome_label(signal, outcome)
        items.append(
            {
                "id": signal.id,
                "symbol": signal.symbol.ticker,
                "strategy": signal.strategy.name,
                "horizon": signal.horizon.value,
                "signal_time": signal.signal_time,
                "confidence": round(signal.confidence_score, 2),
                "status": signal.status.value,
                "target_hit": outcome.target_hit if outcome else False,
                "stop_hit": outcome.stop_hit if outcome else False,
                "max_gain_pct": outcome.max_gain_pct if outcome else None,
                "max_loss_pct": outcome.max_loss_pct if outcome else None,
                "realized_pnl_pct": outcome.realized_pnl_pct if outcome else None,
                "exit_reason": outcome.exit_reason if outcome else None,
                "outcome_label": outcome_label,
            }
        )
    return items


@app.get("/signals/{signal_id}", response_model=SignalDetailResponse)
def get_signal_detail(signal_id: int, db: Session = Depends(get_db)):
    signal = (
        db.query(Signal)
        .options(joinedload(Signal.symbol), joinedload(Signal.strategy), joinedload(Signal.features))
        .filter(Signal.id == signal_id)
        .first()
    )
    if signal is None:
        raise HTTPException(status_code=404, detail="Signal not found")
    watch = db.query(WatchlistEntry).filter(WatchlistEntry.signal_id == signal.id).one_or_none()
    return serialize_signal(signal, include_chart_series=True, db=db, watched=watch is not None, watched_at=watch.created_at if watch else None)


@app.get("/tickers/{ticker}/analysis", response_model=TickerAnalysisResponse)
def get_ticker_analysis(
    ticker: str,
    timeframe: TickerAnalysisTimeframe = Query(default="1d"),
    indicators: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    indicator_keys = [item.strip() for item in (indicators or "").split(",") if item.strip()]
    try:
        return analyze_ticker(db, ticker=ticker, timeframe=timeframe, indicator_keys=indicator_keys)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/signals/{signal_id}/refresh", response_model=SignalDetailResponse)
def post_refresh_signal(signal_id: int, db: Session = Depends(get_db)):
    signal = refresh_signal(db, signal_id)
    if signal is None:
        raise HTTPException(status_code=404, detail="Signal not found")
    watch = db.query(WatchlistEntry).filter(WatchlistEntry.signal_id == signal.id).one_or_none()
    return serialize_signal(signal, include_chart_series=True, db=db, watched=watch is not None, watched_at=watch.created_at if watch else None)


@app.get("/watchlist", response_model=list[RankedSignalResponse])
def get_watchlist(db: Session = Depends(get_db)):
    entries = (
        db.query(WatchlistEntry)
        .join(Signal, Signal.id == WatchlistEntry.signal_id)
        .options(
            joinedload(WatchlistEntry.signal).joinedload(Signal.symbol),
            joinedload(WatchlistEntry.signal).joinedload(Signal.strategy),
            joinedload(WatchlistEntry.signal).joinedload(Signal.features),
            joinedload(WatchlistEntry.signal).joinedload(Signal.outcome),
        )
        .order_by(WatchlistEntry.created_at.desc())
        .all()
    )

    refreshed: list[tuple[Signal, WatchlistEntry]] = []
    for entry in entries:
        signal = entry.signal
        if signal.status in {SignalStatus.OPEN, SignalStatus.INVALIDATED}:
            refreshed_signal = refresh_signal(db, signal.id)
            signal = refreshed_signal or signal
        refreshed.append((signal, entry))

    return [
        serialize_signal(signal, db=db, watched=True, watched_at=entry.created_at)
        for signal, entry in refreshed
    ]


@app.post("/watchlist/{signal_id}", response_model=WatchSignalResponse)
def post_watch_signal(signal_id: int, db: Session = Depends(get_db)):
    signal = db.query(Signal).filter(Signal.id == signal_id).one_or_none()
    if signal is None:
        raise HTTPException(status_code=404, detail="Signal not found")

    existing = db.query(WatchlistEntry).filter(WatchlistEntry.signal_id == signal_id).one_or_none()
    if existing is not None:
        return {"signal_id": signal_id, "watched": True, "watched_at": existing.created_at}

    entry = WatchlistEntry(signal_id=signal_id)
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return {"signal_id": signal_id, "watched": True, "watched_at": entry.created_at}


@app.delete("/watchlist/{signal_id}", response_model=WatchSignalResponse)
def delete_watch_signal(signal_id: int, db: Session = Depends(get_db)):
    existing = db.query(WatchlistEntry).filter(WatchlistEntry.signal_id == signal_id).one_or_none()
    if existing is None:
        return {"signal_id": signal_id, "watched": False, "watched_at": None}

    db.delete(existing)
    db.commit()
    return {"signal_id": signal_id, "watched": False, "watched_at": None}


@app.post("/backtests/run", response_model=BacktestResponse)
def post_run_backtest(payload: BacktestRequest, db: Session = Depends(get_db)):
    _refuse_if_mock_active()
    run = run_backtest(db, payload.strategy_id, payload.symbol_list, payload.lookback_days, payload.timeframe)
    return {"run_id": run.id, **run.results_json}


@app.get("/strategies", response_model=list[StrategyDefinitionResponse])
def get_strategies(db: Session = Depends(get_db)):
    summaries = {row["strategy_id"]: row for row in summarize_strategy_health(db)}
    latest_backtests = _latest_backtest_by_strategy(db)
    strategies = db.query(StrategyDefinition).order_by(StrategyDefinition.horizon, StrategyDefinition.name).all()
    return [
        {
            "id": strategy.id,
            "name": strategy.name,
            "horizon": strategy.horizon,
            "strategy_type": strategy.strategy_type,
            "strategy_tags": _strategy_tags(strategy),
            "user_defined": bool((strategy.parameters_json or {}).get("user_defined")),
            "description": strategy.description,
            "parameters_json": strategy.parameters_json,
            "weights_json": strategy.weights_json,
            "enabled": strategy.enabled,
            "sample_size": summaries.get(strategy.id, {}).get("sample_size", 0),
            "win_rate": summaries.get(strategy.id, {}).get("win_rate", 0),
            "below_threshold": summaries.get(strategy.id, {}).get("below_threshold", False),
            "meaningful_sample": summaries.get(strategy.id, {}).get("meaningful_sample", False),
            "current_guidance": summaries.get(strategy.id, {}).get("reason", "No guidance yet."),
            "management_coverage": _strategy_management_coverage(strategy),
            "reliability_grade": _strategy_reliability_grade_with_backtest(strategy, summaries.get(strategy.id, {}), latest_backtests.get(strategy.id)),
            "reliability_reason": _strategy_reliability_reason(strategy, summaries.get(strategy.id, {}), latest_backtests.get(strategy.id)),
            "backtest_engine": _strategy_backtest_engine_from_run(strategy, latest_backtests.get(strategy.id)),
        }
        for strategy in strategies
    ]


@app.get("/strategies/{strategy_id}", response_model=StrategyDetailResponse)
def get_strategy_detail(strategy_id: int, db: Session = Depends(get_db)):
    summaries = {row["strategy_id"]: row for row in summarize_strategy_health(db)}
    latest_backtests = _latest_backtest_by_strategy(db)
    strategy = db.query(StrategyDefinition).filter(StrategyDefinition.id == strategy_id).one_or_none()
    if strategy is None:
        raise HTTPException(status_code=404, detail="Strategy not found")

    summary = summaries.get(strategy.id, {})
    active_source = get_market_data_source_name()
    watch_lookup = _watch_lookup(db)
    samples = (
        db.query(Signal)
        .options(joinedload(Signal.symbol), joinedload(Signal.strategy), joinedload(Signal.features), joinedload(Signal.outcome))
        .filter(Signal.strategy_id == strategy.id)
        .filter(Signal.data_source == active_source)
        .order_by(Signal.signal_time.desc())
        .limit(20)
        .all()
    )
    return {
        "id": strategy.id,
        "name": strategy.name,
        "horizon": strategy.horizon,
        "strategy_type": strategy.strategy_type,
        "strategy_tags": _strategy_tags(strategy),
        "user_defined": bool((strategy.parameters_json or {}).get("user_defined")),
        "description": strategy.description,
        "parameters_json": strategy.parameters_json,
        "weights_json": strategy.weights_json,
        "enabled": strategy.enabled,
        "sample_size": summary.get("sample_size", 0),
        "win_rate": summary.get("win_rate", 0),
        "below_threshold": summary.get("below_threshold", False),
        "meaningful_sample": summary.get("meaningful_sample", False),
        "current_guidance": summary.get("reason", "No guidance yet."),
        "management_coverage": _strategy_management_coverage(strategy),
        "reliability_grade": _strategy_reliability_grade_with_backtest(strategy, summary, latest_backtests.get(strategy.id)),
        "reliability_reason": _strategy_reliability_reason(strategy, summary, latest_backtests.get(strategy.id)),
        "backtest_engine": _strategy_backtest_engine_from_run(strategy, latest_backtests.get(strategy.id)),
        "signals_count": summary.get("signals_count", 0),
        "avg_gain": summary.get("avg_gain", 0),
        "avg_loss": summary.get("avg_loss", 0),
        "calibration": summary.get("calibration"),
        "latest_backtest": _latest_backtest_payload(strategy, latest_backtests.get(strategy.id)),
        "recent_samples": [
            serialize_signal(
                signal,
                db=db,
                watched=signal.id in watch_lookup,
                watched_at=watch_lookup[signal.id].created_at if signal.id in watch_lookup else None,
            )
            for signal in samples
        ],
    }


@app.post("/strategies/{strategy_id}/toggle", response_model=StrategyToggleResponse)
def post_toggle_strategy(
    strategy_id: int,
    enabled: bool = Query(...),
    db: Session = Depends(get_db),
):
    strategy = db.query(StrategyDefinition).filter(StrategyDefinition.id == strategy_id).one_or_none()
    if strategy is None:
        raise HTTPException(status_code=404, detail="Strategy not found")
    strategy.enabled = enabled
    if enabled:
        strategy.disabled_reason = None
        guidance = "Enabled manually."
    else:
        strategy.disabled_reason = "Disabled manually from the strategy lab."
        guidance = "Disabled manually."
    db.commit()
    return {"id": strategy.id, "enabled": strategy.enabled, "current_guidance": guidance}


@app.get("/learning-monitor", response_model=list[LearningMonitorResponse])
def get_learning_monitor(db: Session = Depends(get_db)):
    # Read-only — the daily learning job populates these stats off-schedule.
    return summarize_strategy_health(db)


@app.post("/scanner/run")
def post_run_scanner(payload: ScanRequest, db: Session = Depends(get_db)):
    _refuse_if_mock_active()
    result = run_scan(db, horizon=payload.horizon, replace_existing=payload.replace_existing, source="manual")
    # Manual scan: do an immediate outcome pass so the user sees fresh outcomes
    # without waiting for the next scheduler tick. Learning continues to run
    # on its daily cron — we don't fold it into a manual scan.
    evaluate_signal_outcomes(db, only_open=True)
    return result


@app.post("/scheduler/run-now")
def post_run_scheduler_jobs(job: str = Query(..., pattern="^(outcomes|learning)$"), db: Session = Depends(get_db)):
    """On-demand trigger for scheduled jobs (outcomes / learning). Useful for tests
    and dev. Mock-safe: respects ALLOW_MOCK_RESULTS like the scheduler does."""
    _refuse_if_mock_active()
    if job == "outcomes":
        outcomes = evaluate_signal_outcomes(db, only_open=True)
        return {"job": "outcomes", "updated": len(outcomes)}
    if job == "learning":
        records = run_daily_learning_job(db)
        return {"job": "learning", "updated": len(records)}


# ─── Universe management ─────────────────────────────────────────────────────

@app.get("/universe")
def get_universe(db: Session = Depends(get_db)):
    """List all symbols in the universe with their active status."""
    from app.models.entities import Symbol as SymModel
    symbols = db.query(SymModel).order_by(SymModel.sector, SymModel.ticker).all()
    sectors = {}
    for s in symbols:
        sector = s.sector or "Unknown"
        if sector not in sectors:
            sectors[sector] = []
        sectors[sector].append({"ticker": s.ticker, "active": s.active, "id": s.id})
    return {
        "total": len(symbols),
        "active": sum(1 for s in symbols if s.active),
        "sectors": sectors,
    }


@app.post("/universe/expand-sp500")
def post_expand_universe(db: Session = Depends(get_db)):
    """Add all S&P 500 components to the universe (idempotent)."""
    from app.services.seed import expand_universe
    result = expand_universe(db)
    return result


@app.post("/universe/toggle")
def post_toggle_symbol(
    ticker: str = Query(...),
    active: bool = Query(...),
    db: Session = Depends(get_db),
):
    """Enable or disable a symbol in the scan universe."""
    from app.models.entities import Symbol as SymModel
    sym = db.query(SymModel).filter(SymModel.ticker == ticker).one_or_none()
    if sym is None:
        raise HTTPException(status_code=404, detail=f"Symbol {ticker} not found")
    sym.active = active
    db.commit()
    return {"ticker": ticker, "active": active}


@app.post("/universe/reset-defaults")
def post_reset_defaults(db: Session = Depends(get_db)):
    """Reset the scan universe to the default ~100 mega-cap names.

    Symbols in DEFAULT_ACTIVE_TICKERS become active; everything else is
    deactivated. This is a quick way to get back to a fast scan set.
    """
    from app.models.entities import Symbol as SymModel
    from app.services.seed import DEFAULT_ACTIVE_TICKERS

    symbols = db.query(SymModel).all()
    activated = 0
    deactivated = 0
    for sym in symbols:
        should_be_active = sym.ticker in DEFAULT_ACTIVE_TICKERS
        if sym.active != should_be_active:
            sym.active = should_be_active
            if should_be_active:
                activated += 1
            else:
                deactivated += 1
    db.commit()
    active_count = sum(1 for s in symbols if s.active)
    return {"activated": activated, "deactivated": deactivated, "total_active": active_count}
