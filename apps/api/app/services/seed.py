"""Seed reference data: symbol universe + active strategy definitions.

The strategy list mirrors `services/strategies/` — V2 strategies with full
implementations are seeded here; stubs (M5 PEAD, L5 sector rotation) are NOT
seeded so the UI doesn't show permanently-zero rows.

Universe mode (controlled by UNIVERSE_MODE env var):
  - "mvp"   → 10 mega-cap names (fast iteration, low API usage)
  - "sp500" → Full S&P 500 (~503 names); only ~100 mega-caps are active by
              default to keep scan times fast. Users can activate more via the
              Universe page.
"""
import logging

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings

logger = logging.getLogger(__name__)
from app.models.entities import StrategyDefinition, Symbol
from app.models.enums import Horizon, StrategyType
from app.services.sp500_components import get_sp500_tickers


MVP_SYMBOLS = [
    ("SPY", "Index ETF"),
    ("QQQ", "Index ETF"),
    ("AAPL", "Information Technology"),
    ("MSFT", "Information Technology"),
    ("NVDA", "Information Technology"),
    ("AMD", "Information Technology"),
    ("TSLA", "Consumer Discretionary"),
    ("META", "Communication Services"),
    ("AMZN", "Consumer Discretionary"),
    ("GOOGL", "Communication Services"),
]


# ~100 most-liquid mega-cap names that are active by default in sp500 mode.
# These cover every GICS sector and are the names a fresh install should scan.
# Users can activate additional symbols via the Universe page.
DEFAULT_ACTIVE_TICKERS: set[str] = {
    # Benchmarks / Index ETFs
    "SPY", "QQQ", "IYW", "VTI",
    # Information Technology
    "AAPL", "MSFT", "NVDA", "AVGO", "AMD", "CSCO", "ADBE", "CRM",
    "ORCL", "ACN", "INTC", "TXN", "QCOM", "INTU", "AMAT", "MU",
    "LRCX", "ADI", "KLAC", "SNPS", "CDNS", "NOW", "PANW", "FTNT",
    # Communication Services
    "GOOGL", "META", "DIS", "CMCSA", "NFLX", "T", "VZ", "TMUS",
    # Consumer Discretionary
    "AMZN", "TSLA", "HD", "MCD", "NKE", "LOW", "SBUX", "TJX",
    "BKNG", "ABNB", "CMG", "ORLY",
    # Consumer Staples
    "PG", "KO", "PEP", "COST", "WMT", "PM", "MO", "CL", "MDLZ",
    # Financials
    "BRK.B", "JPM", "V", "MA", "BAC", "WFC", "GS", "MS",
    "AXP", "BLK", "SCHW", "C", "SPGI", "CB",
    # Health Care
    "UNH", "JNJ", "LLY", "PFE", "ABBV", "MRK", "TMO", "ABT",
    "DHR", "BMY", "AMGN", "GILD", "ISRG", "MDT",
    # Industrials
    "CAT", "BA", "HON", "UPS", "RTX", "DE", "GE", "LMT",
    "UNP", "ADP",
    # Energy
    "XOM", "CVX", "COP", "SLB", "EOG", "MPC", "PSX",
    # Materials
    "LIN", "APD", "SHW", "FCX", "NEM",
    # Real Estate
    "PLD", "AMT", "CCI", "EQIX", "SPG",
    # Utilities
    "NEE", "DUK", "SO", "D", "CEG",
}


def _get_universe() -> list[tuple[str, str]]:
    """Return the symbol universe based on the configured mode."""
    if settings.universe_mode == "sp500":
        return get_sp500_tickers()
    return MVP_SYMBOLS


# Default weights — these get individually adjusted by Phase 5 learning over
# time. Sum equals 105 (the sum of component maxes); the scorer caps the final
# total at 95 so the displayed confidence never claims certainty.
DEFAULT_WEIGHTS = {
    "trend_alignment": 25,
    "volume_confirmation": 20,
    "setup_quality": 15,
    "risk_reward": 15,
    "recent_bias": 10,
    "market_context": 10,
    "historical_strategy_performance": 10,
}


