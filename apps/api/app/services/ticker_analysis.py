from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd
from sqlalchemy.orm import Session, joinedload

from app.models.entities import Signal, Symbol, WatchlistEntry
from app.models.enums import SignalStatus
from app.schemas.ticker import TickerAnalysisTimeframe
from app.services.bar_store import get_price_bars
from app.services.indicators import calculate_indicators
from app.services.market_data import get_market_data_provider
from app.services.serializers import serialize_signal
from app.services.signal_refresh import refresh_signal


LOOKBACK_DAYS_BY_TIMEFRAME: dict[TickerAnalysisTimeframe, int] = {
    "5m": 14,
    "15m": 30,
    "1d": 700,
    "1w": 2600,
}

VISIBLE_BARS_BY_TIMEFRAME: dict[TickerAnalysisTimeframe, int] = {
    "5m": 140,
    "15m": 140,
    "1d": 180,
    "1w": 160,
}

INDICATOR_LIBRARY: dict[str, list[tuple[str, str, str]]] = {
    "playbit_ema": [
        ("playbit_ema_top", "PlayBit EMA Top", "#14B8A6"),
        ("playbit_ema_bot", "PlayBit EMA Bottom", "#F97316"),
    ],
    "ema_20": [("ema_20", "20 EMA", "#A78BFA")],
    "ema_50": [("ema_50", "50 EMA", "#60A5FA")],
    "ema_200": [("ema_200", "200 EMA", "#F59E0B")],
    "sma_50": [("sma_50", "50 SMA", "#22C55E")],
    "sma_200": [("sma_200", "200 SMA", "#FACC15")],
    "vwap": [("vwap", "VWAP", "#F472B6")],
}


def _safe_float(value) -> float | None:
    try:
        if value is None or pd.isna(value):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _series_time(value) -> str:
    if hasattr(value, "to_pydatetime"):
        value = value.to_pydatetime()
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()
    return str(value)


def _load_bars(db: Session, ticker: str, timeframe: TickerAnalysisTimeframe) -> tuple[pd.DataFrame, Symbol | None]:
    provider = get_market_data_provider()
    end = datetime.now(UTC)
    start = end - timedelta(days=LOOKBACK_DAYS_BY_TIMEFRAME[timeframe])
    symbol = db.query(Symbol).filter(Symbol.ticker == ticker).one_or_none()
    if symbol is not None:
        bars = get_price_bars(
            db,
            symbol,
            timeframe,
            start,
            end,
            provider=provider,
            min_rows=30,
            prefer_cache=False,
        )
        return bars, symbol

    bars = provider.get_bars(ticker, timeframe, start, end)
    return bars, None


def _indicator_lines(frame: pd.DataFrame, indicator_keys: list[str]) -> list[dict]:
    lines: list[dict] = []
    for key in indicator_keys:
        configs = INDICATOR_LIBRARY.get(key, [])
        for column, label, color in configs:
            if column not in frame.columns:
                continue

            points = []
            for _, row in frame.iterrows():
                value = _safe_float(row.get(column))
                if value is None:
                    continue
                points.append({"time": _series_time(row["timestamp"]), "value": value})

            if points:
                lines.append(
                    {
                        "key": column,
                        "label": label,
                        "color": color,
                        "points": points,
                    }
                )
    return lines


def _trim_visible_frame(frame: pd.DataFrame, indicator_keys: list[str], timeframe: TickerAnalysisTimeframe) -> pd.DataFrame:
    selected_columns: list[str] = []
    for key in indicator_keys:
        for column, _, _ in INDICATOR_LIBRARY.get(key, []):
            if column in frame.columns:
                selected_columns.append(column)

    trim_index = 0
    for column in selected_columns:
        valid_positions = frame.index[frame[column].notna()]
        if len(valid_positions) == 0:
            continue
        first_index = valid_positions[0]
        try:
            trim_index = max(trim_index, int(frame.index.get_loc(first_index)))
        except KeyError:
            continue

    trimmed = frame.iloc[trim_index:].copy() if trim_index > 0 else frame.copy()
    return trimmed.tail(VISIBLE_BARS_BY_TIMEFRAME[timeframe]).copy()


def _indicator_summary(latest_row: pd.Series) -> list[dict]:
    items: list[dict] = []

    def add(label: str, raw, tone: str = "neutral") -> None:
        value = _safe_float(raw)
        if value is None:
            return
        items.append({"label": label, "value": round(value, 2), "tone": tone})

    add("Close", latest_row.get("close"), "positive")
    add("RSI 14", latest_row.get("rsi_14"))
    add("ATR 14", latest_row.get("atr_14"))
    add("Rel Volume", latest_row.get("relative_volume"))
    add("Avg $ Vol 20", latest_row.get("avg_dollar_volume_20"))
    add("Trend score", latest_row.get("price_trend_score"), "positive")
    add("PlayBit dist > top %", latest_row.get("playbit_distance_above_top_percent"))
    add("PlayBit width %", latest_row.get("playbit_channel_width_percent"))
    return items


