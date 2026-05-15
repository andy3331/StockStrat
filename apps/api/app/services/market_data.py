from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta, UTC
from typing import Protocol
import logging
import random
import time

import httpx
import pandas as pd
from tenacity import retry, stop_after_attempt, wait_exponential

from app.config import settings

logger = logging.getLogger(__name__)

# Alpaca IEX feed rate limits: 200 requests/min for free tier.
# We stay at 150/min to leave headroom.
ALPACA_RATE_LIMIT_PER_MIN = 150
ALPACA_MULTI_SYMBOL_LIMIT = 50  # max symbols per multi-bar request


def _normalize_base_url(url: str) -> str:
    normalized = (url or "https://data.alpaca.markets").rstrip("/")
    normalized = normalized.replace("https://paper-api.alpaca.markets", "https://data.alpaca.markets")
    normalized = normalized.replace("https://api.alpaca.markets", "https://data.alpaca.markets")
    if normalized.endswith("/v2"):
        normalized = normalized[:-3]
    return normalized


def _normalize_timeframe(timeframe: str) -> str:
    mapping = {
        "1m": "1Min",
        "5m": "5Min",
        "15m": "15Min",
        "1h": "1Hour",
        "1d": "1Day",
        "1w": "1Week",
    }
    return mapping.get(timeframe, timeframe)