# Phase 3 strategy seed. Each entry maps to a registered V2 strategy in
# services/strategies/. M5 (earnings PEAD) and L5 (sector rotation) are
# intentionally absent — they're stubbed pending an extended data provider.
INITIAL_STRATEGIES = [
    # ---- SHORT (intraday) ----
    {
        "name": "VWAP Reclaim",
        "horizon": Horizon.SHORT,
        "strategy_type": StrategyType.VWAP_RECLAIM,
        "description": "Intraday reclaim of session VWAP with band confirmation and rel-vol > 1.5.",
        "parameters_json": {"timeframe": "5m", "max_hold_bars": 24, "min_rel_volume": 1.5},
    },
    {
        "name": "Opening Range Breakout",
        "horizon": Horizon.SHORT,
        "strategy_type": StrategyType.OPENING_RANGE_BREAKOUT,
        "description": "Break above first 30-minute opening range high on volume; OR-mid stop.",
        "parameters_json": {"timeframe": "5m", "max_hold_bars": 18, "or_bars": 6},
    },
    {
        "name": "High Relative Volume Momentum",
        "horizon": Horizon.SHORT,
        "strategy_type": StrategyType.HIGH_RELATIVE_VOLUME_MOMENTUM,
        "description": "Momentum continuation when rel-vol > 2x and price closes near highs with rising MACD.",
        "parameters_json": {"timeframe": "5m", "max_hold_bars": 12, "min_rel_volume": 2.0},
    },
    {
        "name": "Bull Flag Continuation 5m",
        "horizon": Horizon.SHORT,
        "strategy_type": StrategyType.BULL_FLAG_5M,
        "description": "Pole + tight 3-10 bar flag breakout with measured-move targets.",
        "parameters_json": {"timeframe": "5m", "max_hold_bars": 18},
    },
    {
        "name": "Prior-Day-Level Reaction",
        "horizon": Horizon.SHORT,
        "strategy_type": StrategyType.PRIOR_DAY_LEVEL_REACTION,
        "description": "Bounce off prior-day low in an uptrend, with reversal candle and volume confirmation.",
        "parameters_json": {"timeframe": "5m", "max_hold_bars": 30},
    },
    {
        "name": "Demand Zone Reaction 5m",
        "horizon": Horizon.SHORT,
        "strategy_type": StrategyType.DEMAND_ZONE_5M,
        "description": "Sam Seiden DBR/RBR demand zone reclaim with freshness/departure scoring.",
        "parameters_json": {"timeframe": "5m", "max_hold_bars": 24},
    },

    # ---- MEDIUM (swing) ----
    {
        "name": "EMA Trend Continuation",
        "horizon": Horizon.MEDIUM,
        "strategy_type": StrategyType.EMA_TREND_CONTINUATION,
        "description": "Daily pullback to 20 EMA in 20/50/200 alignment with ADX > 20.",
        "parameters_json": {"timeframe": "1d", "max_hold_bars": 5, "min_adx": 20},
    },
    {
        "name": "Volatility Contraction Breakout",
        "horizon": Horizon.MEDIUM,
        "strategy_type": StrategyType.VOLATILITY_CONTRACTION_BREAKOUT,
        "description": "NR7 + Bollinger squeeze breakout on volume from a tight base.",
        "parameters_json": {"timeframe": "1d", "max_hold_bars": 10, "min_rel_volume": 1.5},
    },
    {
        "name": "RSI Reset",
        "horizon": Horizon.MEDIUM,
        "strategy_type": StrategyType.RSI_RESET,
        "description": "Daily uptrend pullback that resets RSI to 38-52 then turns up.",
        "parameters_json": {"timeframe": "1d", "max_hold_bars": 8, "rsi_reset_low": 38, "rsi_reset_high": 52},
    },
    {
        "name": "Daily Bull Flag",
        "horizon": Horizon.MEDIUM,
        "strategy_type": StrategyType.DAILY_BULL_FLAG,
        "description": "Daily flag (≥8% pole, 3-10 day flag) breakout on volume; measured-move targets.",
        "parameters_json": {"timeframe": "1d", "max_hold_bars": 15, "min_rel_volume": 1.3},
    },
    {
        "name": "Daily Demand Zone",
        "horizon": Horizon.MEDIUM,
        "strategy_type": StrategyType.DAILY_DEMAND_ZONE,
        "description": "Daily-timeframe DBR/RBR demand zone bounce with departure ≥ 1.5x ATR.",
        "parameters_json": {"timeframe": "1d", "max_hold_bars": 10},
    },

    {
        "name": "Relative Strength Trend Pullback",
        "horizon": Horizon.MEDIUM,
        "strategy_type": StrategyType.RELATIVE_STRENGTH_TREND_PULLBACK,
        "description": "User-defined daily swing setup for strong RS leaders pulling back into trend support before a next-day stop-entry trigger.",
        "parameters_json": {
            "timeframe": "1d",
            "max_hold_bars": 10,
            "entry_style": "next_day_buy_stop",
            "scan_window": "end_of_day",
            "user_defined": True,
            "strategy_family": "relative_strength_trend_pullback",
        },
    },

    # ---- LONG (positional) ----
    {
        "name": "Long-Term Trend Alignment",
        "horizon": Horizon.LONG,
        "strategy_type": StrategyType.LONG_TERM_TREND_ALIGNMENT,
        "description": "Above 50/200 SMA with rising slopes and positive 6-month RS vs SPY.",
        "parameters_json": {"timeframe": "1d", "max_hold_bars": 60},
    },
    {
        "name": "Relative Strength Pullback",
        "horizon": Horizon.LONG,
        "strategy_type": StrategyType.RELATIVE_STRENGTH_PULLBACK,
        "description": "Top-tier 6-month RS name pulling back to 50 SMA in an uptrending market.",
        "parameters_json": {"timeframe": "1d", "max_hold_bars": 30, "min_rs_excess": 0.05},
    },
    {
        "name": "Major Support Retest",
        "horizon": Horizon.LONG,
        "strategy_type": StrategyType.MAJOR_SUPPORT_RETEST,
        "description": "Test of 200 SMA in stage-2 uptrend with bullish reversal.",
        "parameters_json": {"timeframe": "1d", "max_hold_bars": 45},
    },
    {
        "name": "Stage-2 Breakout",
        "horizon": Horizon.LONG,
        "strategy_type": StrategyType.STAGE_2_BREAKOUT,
        "description": "Multi-month base breakout above the 30-week MA on volume.",
        "parameters_json": {"timeframe": "1d", "max_hold_bars": 90},
    },
    {
        "name": "Weekly Demand Zone",
        "horizon": Horizon.LONG,
        "strategy_type": StrategyType.WEEKLY_DEMAND_ZONE,
        "description": "Weekly-grade demand zone (≥2× ATR departure) bounce in long-term uptrend.",
        "parameters_json": {"timeframe": "1d", "max_hold_bars": 40},
    },
    {
        "name": "PlayBit EMA Long-Term Swing",
        "horizon": Horizon.LONG,
        "strategy_type": StrategyType.PLAYBIT_EMA_LONG_SWING,
        "description": "User-defined long-term swing setup based on the 200-period PlayBit EMA channel reclaim and continuation logic.",
        "parameters_json": {
            "timeframe": "1d",
            "max_hold_bars": 60,
            "playbit_ema_length": 200,
            "entry_mode": "next_bar_break",
            "entry_buffer_percent": 0.10,
            "target1_r": 2.0,
            "target2_r": 3.0,
            "gray_warning_bars": 1,
            "gray_trim_bars": 2,
            "scan_window": "end_of_day",
            "user_defined": True,
            "strategy_family": "playbit_ema_long_swing",
        },
    },
]