def _state_summary(latest_row: pd.Series) -> dict:
    last_state_change = latest_row.get("playbit_last_state_change_time")
    if hasattr(last_state_change, "to_pydatetime"):
        last_state_change = last_state_change.to_pydatetime()

    return {
        "playbit_state": latest_row.get("playbit_state"),
        "prior_playbit_state": latest_row.get("playbit_prior_state"),
        "bars_in_current_state": int(latest_row["playbit_bars_in_state"]) if _safe_float(latest_row.get("playbit_bars_in_state")) is not None else None,
        "last_state_change_time": last_state_change,
        "distance_above_top_percent": _safe_float(latest_row.get("playbit_distance_above_top_percent")),
        "distance_below_bottom_percent": _safe_float(latest_row.get("playbit_distance_below_bottom_percent")),
        "channel_width_percent": _safe_float(latest_row.get("playbit_channel_width_percent")),
    }


def _active_signals_for_symbol(db: Session, symbol: Symbol | None) -> list[Signal]:
    if symbol is None:
        return []

    active_source = get_market_data_provider().source_name
    signals = (
        db.query(Signal)
        .options(joinedload(Signal.symbol), joinedload(Signal.strategy), joinedload(Signal.features), joinedload(Signal.outcome))
        .filter(Signal.symbol_id == symbol.id)
        .filter(Signal.status == SignalStatus.OPEN)
        .filter(Signal.data_source == active_source)
        .order_by(Signal.signal_time.desc())
        .all()
    )

    deduped: list[Signal] = []
    seen_strategy_ids: set[int] = set()
    for signal in signals:
        if signal.strategy_id in seen_strategy_ids:
            continue
        deduped.append(signal)
        seen_strategy_ids.add(signal.strategy_id)
    return deduped


def _live_active_signals_for_symbol(db: Session, symbol: Symbol | None) -> list[Signal]:
    live_signals: list[Signal] = []
    for signal in _active_signals_for_symbol(db, symbol):
        refreshed = refresh_signal(db, signal.id) or signal
        if refreshed.status != SignalStatus.OPEN:
            continue
        live_signals.append(refreshed)
    return live_signals


def analyze_ticker(
    db: Session,
    ticker: str,
    timeframe: TickerAnalysisTimeframe = "1d",
    indicator_keys: list[str] | None = None,
) -> dict:
    cleaned = ticker.strip().upper()
    requested_indicators = [key for key in (indicator_keys or ["playbit_ema"]) if key in INDICATOR_LIBRARY]
    if not requested_indicators:
        requested_indicators = ["playbit_ema"]

    bars, symbol = _load_bars(db, cleaned, timeframe)
    if bars.empty or len(bars) < 30:
        raise ValueError(f"No usable {timeframe} bars were returned for {cleaned}.")

    enriched = calculate_indicators(bars.copy(), timeframe=timeframe)
    frame = _trim_visible_frame(enriched, requested_indicators, timeframe)
    latest_row = frame.iloc[-1]
    provider = get_market_data_provider()
    try:
        snapshot = provider.get_symbol_snapshot(cleaned)
    except Exception:
        snapshot = {}

    latest_price = (
        snapshot.get("latestTrade", {}).get("p")
        or snapshot.get("latest_trade", {}).get("p")
        or _safe_float(latest_row.get("close"))
    )

    chart_series = [
        {
            "time": _series_time(row["timestamp"]),
            "open": float(row["open"]),
            "high": float(row["high"]),
            "low": float(row["low"]),
            "close": float(row["close"]),
            "volume": float(row["volume"]),
        }
        for _, row in frame.iterrows()
    ]

    warnings: list[str] = []
    if timeframe in {"1d", "1w"} and "vwap" in requested_indicators:
        warnings.append("VWAP is only meaningful on intraday charts, so it may be blank on daily or weekly timeframes.")
    if len(bars) < 200:
        warnings.append("There is not enough history to fully stabilize 200-period PlayBit EMA values.")

    active_signals = _live_active_signals_for_symbol(db, symbol)
    watch_lookup = {
        entry.signal_id: entry
        for entry in db.query(WatchlistEntry).all()
    } if symbol is not None else {}

    return {
        "ticker": cleaned,
        "timeframe": timeframe,
        "provider": provider.source_name,
        "latest_price": _safe_float(latest_price),
        "as_of": latest_row["timestamp"].to_pydatetime() if hasattr(latest_row["timestamp"], "to_pydatetime") else latest_row["timestamp"],
        "warnings": warnings,
        "selected_indicators": requested_indicators,
        "available_indicators": [
            {"key": key, "label": label_for_indicator(key), "selected": key in requested_indicators}
            for key in INDICATOR_LIBRARY
        ],
        "chart_series": chart_series,
        "indicator_lines": _indicator_lines(frame, requested_indicators),
        "indicator_summary": _indicator_summary(latest_row),
        "state_summary": _state_summary(latest_row),
        "active_signals": [
            serialize_signal(
                signal,
                db=db,
                watched=signal.id in watch_lookup,
                watched_at=watch_lookup[signal.id].created_at if signal.id in watch_lookup else None,
            )
            for signal in active_signals
        ],
    }


def label_for_indicator(key: str) -> str:
    if key == "playbit_ema":
        return "PlayBit EMA"
    mapping = {
        "ema_20": "20 EMA",
        "ema_50": "50 EMA",
        "ema_200": "200 EMA",
        "sma_50": "50 SMA",
        "sma_200": "200 SMA",
        "vwap": "VWAP",
    }
    return mapping.get(key, key.replace("_", " "))
