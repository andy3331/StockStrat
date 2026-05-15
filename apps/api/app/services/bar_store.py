from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.entities import PriceBar, Symbol
from app.services.market_data import MarketDataProvider, get_market_data_provider


def _empty_bars_frame() -> pd.DataFrame:
    return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])


def _to_utc_timestamp(value) -> datetime:
    if hasattr(value, "to_pydatetime"):
        value = value.to_pydatetime()
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
    converted = pd.to_datetime(value, utc=True)
    return converted.to_pydatetime()


def persist_price_bars(db: Session, symbol_id: int, timeframe: str, bars: pd.DataFrame) -> int:
    if bars.empty:
        return 0

    records = []
    for _, row in bars.iterrows():
        records.append(
            {
                "symbol_id": symbol_id,
                "timeframe": timeframe,
                "timestamp": _to_utc_timestamp(row["timestamp"]),
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": int(row["volume"]),
            }
        )

    statement = insert(PriceBar).values(records)
    statement = statement.on_conflict_do_update(
        index_elements=["symbol_id", "timeframe", "timestamp"],
        set_={
            "open": statement.excluded.open,
            "high": statement.excluded.high,
            "low": statement.excluded.low,
            "close": statement.excluded.close,
            "volume": statement.excluded.volume,
        },
    )
    db.execute(statement)
    db.flush()
    return len(records)


def load_price_bars(db: Session, symbol_id: int, timeframe: str, start: datetime, end: datetime) -> pd.DataFrame:
    rows = (
        db.query(PriceBar)
        .filter(PriceBar.symbol_id == symbol_id)
        .filter(PriceBar.timeframe == timeframe)
        .filter(PriceBar.timestamp >= start)
        .filter(PriceBar.timestamp <= end)
        .order_by(PriceBar.timestamp.asc())
        .all()
    )
    if not rows:
        return _empty_bars_frame()

    frame = pd.DataFrame(
        [
            {
                "timestamp": row.timestamp,
                "open": row.open,
                "high": row.high,
                "low": row.low,
                "close": row.close,
                "volume": row.volume,
            }
            for row in rows
        ]
    )
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
    return frame


def fetch_and_store_price_bars(
    db: Session,
    symbol: Symbol,
    timeframe: str,
    start: datetime,
    end: datetime,
    provider: MarketDataProvider | None = None,
) -> pd.DataFrame:
    active_provider = provider or get_market_data_provider()
    bars = active_provider.get_bars(symbol.ticker, timeframe, start, end)
    if not bars.empty:
        persist_price_bars(db, symbol.id, timeframe, bars)
        return load_price_bars(db, symbol.id, timeframe, start, end)
    return bars


def get_price_bars(
    db: Session,
    symbol: Symbol,
    timeframe: str,
    start: datetime,
    end: datetime,
    provider: MarketDataProvider | None = None,
    min_rows: int = 0,
    prefer_cache: bool = False,
) -> pd.DataFrame:
    cached = load_price_bars(db, symbol.id, timeframe, start, end)
    if prefer_cache:
        # Never make individual API calls when prefer_cache is set.
        # The batch prefetch already tried to fill the cache; per-symbol
        # fallback requests just burn API quota and trigger 429 rate limits.
        return cached

    try:
        fetched = fetch_and_store_price_bars(db, symbol, timeframe, start, end, provider)
        if not fetched.empty:
            return fetched
    except Exception:
        if not cached.empty:
            return cached
        raise

    return cached