def _assert_registry_alignment() -> None:
    """Fail loudly if a seeded strategy has no implementation registered."""
    from app.services.strategies import STRATEGY_REGISTRY

    missing = [s["name"] for s in INITIAL_STRATEGIES if s["strategy_type"] not in STRATEGY_REGISTRY]
    if missing:
        raise RuntimeError(
            "Seeded strategies missing implementations in STRATEGY_REGISTRY: " + ", ".join(missing)
        )


def seed_reference_data(db: Session) -> None:
    _assert_registry_alignment()
    _sync_strategytype_enum(db)
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.commit()

    # Seed or expand symbols based on universe mode.
    _seed_symbols(db)
    _upsert_seeded_strategies(db)

    # Disable legacy strategy rows that have no implementation in the registry.
    # These produce harmless "No registry impl" warnings in the scanner logs
    # and waste DB rows. Don't delete — just disable so they stop appearing.
    _disable_orphan_strategies(db)

    db.commit()


def _upsert_seeded_strategies(db: Session) -> None:
    """Backfill missing seeded strategies into existing databases.

    Earlier versions only inserted strategies when the table was empty, which
    meant upgraded local installs never received newly added strategy rows.
    Keep this additive so we don't overwrite user-tuned weights or enabled
    flags on existing strategies.
    """
    existing_by_type = {
        strategy.strategy_type: strategy
        for strategy in db.query(StrategyDefinition).all()
    }

    for strategy in INITIAL_STRATEGIES:
        if strategy["strategy_type"] in existing_by_type:
            continue
        db.add(
            StrategyDefinition(
                **strategy,
                weights_json=DEFAULT_WEIGHTS.copy(),
                enabled=True,
            )
        )


