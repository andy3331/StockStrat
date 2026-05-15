"""Scanner: orchestrates strategy evaluation and persists ranked signals.

Phase 2 contract:
  1. Build ScanContext per (symbol, strategy):
     - Fetch ALL of the strategy's required_timeframes (cached in bar_store).
     - Compute indicators for each timeframe.
     - Inject the precomputed MarketRegime + benchmark frames.
     - Inject per-strategy StrategyHistory.
  2. Call strategy.evaluate(ctx) → StrategyResult.
  3. Skip if not triggered or disqualified.
  4. Run the central feature pipeline → metric_inputs dict.
  5. Score = calculate_weighted_score(metric_inputs, strategy.weights).
  6. Upsert Signal by (symbol_id, strategy_id, scan_batch_id) — never delete.
  7. Persist SignalFeature with full metric inputs + regime + feature snapshot.

Legacy strategies (those with the old `detect_setup` contract) are wrapped by
`LegacyStrategyAdapter` so they look like V2 strategies. Their hardcoded
metric_inputs are ignored; the central pipeline recomputes everything.

Performance at scale (500 symbols):
  - Uses batch bar fetching (multi-symbol Alpaca endpoint) to minimize API calls.
  - Pre-fetches snapshots in batches of 50.
  - Processes symbols in configurable batches (SCAN_BATCH_SIZE) to control memory.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
import logging
from typing import Iterable

from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.models.entities import ScanRun, Signal, SignalFeature, SignalOutcome, StrategyDefinition, Symbol
from app.models.enums import Horizon, SignalStatus
from app.services.bar_store import get_price_bars, persist_price_bars
from app.services.calibration import IsotonicCalibration
from app.services.calibration_job import get_calibration
from app.services.features import compute_all_metrics
from app.services.indicators import calculate_indicators
from app.services.market_data import ALPACA_MULTI_SYMBOL_LIMIT, MarketDataProvider, get_market_data_provider
from app.services.outcomes import MIN_MEANINGFUL_SAMPLES
from app.services.regime import compute_market_regime, fetch_benchmark_frames
from app.services.scoring import apply_calibration, calculate_weighted_score
from app.services.strategies import STRATEGY_REGISTRY
from app.services.strategies.base import StrategyBaseV2
from app.services.strategy_adapter import LegacyStrategyAdapter
from app.services.strategy_types import (
    InvalidationRule,
    Reason,
    ScanContext,
    StrategyHistory,
    StrategyResult,
)

logger = logging.getLogger(__name__)


# How many days of history to fetch per timeframe. More history → better
# indicators (warmups for SMA-200 etc), but more bandwidth.
LOOKBACK_DAYS_BY_TIMEFRAME = {
    "1m": 5,
    "5m": 14,
    "15m": 30,
    "30m": 60,
    "1h": 90,
    "1d": 400,
    "1w": 800,
}


def _to_datetime(value) -> datetime:
    if hasattr(value, "to_pydatetime"):
        return value.to_pydatetime()
    if isinstance(value, datetime):
        return value
    return datetime.now(UTC)


def _make_scan_batch_id(now: datetime, horizon: Horizon | None, source: str) -> str:
    """Stable identifier for a single scan run."""
    horizon_part = horizon.value if horizon else "all"
    return f"{now.replace(microsecond=0).isoformat()}__{source}__{horizon_part}"


def _start_scan_run(db: Session, *, scan_batch_id: str, source: str, horizon: Horizon | None, started_at: datetime) -> ScanRun:
    run = ScanRun(
        scan_batch_id=scan_batch_id,
        source=source,
        horizon=horizon,
        status="running",
        started_at=started_at,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def _finish_scan_run(
    db: Session,
    *,
    run: ScanRun,
    status: str,
    completed_at: datetime,
    signals_created: int,
    symbols_scanned: int,
    strategies_scanned: int,
    error_message: str | None = None,
) -> None:
    run.status = status
    run.completed_at = completed_at
    run.signals_created = signals_created
    run.symbols_scanned = symbols_scanned
    run.strategies_scanned = strategies_scanned
    run.error_message = error_message
    db.add(run)
    db.commit()


def _price_gap_pct(entry_price: float, latest_price: float | None) -> float | None:
    if latest_price is None or latest_price <= 0:
        return None
    return round(((entry_price / latest_price) - 1) * 100, 2)


def _stale_threshold_minutes(timeframe: str) -> int:
    if timeframe in {"1m", "5m"}:
        return 10
    if timeframe in {"15m", "30m"}:
        return 30
    if timeframe == "1h":
        return 90
    return 36 * 60  # 36h covers weekends for daily bars


def _build_strategy_runner(strategy_def: StrategyDefinition):
    """Resolve the strategy_type to a runner with a uniform `evaluate(ctx)` API.

    V2 strategies (subclasses of StrategyBaseV2) are returned directly. Legacy
    strategies are wrapped in `LegacyStrategyAdapter` so the scanner doesn't
    care which contract a particular strategy is on.
    """
    impl = STRATEGY_REGISTRY.get(strategy_def.strategy_type)
    if impl is None:
        return None
    if isinstance(impl, StrategyBaseV2):
        return impl
    primary_tf = (strategy_def.parameters_json or {}).get("timeframe", "1d")
    return LegacyStrategyAdapter(legacy=impl, primary_timeframe=primary_tf)


def _calibration_for(db: Session, strategy_id: int, weights_version: int) -> IsotonicCalibration | None:
    """Fetch the active isotonic calibration for a strategy + version cohort.

    Returns None if the calibration doesn't exist or has too few samples to be
    valid — the scanner will fall back to raw confidence in that case.
    """
    rec = get_calibration(db, strategy_id, weights_version)
    if rec is None or not rec.is_valid:
        return None
    return IsotonicCalibration(
        x_breaks=list(rec.x_breaks_json or []),
        y_values=list(rec.y_values_json or []),
        sample_size=rec.sample_size,
        weights_version=weights_version,
    )


def _strategy_history(db: Session, strategy_id: int) -> StrategyHistory:
    """Pull historical performance for a strategy from completed signals."""
    completed = (
        db.query(Signal)
        .options(joinedload(Signal.outcome))
        .filter(Signal.strategy_id == strategy_id)
        .filter(Signal.status != SignalStatus.OPEN)
        .all()
    )
    completed = [s for s in completed if s.outcome and s.outcome.outcome_score is not None]
    n = len(completed)
    if n == 0:
        return StrategyHistory.empty()

    wins = sum(1 for s in completed if s.outcome and (s.outcome.realized_pnl_pct or 0.0) > 0)
    win_rate = round((wins / n) * 100, 2)

    realized = [s.outcome.realized_pnl_pct or 0.0 for s in completed]
    gains = [r for r in realized if r > 0]
    losses = [r for r in realized if r < 0]
    avg_gain = round(sum(gains) / len(gains), 2) if gains else 0.0
    avg_loss = round(sum(losses) / len(losses), 2) if losses else 0.0
    expectancy = round((win_rate / 100 * avg_gain) + ((1 - win_rate / 100) * avg_loss), 4)

    return StrategyHistory(
        sample_size=n,
        win_rate=win_rate,
        avg_gain=avg_gain,
        avg_loss=avg_loss,
        expectancy=expectancy,
    )


def _fetch_timeframes(
    db: Session,
    symbol: Symbol,
    timeframes: Iterable[str],
    end: datetime,
    provider: MarketDataProvider,
    prefer_cache: bool = False,
) -> tuple[dict[str, "pd.DataFrame"], dict[str, "pd.DataFrame"]]:
    """Fetch + compute indicators for all timeframes a strategy needs.

    When `prefer_cache=True` (set after _prefetch_bars has run), reads from
    the DB cache first and only falls back to the API if cache is insufficient.
    """
    bars_map: dict[str, "pd.DataFrame"] = {}
    indicators_map: dict[str, "pd.DataFrame"] = {}
    for tf in timeframes:
        days = LOOKBACK_DAYS_BY_TIMEFRAME.get(tf, 365)
        start = end - timedelta(days=days)
        try:
            bars = get_price_bars(
                db, symbol, tf, start, end,
                provider=provider, min_rows=30, prefer_cache=prefer_cache,
            )
        except Exception:
            logger.exception("Failed to fetch bars for %s tf=%s", symbol.ticker, tf)
            # Rollback the failed transaction so subsequent queries can proceed.
            # Without this, PostgreSQL keeps the session in "aborted" state and
            # rejects all further commands until ROLLBACK.
            try:
                db.rollback()
            except Exception:
                pass
            continue
        if bars.empty or len(bars) < 30:
            continue
        bars_map[tf] = bars
        indicators_map[tf] = calculate_indicators(bars, timeframe=tf)
    return bars_map, indicators_map


def _build_scan_context(
    *,
    symbol: Symbol,
    horizon: Horizon,
    bars: dict,
    indicators: dict,
    benchmark_bars,
    benchmark_indicators,
    benchmark_frames,
    benchmark_indicator_frames,
    regime,
    history: StrategyHistory,
    snapshot: dict,
    primary_tf: str,
    end: datetime,
) -> ScanContext:
    primary_bars = bars.get(primary_tf)
    if primary_bars is not None and not primary_bars.empty:
        latest_bar_time = _to_datetime(primary_bars.iloc[-1]["timestamp"])
        data_age_minutes = max(round((end - latest_bar_time).total_seconds() / 60), 0)
    else:
        data_age_minutes = 9999

    latest_market_price = (
        snapshot.get("latestTrade", {}).get("p")
        or snapshot.get("latest_trade", {}).get("p")
    )

    return ScanContext(
        symbol=symbol.ticker,
        horizon=horizon,
        now=end,
        bars=bars,
        indicators=indicators,
        benchmark_bars=benchmark_bars,
        benchmark_indicators=benchmark_indicators,
        regime=regime,
        strategy_history=history,
        latest_market_price=latest_market_price,
        data_age_minutes=data_age_minutes,
        data_source=get_market_data_provider().source_name,
        benchmark_frames=benchmark_frames,
        benchmark_indicator_frames=benchmark_indicator_frames,
    )


def _compose_payload(
    *,
    ctx: ScanContext,
    result: StrategyResult,
    score,
    strategy_def: StrategyDefinition,
    primary_tf: str,
    scan_batch_id: str,
    end: datetime,
) -> dict:
    primary_bars = ctx.bars[primary_tf]
    latest_bar_time = _to_datetime(primary_bars.iloc[-1]["timestamp"])
    data_source = ctx.data_source
    is_stale = ctx.data_age_minutes > _stale_threshold_minutes(primary_tf)
    price_gap_pct = _price_gap_pct(result.entry, ctx.latest_market_price)

    source_warnings: list[str] = []
    if data_source == "mock":
        source_warnings.append("Mock market data is active. Set Alpaca API keys to switch to live data.")
    if is_stale:
        source_warnings.append(
            f"Signal data is stale for {primary_tf} (latest source bar is {ctx.data_age_minutes} minutes old)."
        )
    if price_gap_pct is not None and abs(price_gap_pct) >= 10:
        source_warnings.append(
            f"Entry differs from the latest market snapshot by {abs(price_gap_pct):.2f}%. Refresh signals before acting."
        )

    bullets = [r.detail for r in result.reasoning] + score.explanation_bullets

    return {
        "signal_time": end,
        "data_source": data_source,
        "timeframe": primary_tf,
        "entry_price": result.entry,
        "stop_price": result.stop,
        "target_1": result.target1,
        "target_2": result.target2,
        "confidence_score": score.total_score,
        "reasoning_json": {
            "bullets": bullets,
            "meta": {
                "data_source": data_source,
                "scan_batch_id": scan_batch_id,
                "timeframe": primary_tf,
                "source_bar_time": latest_bar_time.isoformat(),
                "latest_market_price": ctx.latest_market_price,
                "price_gap_pct": price_gap_pct,
                "data_age_minutes": ctx.data_age_minutes,
                "is_stale": is_stale,
                "regime": ctx.regime.as_dict(),
                "raw_score": score.raw_score,
                "is_calibrated": score.is_calibrated,
                "max_hold_bars": result.max_hold_bars,
            },
        },
        "score_breakdown_json": score.score_breakdown,
        "warnings_json": score.warnings + source_warnings + [
            "This is not financial advice.",
            "Confidence is model-based and historical, not certainty.",
        ],
        "invalidation_json": [r.rule for r in result.invalidation_rules],
        "status": SignalStatus.OPEN,
    }


def _upsert_signal(
    db: Session,
    *,
    symbol_id: int,
    strategy_def: StrategyDefinition,
    scan_batch_id: str,
    payload: dict,
) -> Signal:
    existing = (
        db.query(Signal)
        .filter(
            Signal.symbol_id == symbol_id,
            Signal.strategy_id == strategy_def.id,
            Signal.scan_batch_id == scan_batch_id,
        )
        .one_or_none()
    )
    if existing is None:
        signal = Signal(
            symbol_id=symbol_id,
            strategy_id=strategy_def.id,
            scan_batch_id=scan_batch_id,
            strategy_version=strategy_def.weights_version,
            horizon=strategy_def.horizon,
            **payload,
        )
        db.add(signal)
        db.flush()
        return signal

    for key, value in payload.items():
        setattr(existing, key, value)
    existing.strategy_version = strategy_def.weights_version
    db.flush()
    return existing


def _persist_features(
    db: Session,
    *,
    signal: Signal,
    metrics: dict,
    feature_snapshot: dict,
    regime,
    primary_indicators,
    suggested_position_size_pct: float | None,
) -> None:
    existing = db.get(SignalFeature, signal.id)
    row = existing or SignalFeature(signal_id=signal.id)

    # Legacy chart-feature columns (kept for back-compat with the existing UI).
    row.rsi = feature_snapshot.get("rsi")
    macd_val = feature_snapshot.get("macd")
    if macd_val is None:
        macd_val = feature_snapshot.get("macd_hist")
    row.macd = macd_val
    row.rel_volume = feature_snapshot.get("rel_volume")
    row.atr = feature_snapshot.get("atr")
    row.distance_from_vwap = feature_snapshot.get("distance_from_vwap")
    if not primary_indicators.empty:
        row.trend_score = primary_indicators.iloc[-1].get("price_trend_score")
    row.market_score = regime.score
    row.risk_reward = round(metrics["risk_reward"], 2)

    # Centralized metric inputs (the columns Phase 5 learns from).
    row.metric_trend_alignment = metrics.get("trend_alignment")
    row.metric_volume_confirmation = metrics.get("volume_confirmation")
    row.metric_setup_quality = metrics.get("setup_quality")
    row.metric_risk_reward = metrics.get("risk_reward")
    row.metric_recent_bias = metrics.get("recent_bias")
    row.metric_market_context = metrics.get("market_context")
    row.metric_historical_strategy_performance = metrics.get("historical_strategy_performance")

    # Regime snapshot.
    row.regime_trend = regime.trend.value
    row.regime_volatility = regime.volatility.value
    row.regime_breadth_pct = regime.breadth_pct_above_50sma
    row.regime_spy_above_200sma = regime.spy_above_200sma
    row.regime_vix_level = regime.vix_level
    row.regime_score = regime.score

    row.suggested_position_size_pct = suggested_position_size_pct
    row.feature_snapshot_json = feature_snapshot

    db.add(row)


def _suggest_position_size_pct(entry: float, stop: float, account_risk_pct: float = 1.0) -> float | None:
    """Translate fixed account-risk into a per-position size as % of account.

    risk_per_share / entry = risk_pct_of_position. To risk `account_risk_pct` of
    the account, position_pct = account_risk_pct / risk_pct_of_position.
    """
    if entry <= 0 or stop >= entry:
        return None
    risk_pct_per_share = (entry - stop) / entry
    if risk_pct_per_share <= 0:
        return None
    suggested = account_risk_pct / risk_pct_per_share
    # Hard cap at 10% of account in any one position.
    return round(min(suggested, 10.0), 2)


def _prefetch_snapshots(provider: MarketDataProvider, symbols: list[Symbol]) -> dict[str, dict]:
    """Batch-fetch snapshots for all symbols to minimize API calls."""
    tickers = [s.ticker for s in symbols]
    try:
        return provider.get_snapshots_multi(tickers)
    except Exception:
        logger.warning("Batch snapshot fetch failed, falling back to per-symbol")
        result = {}
        for ticker in tickers:
            try:
                result[ticker] = provider.get_symbol_snapshot(ticker)
            except Exception:
                pass
        return result


def _estimate_bars_per_symbol(timeframe: str, lookback_days: int) -> int:
    """Rough estimate of how many bars a symbol will have for a given tf + lookback."""
    bars_per_day = {
        "1m": 390,   # 6.5 hours × 60
        "5m": 78,    # 6.5 hours × 12
        "15m": 26,
        "30m": 13,
        "1h": 7,
        "1d": 1,
        "1w": 0.2,
    }
    return max(1, int(bars_per_day.get(timeframe, 1) * lookback_days * 0.7))  # 0.7 for weekends/holidays


def _prefetch_bars(
    db: Session,
    provider: MarketDataProvider,
    symbols: list[Symbol],
    timeframes: set[str],
    end: datetime,
) -> None:
    """Bulk-fetch bars for all symbols × timeframes and persist to the DB cache.

    Uses the multi-symbol endpoint so a 500-symbol universe needs far fewer API
    calls than per-symbol fetching. The batch size adapts to the timeframe —
    shorter timeframes produce more bars per symbol, so we use smaller batches
    to stay within Alpaca's 10,000-bar-per-response limit.

    Skips the API call entirely for a timeframe when the DB cache already has
    fresh bars for most symbols (>80% coverage) — avoids wasting API time on
    warm-cache re-scans.
    """
    from app.models.entities import PriceBar

    ticker_to_id = {s.ticker: s.id for s in symbols}
    tickers = list(ticker_to_id.keys())
    symbol_ids = set(ticker_to_id.values())

    for tf in sorted(timeframes):
        days = LOOKBACK_DAYS_BY_TIMEFRAME.get(tf, 365)
        start = end - timedelta(days=days)

        # Quick cache-coverage check: how many of our symbols already have
        # recent bars in the DB? If >80% are covered, skip the API call.
        freshness_cutoff = end - timedelta(hours=18)  # 18h covers overnight gap
        cached_count = (
            db.query(PriceBar.symbol_id)
            .filter(PriceBar.timeframe == tf)
            .filter(PriceBar.symbol_id.in_(symbol_ids))
            .filter(PriceBar.timestamp >= freshness_cutoff)
            .distinct()
            .count()
        )
        coverage = cached_count / len(symbol_ids) if symbol_ids else 0
        if coverage >= 0.8:
            logger.info("Skipping %s prefetch: cache coverage %.0f%% (%d/%d symbols fresh)",
                        tf, coverage * 100, cached_count, len(symbol_ids))
            continue

        # Alpaca returns max 10,000 bars per request across all symbols.
        # Compute how many symbols we can fit per batch without truncation.
        est_bars = _estimate_bars_per_symbol(tf, days)
        batch_size = max(1, min(ALPACA_MULTI_SYMBOL_LIMIT, 10000 // est_bars))

        logger.info("Pre-fetching %s bars for %d symbols (%d-day lookback, batch=%d, ~%d bars/sym)...",
                     tf, len(tickers), days, batch_size, est_bars)
        try:
            bars_map = provider.get_bars_multi(tickers, tf, start, end, batch_size=batch_size)
        except Exception:
            logger.warning("Batch bar fetch failed for tf=%s, will fall back to per-symbol", tf)
            continue

        persisted = 0
        for ticker, bars_df in bars_map.items():
            if bars_df.empty:
                continue
            sym_id = ticker_to_id.get(ticker)
            if sym_id is None:
                continue
            try:
                persist_price_bars(db, sym_id, tf, bars_df)
                persisted += 1
            except Exception:
                logger.debug("Failed to persist cached bars for %s/%s", ticker, tf)
                try:
                    db.rollback()
                except Exception:
                    pass

        try:
            db.commit()
        except Exception:
            logger.warning("Commit failed after bar prefetch for tf=%s", tf)
            try:
                db.rollback()
            except Exception:
                pass

        logger.info("  Persisted %s bars for %d/%d symbols", tf, persisted, len(tickers))


def run_scan(
    db: Session,
    horizon: Horizon | None = None,
    replace_existing: bool = True,
    *,
    source: str = "manual",
) -> dict:
    """Run all enabled strategies for the requested horizon (or all horizons).

    `replace_existing` is now a no-op kept for API back-compat — we never
    delete prior signals; each scan gets its own scan_batch_id and the API
    filters "Top 5 today" by the latest batch.

    Optimized for large universes (500+ symbols):
      - Pre-fetches snapshots in bulk (one API call per 50 symbols).
      - Uses bar_store caching to avoid redundant API hits across strategies
        that share the same timeframe.
    """
    del replace_existing
    provider = get_market_data_provider()
    started_at = datetime.now(UTC)
    scan_batch_id = _make_scan_batch_id(started_at, horizon, source)
    run = _start_scan_run(
        db,
        scan_batch_id=scan_batch_id,
        source=source,
        horizon=horizon,
        started_at=started_at,
    )
    signals_created = 0
    symbols_scanned = 0
    strategies_scanned = 0

    # Compute the regime once and re-use it across every (strategy, symbol).
    regime, benchmark_bars, benchmark_indicators = compute_market_regime(db, provider)
    benchmark_frames, benchmark_indicator_frames = fetch_benchmark_frames(db, provider)
    logger.info("Scan batch=%s source=%s regime=%s vol=%s breadth=%.1f score=%.1f",
                scan_batch_id, source, regime.trend.value, regime.volatility.value,
                regime.breadth_pct_above_50sma, regime.score)

    # Scan all active symbols — manage the scan universe via the /universe
    # page (toggle symbols active/inactive there).
    symbols = db.query(Symbol).filter(Symbol.active.is_(True)).all()
    logger.info("Scanning %d active symbols", len(symbols))
    strategies_q = db.query(StrategyDefinition).filter(StrategyDefinition.enabled.is_(True))
    if horizon:
        strategies_q = strategies_q.filter(StrategyDefinition.horizon == horizon)
    strategies = strategies_q.all()
    strategies_scanned = len(strategies)

    # Pre-fetch all snapshots in batch (much faster than one-by-one for 500 symbols).
    snapshot_map = _prefetch_snapshots(provider, symbols)
    logger.info("Prefetched %d/%d snapshots", len(snapshot_map), len(symbols))

    # Collect all timeframes needed across every strategy so we can bulk-fetch
    # bars once per timeframe instead of once per (symbol × strategy × tf).
    all_runners: list[tuple[StrategyDefinition, StrategyBaseV2 | LegacyStrategyAdapter]] = []
    all_timeframes: set[str] = set()
    for strategy_def in strategies:
        runner = _build_strategy_runner(strategy_def)
        if runner is None:
            logger.warning("No registry impl for strategy_type=%s", strategy_def.strategy_type)
            continue
        all_runners.append((strategy_def, runner))
        all_timeframes.update(runner.required_timeframes)

    # Bulk-fetch + persist bars for all symbols and all required timeframes.
    # After this, _fetch_timeframes reads from the DB cache (no API calls).
    if symbols and all_timeframes:
        _prefetch_bars(db, provider, symbols, all_timeframes, started_at)

    results: dict[Horizon, list[Signal]] = defaultdict(list)

    # Memoize (bars, indicators) per (symbol_id, timeframe_set) so strategies
    # sharing the same timeframe don't recompute indicators from scratch.
    # Key: (symbol_id, frozenset of timeframes) → (bars_map, indicators_map)
    _tf_cache: dict[tuple[int, frozenset[str]], tuple[dict, dict]] = {}

    for strategy_def, runner in all_runners:
        history = _strategy_history(db, strategy_def.id)
        calibration = _calibration_for(db, strategy_def.id, strategy_def.weights_version)
        primary_tf = runner.primary_timeframe
        tf_key_set = frozenset(runner.required_timeframes)

        for symbol in symbols:
            symbols_scanned += 1
            cache_key = (symbol.id, tf_key_set)
            if cache_key in _tf_cache:
                bars_map, indicators_map = _tf_cache[cache_key]
            else:
                bars_map, indicators_map = _fetch_timeframes(
                    db, symbol, runner.required_timeframes, started_at, provider,
                    prefer_cache=True,
                )
                _tf_cache[cache_key] = (bars_map, indicators_map)
            if primary_tf not in bars_map:
                continue

            snapshot = snapshot_map.get(symbol.ticker, {})

            ctx = _build_scan_context(
                symbol=symbol,
                horizon=strategy_def.horizon,
                bars=bars_map,
                indicators=indicators_map,
                benchmark_bars=benchmark_bars,
                benchmark_indicators=benchmark_indicators,
                benchmark_frames=benchmark_frames,
                benchmark_indicator_frames=benchmark_indicator_frames,
                regime=regime,
                history=history,
                snapshot=snapshot,
                primary_tf=primary_tf,
                end=started_at,
            )

            # Hard-gate stale data before evaluating: stale signals shouldn't be
            # ranked at all, just warned about.
            if ctx.data_age_minutes > _stale_threshold_minutes(primary_tf):
                logger.debug("Skip %s/%s: stale data (age=%dm)",
                             strategy_def.name, symbol.ticker, ctx.data_age_minutes)
                continue

            try:
                result = runner.evaluate(ctx)
            except Exception:
                logger.exception("Strategy evaluate failed: %s/%s", strategy_def.name, symbol.ticker)
                continue

            if not result.triggered or result.disqualified:
                continue

            try:
                metrics = compute_all_metrics(
                    ctx,
                    setup_quality=result.setup_quality,
                    entry=result.entry,
                    stop=result.stop,
                    target1=result.target1,
                    target2=result.target2,
                )
                metrics_with_meta = {
                    **metrics,
                    "data_age_minutes": ctx.data_age_minutes,
                    "sample_size": history.sample_size,
                }
                score = calculate_weighted_score(
                    metrics_with_meta,
                    strategy_def.weights_json,
                    [r.rule for r in result.invalidation_rules],
                )

                # Apply isotonic calibration when available — turns raw 0..95 into the
                # empirical hit-rate corresponding to that score (per strategy + cohort).
                if calibration is not None and calibration.is_valid():
                    calibrated = calibration.apply(score.raw_score)
                    score = apply_calibration(
                        score,
                        calibrated_score=calibrated,
                        calibration_version=strategy_def.weights_version,
                    )

                payload = _compose_payload(
                    ctx=ctx,
                    result=result,
                    score=score,
                    strategy_def=strategy_def,
                    primary_tf=primary_tf,
                    scan_batch_id=scan_batch_id,
                    end=started_at,
                )

                signal = _upsert_signal(
                    db,
                    symbol_id=symbol.id,
                    strategy_def=strategy_def,
                    scan_batch_id=scan_batch_id,
                    payload=payload,
                )

                primary_indicators = ctx.indicators[primary_tf]
                _persist_features(
                    db,
                    signal=signal,
                    metrics=metrics,
                    feature_snapshot=result.features,
                    regime=regime,
                    primary_indicators=primary_indicators,
                    suggested_position_size_pct=_suggest_position_size_pct(result.entry, result.stop),
                )

                results[strategy_def.horizon].append(signal)
                signals_created += 1
            except Exception:
                logger.exception("Failed to score/persist signal: %s/%s", strategy_def.name, symbol.ticker)
                try:
                    db.rollback()
                except Exception:
                    pass

    db.commit()
    completed_at = datetime.now(UTC)
    _finish_scan_run(
        db,
        run=run,
        status="completed",
        completed_at=completed_at,
        signals_created=signals_created,
        symbols_scanned=symbols_scanned,
        strategies_scanned=strategies_scanned,
    )
    logger.info(
        "Scan complete: %d symbols × %d strategies scanned, %d signals created",
        len(symbols), len(strategies), signals_created,
    )
    return {
        "scan_run": {
            "scan_batch_id": scan_batch_id,
            "source": source,
            "horizon": horizon.value if horizon else "all",
            "status": "completed",
            "started_at": started_at.isoformat(),
            "completed_at": completed_at.isoformat(),
            "signals_created": signals_created,
            "symbols_scanned": symbols_scanned,
            "strategies_scanned": strategies_scanned,
        },
        "top": {
            h.value: sorted(items, key=lambda sig: sig.confidence_score, reverse=True)[:5]
            for h, items in results.items()
        },
    }


# Re-export legacy helper so other modules (signal_refresh) keep working
__all__ = ["run_scan"]
