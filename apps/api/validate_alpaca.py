"""Quick validation script: tests Alpaca connectivity and runs a scan.

Usage:
    cd apps/api
    python validate_alpaca.py
"""
import sys
import os
import logging
from datetime import datetime, timedelta, UTC

# Ensure the app package is importable
sys.path.insert(0, os.path.dirname(__file__))

logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
logger = logging.getLogger("validate")


def main():
    from app.config import settings

    # Step 1: Check credentials
    logger.info("=" * 60)
    logger.info("STEP 1: Credential check")
    logger.info("=" * 60)
    if not settings.alpaca_api_key or not settings.alpaca_api_secret:
        logger.error("ALPACA_API_KEY or ALPACA_API_SECRET not set in .env")
        sys.exit(1)
    logger.info("API key: %s...%s", settings.alpaca_api_key[:4], settings.alpaca_api_key[-4:])
    logger.info("Base URL: %s", settings.alpaca_base_url)
    logger.info("Feed: %s", settings.alpaca_feed)

    # Step 2: Test single-symbol bar fetch
    logger.info("")
    logger.info("=" * 60)
    logger.info("STEP 2: Fetch SPY bars (1d, 7 days)")
    logger.info("=" * 60)
    from app.services.market_data import AlpacaMarketDataProvider, _normalize_base_url

    provider = AlpacaMarketDataProvider(
        api_key=settings.alpaca_api_key,
        api_secret=settings.alpaca_api_secret,
        base_url=_normalize_base_url(settings.alpaca_base_url),
        feed=settings.alpaca_feed,
    )

    end = datetime.now(UTC)
    start = end - timedelta(days=7)
    try:
        bars = provider.get_bars("SPY", "1d", start, end)
        logger.info("Got %d bars for SPY", len(bars))
        if not bars.empty:
            logger.info("Latest bar: %s", bars.iloc[-1].to_dict())
        else:
            logger.warning("No bars returned — market may be closed or data delayed")
    except Exception as e:
        logger.error("Bar fetch FAILED: %s", e)
        sys.exit(1)

    # Step 3: Test multi-symbol bar fetch
    logger.info("")
    logger.info("=" * 60)
    logger.info("STEP 3: Multi-symbol bar fetch (5 tickers)")
    logger.info("=" * 60)
    test_symbols = ["SPY", "AAPL", "MSFT", "NVDA", "AMZN"]
    try:
        bars_map = provider.get_bars_multi(test_symbols, "1d", start, end)
        for sym, df in bars_map.items():
            logger.info("  %s: %d bars, last close: %s", sym, len(df),
                        f"${df.iloc[-1]['close']:.2f}" if not df.empty else "N/A")
    except Exception as e:
        logger.error("Multi-bar fetch FAILED: %s", e)
        sys.exit(1)

    # Step 4: Test snapshot fetch
    logger.info("")
    logger.info("=" * 60)
    logger.info("STEP 4: Snapshot fetch (5 tickers)")
    logger.info("=" * 60)
    try:
        snapshots = provider.get_snapshots_multi(test_symbols)
        for sym, snap in snapshots.items():
            latest_trade = snap.get("latestTrade", {})
            price = latest_trade.get("p", "N/A")
            logger.info("  %s: latest trade price = %s", sym, price)
        if not snapshots:
            logger.warning("No snapshots returned — market may be closed")
    except Exception as e:
        logger.error("Snapshot fetch FAILED: %s", e)
        sys.exit(1)

    # Step 5: Run a scan via the DB + scanner
    logger.info("")
    logger.info("=" * 60)
    logger.info("STEP 5: Run scans for each horizon")
    logger.info("=" * 60)

    from app.db.base import Base
    from app.db.session import engine, SessionLocal
    from app.services.seed import seed_reference_data
    from app.services.scanner import run_scan
    from app.models.enums import Horizon
    from app.models.entities import Symbol

    Base.metadata.create_all(bind=engine)

    # Seed once
    with SessionLocal() as db:
        seed_reference_data(db)

    # For validation speed, deactivate all but 15 liquid symbols so the scan
    # finishes in minutes, not hours.  The full universe is tested separately.
    VALIDATION_TICKERS = {
        "SPY", "QQQ", "AAPL", "MSFT", "NVDA", "AMD", "TSLA", "AMZN", "META",
        "GOOG", "JPM", "UNH", "XOM", "JNJ", "V",
    }
    with SessionLocal() as db:
        db.query(Symbol).filter(~Symbol.ticker.in_(VALIDATION_TICKERS)).update(
            {"active": False}, synchronize_session="fetch"
        )
        db.commit()
        active_count = db.query(Symbol).filter(Symbol.active.is_(True)).count()
        logger.info("Narrowed universe to %d symbols for validation speed", active_count)

    for horizon in [Horizon.SHORT, Horizon.MEDIUM, Horizon.LONG]:
        logger.info("")
        logger.info("--- Scanning %s horizon ---", horizon.value)
        # Fresh session per horizon to avoid transaction poisoning
        db = SessionLocal()
        try:
            result = run_scan(db, horizon=horizon, replace_existing=True)
            # result is {horizon_str: [Signal ORM objects]}
            all_signals = []
            for h_key, sigs in result.items():
                all_signals.extend(sigs)
            logger.info("  Signals created: %d", len(all_signals))
            for sig in all_signals[:5]:  # show first 5
                sym_name = sig.symbol.ticker if sig.symbol else "?"
                strat_name = sig.strategy.name if sig.strategy else "?"
                rr = 0
                if sig.stop_price and sig.entry_price and sig.target_1:
                    risk = abs(sig.entry_price - sig.stop_price)
                    reward = abs(sig.target_1 - sig.entry_price)
                    rr = reward / risk if risk > 0 else 0
                logger.info(
                    "    %s | %s | conf=%.0f | entry=%.2f | stop=%.2f | target=%.2f | R:R=%.1f",
                    sym_name,
                    strat_name,
                    sig.confidence_score or 0,
                    sig.entry_price or 0,
                    sig.stop_price or 0,
                    sig.target_1 or 0,
                    rr,
                )
            if len(all_signals) > 5:
                logger.info("    ... and %d more", len(all_signals) - 5)
        except Exception as e:
            logger.error("  Scan FAILED for %s: %s", horizon.value, e)
            import traceback
            traceback.print_exc()
        finally:
            db.close()

    # Re-activate all symbols after validation
    with SessionLocal() as db:
        db.query(Symbol).update({"active": True}, synchronize_session="fetch")
        db.commit()
        logger.info("Re-activated all %d symbols", db.query(Symbol).count())

    logger.info("")
    logger.info("=" * 60)
    logger.info("VALIDATION COMPLETE")
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
