Scheduled jobs will run the scanner every 5 to 15 minutes during market hours and the learning calibration job once per day.

Planned workers:

- `scanner_job`: sync market data, recompute indicators, rank top signals
- `learning_job`: evaluate yesterday's signals, write `strategy_performance_daily`, propose guarded weight changes

Recommended runtime:

- Redis-backed RQ or Celery worker
- Cron or cloud scheduler for market-hours cadence