def _normalize_bars_frame(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return frame

    rename_map = {
        "t": "timestamp",
        "o": "open",
        "h": "high",
        "l": "low",
        "c": "close",
        "v": "volume",
        "vw": "vwap",
        "n": "trade_count",
    }
    normalized = frame.rename(columns=rename_map).copy()

    if "timestamp" in normalized.columns:
        normalized["timestamp"] = pd.to_datetime(normalized["timestamp"], utc=True)

    return normalized


class MarketDataProvider(Protocol):
    source_name: str

    def get_bars(self, symbol: str, timeframe: str, start: datetime, end: datetime) -> pd.DataFrame: ...
    def get_bars_multi(self, symbols: list[str], timeframe: str, start: datetime, end: datetime, batch_size: int | None = None) -> dict[str, pd.DataFrame]: ...
    def get_latest_bar(self, symbol: str, timeframe: str) -> pd.Series: ...
    def get_symbol_snapshot(self, symbol: str) -> dict: ...
    def get_snapshots_multi(self, symbols: list[str]) -> dict[str, dict]: ...
    def sync_bars(self, symbols: list[str], timeframe: str, lookback_days: int) -> dict: ...


@dataclass
class AlpacaMarketDataProvider:
    api_key: str
    api_secret: str
    base_url: str
    feed: str = "iex"
    source_name: str = "alpaca"

    @retry(wait=wait_exponential(min=1, max=15), stop=stop_after_attempt(4))
    def _request(self, path: str, params: dict) -> dict:
        headers = {
            "APCA-API-KEY-ID": self.api_key,
            "APCA-API-SECRET-KEY": self.api_secret,
        }
        with httpx.Client(base_url=self.base_url, timeout=15.0, headers=headers) as client:
            response = client.get(path, params=params)
            if response.status_code == 429:
                # Rate limited — sleep before the retry to let the window reset.
                # Alpaca free tier = 200 req/min, so 3-5s usually clears it.
                wait_secs = 3 + random.random() * 2
                logger.warning("Alpaca rate limited on %s — waiting %.1fs", path, wait_secs)
                time.sleep(wait_secs)
                response.raise_for_status()  # triggers tenacity retry
            if response.is_error:
                logger.error("Alpaca request failed: %s %s", response.status_code, response.text)
            response.raise_for_status()
            return response.json()

    def get_bars(self, symbol: str, timeframe: str, start: datetime, end: datetime) -> pd.DataFrame:
        payload = self._request(
            f"/v2/stocks/{symbol}/bars",
            {
                "timeframe": _normalize_timeframe(timeframe),
                "start": start.isoformat(),
                "end": end.isoformat(),
                "limit": 1000,
                "feed": self.feed,
            },
        )
        bars = payload.get("bars", [])
        return _normalize_bars_frame(pd.DataFrame(bars))

    def get_latest_bar(self, symbol: str, timeframe: str) -> pd.Series:
        end = datetime.now(UTC)
        start = end - timedelta(days=2)
        bars = self.get_bars(symbol, timeframe, start, end)
        return bars.iloc[-1] if not bars.empty else pd.Series(dtype="float64")

    def get_symbol_snapshot(self, symbol: str) -> dict:
        return self._request(f"/v2/stocks/{symbol}/snapshot", {"feed": self.feed})

    def get_bars_multi(
        self, symbols: list[str], timeframe: str, start: datetime, end: datetime,
        batch_size: int | None = None,
    ) -> dict[str, pd.DataFrame]:
        """Fetch bars for multiple symbols using the multi-symbol endpoint.

        Returns a dict of {symbol: DataFrame}. Uses the /v2/stocks/bars endpoint
        with the `symbols` query param (comma-separated).

        `batch_size` controls how many symbols per API call (default: 50).
        For longer timeframes with more bars per symbol, use a smaller batch
        to stay within Alpaca's 10,000-bar response limit.
        """
        chunk = batch_size or ALPACA_MULTI_SYMBOL_LIMIT
        result: dict[str, pd.DataFrame] = {}
        for i in range(0, len(symbols), chunk):
            batch = symbols[i : i + chunk]
            payload = self._request(
                "/v2/stocks/bars",
                {
                    "symbols": ",".join(batch),
                    "timeframe": _normalize_timeframe(timeframe),
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                    "limit": 10000,
                    "feed": self.feed,
                },
            )
            # Response is {"bars": {"AAPL": [...], "MSFT": [...]}, ...}
            bars_dict = payload.get("bars", {})
            for sym in batch:
                sym_bars = bars_dict.get(sym, [])
                result[sym] = _normalize_bars_frame(pd.DataFrame(sym_bars))
        return result

    def get_snapshots_multi(self, symbols: list[str]) -> dict[str, dict]:
        """Fetch snapshots for multiple symbols in one API call.

        Uses /v2/stocks/snapshots endpoint.
        """
        result: dict[str, dict] = {}
        for i in range(0, len(symbols), ALPACA_MULTI_SYMBOL_LIMIT):
            batch = symbols[i : i + ALPACA_MULTI_SYMBOL_LIMIT]
            payload = self._request(
                "/v2/stocks/snapshots",
                {"symbols": ",".join(batch), "feed": self.feed},
            )
            for sym in batch:
                snap = payload.get(sym) or payload.get("snapshots", {}).get(sym)
                if snap:
                    result[sym] = snap
        return result

    def sync_bars(self, symbols: list[str], timeframe: str, lookback_days: int) -> dict:
        end = datetime.now(UTC)
        start = end - timedelta(days=lookback_days)
        synced = {}
        # Use multi-symbol endpoint for efficiency
        bars_map = self.get_bars_multi(symbols, timeframe, start, end)
        for symbol, bars in bars_map.items():
            synced[symbol] = len(bars)
        return synced


class MockMarketDataProvider:
    source_name = "mock"

    def _mock_frame(self, symbol: str, timeframe: str, periods: int = 120) -> pd.DataFrame:
        now = datetime.now(UTC)
        freq = "5min" if timeframe == "5m" else "15min" if timeframe == "15m" else "1D"
        timestamps = pd.date_range(end=now, periods=periods, freq=freq)
        base_price = {
            "SPY": 510,
            "QQQ": 430,
            "AAPL": 195,
            "MSFT": 420,
            "NVDA": 910,
            "AMD": 162,
            "TSLA": 178,
            "META": 490,
            "AMZN": 182,
            "GOOGL": 166,
        }.get(symbol, 100)
        # Deterministic per-symbol seeding so a scan is reproducible across calls
        # and snapshot price matches the latest mock bar within a single run.
        rng = random.Random(hash((symbol, timeframe, now.date())))
        rows = []
        price = base_price
        for ts in timestamps:
            drift = rng.uniform(-0.8, 1.2)
            open_price = price
            close_price = max(1.0, price + drift)
            high = max(open_price, close_price) + rng.uniform(0.1, 1.4)
            low = min(open_price, close_price) - rng.uniform(0.1, 1.2)
            volume = rng.randint(500_000, 5_000_000)
            rows.append(
                {
                    "timestamp": ts,
                    "open": round(open_price, 2),
                    "high": round(high, 2),
                    "low": round(low, 2),
                    "close": round(close_price, 2),
                    "volume": volume,
                }
            )
            price = close_price
        return _normalize_bars_frame(pd.DataFrame(rows))

    def get_bars(self, symbol: str, timeframe: str, start: datetime, end: datetime) -> pd.DataFrame:
        frame = self._mock_frame(symbol, timeframe)
        return frame[(frame["timestamp"] >= start) & (frame["timestamp"] <= end)].reset_index(drop=True)

    def get_bars_multi(self, symbols: list[str], timeframe: str, start: datetime, end: datetime, batch_size: int | None = None) -> dict[str, pd.DataFrame]:
        return {sym: self.get_bars(sym, timeframe, start, end) for sym in symbols}

    def get_latest_bar(self, symbol: str, timeframe: str) -> pd.Series:
        return self._mock_frame(symbol, timeframe).iloc[-1]

    def get_symbol_snapshot(self, symbol: str) -> dict:
        latest = self.get_latest_bar(symbol, "1d")
        return {"symbol": symbol, "latestTrade": {"p": float(latest["close"])}, "mock": True}

    def get_snapshots_multi(self, symbols: list[str]) -> dict[str, dict]:
        return {sym: self.get_symbol_snapshot(sym) for sym in symbols}

    def sync_bars(self, symbols: list[str], timeframe: str, lookback_days: int) -> dict:
        return {symbol: len(self._mock_frame(symbol, timeframe)) for symbol in symbols}


def get_market_data_provider() -> MarketDataProvider:
    if settings.alpaca_api_key and settings.alpaca_api_secret:
        return AlpacaMarketDataProvider(
            api_key=settings.alpaca_api_key,
            api_secret=settings.alpaca_api_secret,
            base_url=_normalize_base_url(settings.alpaca_base_url),
            feed=settings.alpaca_feed,
        )
    return MockMarketDataProvider()


def get_market_data_source_name() -> str:
    return get_market_data_provider().source_name


def get_market_data_status() -> dict:
    has_key = bool(settings.alpaca_api_key)
    has_secret = bool(settings.alpaca_api_secret)
    configured_base_url = settings.alpaca_base_url
    normalized_base_url = _normalize_base_url(configured_base_url)
    using_mock = not (has_key and has_secret)
    warnings: list[str] = []

    if not has_key or not has_secret:
        warnings.append("Alpaca credentials are missing, so the app is using mock data.")
    auto_corrected = configured_base_url != normalized_base_url
    if "paper-api.alpaca.markets" in configured_base_url or "api.alpaca.markets" in configured_base_url:
        warnings.append("ALPACA_BASE_URL pointed at a trading API host. The app auto-corrected it to https://data.alpaca.markets for market data.")

    return {
        "provider": "mock" if using_mock else "alpaca",
        "alpaca_key_present": has_key,
        "alpaca_secret_present": has_secret,
        "configured_base_url": configured_base_url,
        "normalized_base_url": normalized_base_url,
        "feed": settings.alpaca_feed,
        "auto_corrected_base_url": auto_corrected,
        "warnings": warnings,
    }