def _sync_strategytype_enum(db: Session) -> None:
    """Ensure the Postgres enum includes every StrategyType member name.

    Existing local databases may have been created before newer strategies were
    added, which leaves the enum type unable to accept new rows even though the
    Python enum and code now know about them.
    """
    if db.bind is None or db.bind.dialect.name != "postgresql":
        return

    enum_values = [member.name for member in StrategyType]
    for enum_value in enum_values:
        db.execute(text(f"ALTER TYPE strategytype ADD VALUE IF NOT EXISTS '{enum_value}'"))
    db.flush()


def _disable_orphan_strategies(db: Session) -> None:
    """Disable StrategyDefinition rows whose strategy_type has no implementation."""
    from app.services.strategies import STRATEGY_REGISTRY

    all_defs = db.query(StrategyDefinition).filter(StrategyDefinition.enabled.is_(True)).all()
    for sd in all_defs:
        if sd.strategy_type not in STRATEGY_REGISTRY:
            sd.enabled = False
            logger.info("Disabled orphan strategy_type=%s (id=%d, name=%s)", sd.strategy_type, sd.id, sd.name)


def _seed_symbols(db: Session) -> None:
    """Upsert the configured universe into the symbols table.

    In sp500 mode, only ~100 mega-cap names (DEFAULT_ACTIVE_TICKERS) are
    active by default. The rest are seeded as inactive so users can opt-in
    via the Universe page. In mvp mode, all 10 symbols are active.

    Existing tickers keep their current active state (user may have toggled
    them). Only brand-new inserts get the default active/inactive assignment.
    """
    universe = _get_universe()
    is_sp500 = settings.universe_mode == "sp500"
    existing_map = {s.ticker: s for s in db.query(Symbol).all()}
    seen: set[str] = set()

    for ticker, sector in universe:
        if ticker in seen:
            continue  # skip duplicates in source list
        seen.add(ticker)
        if ticker in existing_map:
            sym = existing_map[ticker]
            # Only update sector if changed; never touch active — user controls that.
            if sym.sector != sector:
                sym.sector = sector
        else:
            # New symbol: active by default only if it's a mega-cap (sp500 mode)
            # or if we're in mvp mode (all 10 are active).
            should_be_active = (not is_sp500) or (ticker in DEFAULT_ACTIVE_TICKERS)
            db.add(Symbol(ticker=ticker, sector=sector, active=should_be_active))
            existing_map[ticker] = None  # mark as handled

    db.flush()


def expand_universe(db: Session) -> dict:
    """Explicitly expand the universe to full S&P 500 (callable from API/CLI).

    New symbols are added as inactive by default. Users activate them via the
    Universe page. Returns a summary of what changed.
    """
    universe = get_sp500_tickers()
    existing_tickers = {s.ticker for s in db.query(Symbol).all()}
    added = []
    seen: set[str] = set()
    for ticker, sector in universe:
        if ticker in seen:
            continue  # skip duplicates in source list
        seen.add(ticker)
        if ticker not in existing_tickers:
            db.add(Symbol(ticker=ticker, sector=sector, active=False))
            added.append(ticker)
    db.commit()
    return {"added": len(added), "total": len(seen), "new_tickers": added}
