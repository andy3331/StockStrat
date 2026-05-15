"""In-process job scheduler for outcome evaluation, learning, and scans.

Why in-process: keeps deployment simple (one process), avoids needing a worker
broker for the MVP, and APScheduler runs jobs in a background thread so they do
not block FastAPI request handlers.

Migration to Celery/RQ later is a single-day change once we want multiple
workers or persisted job queues.

Schedule (all times America/New_York):
- evaluate_open_signals: every 5 minutes
- daily_learning: 18:00 ET, weekdays
- daily_scan_short: every 5 minutes, 10:05-15:55 ET, weekdays
- daily_scan_medium: 16:05 ET, weekdays (after the close)
- daily_scan_long: 16:30 ET, weekdays
"""
from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from typing import Iterator
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy.orm import Session

from app.db.session import engine
from app.models.enums import Horizon
from app.services.calibration_job import run_calibration_job
from app.services.learning import run_daily_learning_job
from app.services.market_data import get_market_data_source_name
from app.services.outcomes import evaluate_signal_outcomes
from app.services.scanner import run_scan
from app.services.weight_learner import run_weight_learning_job

logger = logging.getLogger(__name__)
NEW_YORK_TZ = ZoneInfo("America/New_York")


SCHEDULE_SUMMARY = [
    {
        "job_id": "evaluate_open_signals",
        "label": "Outcome evaluation",
        "cadence": "Every 5 minutes",
        "next_run_hint": "Keeps open signals and watchlist outcomes updated.",
    },
    {
        "job_id": "daily_scan_short",
        "label": "Short-horizon scan",
        "cadence": "Weekdays every 5 minutes from 10:05 AM to 3:55 PM ET",
        "next_run_hint": "Catches intraday breakouts after the opening range is fully formed.",
    },
    {
        "job_id": "daily_scan_medium",
        "label": "Medium-horizon scan",
        "cadence": "Weekdays at 4:05 PM ET",
        "next_run_hint": "Runs just after the market close.",
    },
    {
        "job_id": "daily_scan_long",
        "label": "Long-horizon scan",
        "cadence": "Weekdays at 4:30 PM ET",
        "next_run_hint": "Runs after the close for positional setups.",
    },
    {
        "job_id": "daily_learning",
        "label": "Learning and calibration",
        "cadence": "Weekdays at 6:00 PM ET",
        "next_run_hint": "Refreshes calibration, weights, and performance summaries.",
    },
]


@contextmanager
def _session() -> Iterator[Session]:
    db = Session(bind=engine)
    try:
        yield db
    finally:
        db.close()


def _mock_results_allowed() -> bool:
    return os.environ.get("ALLOW_MOCK_RESULTS", "").lower() in {"1", "true", "yes"}


def _on_mock_data() -> bool:
    return get_market_data_source_name() == "mock"


def evaluate_open_signals_job() -> None:
    """Walk newly-arrived bars for every still-open signal and update outcomes."""
    if _on_mock_data() and not _mock_results_allowed():
        # Mock data is random; don't pollute the outcomes table with noise.
        return
    try:
        with _session() as db:
            outcomes = evaluate_signal_outcomes(db, only_open=True)
            logger.info("Outcome eval pass: %d signals updated", len(outcomes))
    except Exception:
        logger.exception("evaluate_open_signals_job failed")


def daily_learning_job() -> None:
    """Nightly self-improvement pass:
      1. Refit calibration (raw → empirical hit-rate per strategy cohort).
      2. Run weight learner: logistic regression of features → outcomes,
         EWMA-blend new weights, auto-disable underperformers.
      3. Roll up the strategy performance summary for the dashboard.
    """
    if _on_mock_data() and not _mock_results_allowed():
        return
    try:
        with _session() as db:
            cals = run_calibration_job(db)
            logger.info("Calibration job: %d strategy/version cohorts refit", len(cals))

            weight_results = run_weight_learning_job(db)
            refit_count = sum(1 for r in weight_results if r.refit)
            logger.info("Weight learning: %d strategies refit", refit_count)

            records = run_daily_learning_job(db)
            logger.info("Daily learning summary: %d strategy_performance rows updated", len(records))
    except Exception:
        logger.exception("daily_learning_job failed")


def scan_horizon_job(horizon: Horizon) -> None:
    """Run all enabled strategies for the given horizon."""
    if _on_mock_data() and not _mock_results_allowed():
        return
    try:
        with _session() as db:
            result = run_scan(db, horizon=horizon, source="scheduled")
            counts = {h: len(items) for h, items in result.items()}
            logger.info("Scan complete (horizon=%s): %s", horizon.value, counts)
    except Exception:
        logger.exception("scan_horizon_job(%s) failed", horizon.value)


def build_scheduler() -> BackgroundScheduler:
    """Create and configure (but do not start) the background scheduler."""
    scheduler = BackgroundScheduler(timezone=NEW_YORK_TZ, daemon=True)

    scheduler.add_job(
        evaluate_open_signals_job,
        IntervalTrigger(minutes=5),
        id="evaluate_open_signals",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )
    scheduler.add_job(
        daily_learning_job,
        CronTrigger(day_of_week="mon-fri", hour=18, minute=0, timezone=NEW_YORK_TZ),
        id="daily_learning",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
    )
    scheduler.add_job(
        lambda: scan_horizon_job(Horizon.SHORT),
        CronTrigger(day_of_week="mon-fri", hour="10-15", minute="5-55/5", timezone=NEW_YORK_TZ),
        id="daily_scan_short",
        replace_existing=True,
    )
    scheduler.add_job(
        lambda: scan_horizon_job(Horizon.MEDIUM),
        CronTrigger(day_of_week="mon-fri", hour=16, minute=5, timezone=NEW_YORK_TZ),
        id="daily_scan_medium",
        replace_existing=True,
    )
    scheduler.add_job(
        lambda: scan_horizon_job(Horizon.LONG),
        CronTrigger(day_of_week="mon-fri", hour=16, minute=30, timezone=NEW_YORK_TZ),
        id="daily_scan_long",
        replace_existing=True,
    )

    return scheduler
