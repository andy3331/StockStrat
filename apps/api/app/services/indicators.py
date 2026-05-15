from __future__ import annotations

from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

NEW_YORK_TZ = ZoneInfo("America/New_York")
INTRADAY_TIMEFRAMES = {"1m", "5m", "15m", "30m", "1h"}


def _ema(series: pd.Series, span: int) -> pd.Series:
    return series.ewm(span=span, adjust=False).mean()


def _rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0).rolling(period).mean()
    loss = (-delta.clip(upper=0)).rolling(period).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def _atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    high_low = df["high"] - df["low"]
    high_close = (df["high"] - df["close"].shift()).abs()
    low_close = (df["low"] - df["close"].shift()).abs()
    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    return tr.rolling(period).mean()


def _macd(series: pd.Series) -> tuple[pd.Series, pd.Series, pd.Series]:
    ema12 = _ema(series, 12)
    ema26 = _ema(series, 26)
    macd = ema12 - ema26
    signal = _ema(macd, 9)
    hist = macd - signal
    return macd, signal, hist


def calculate_playbit_ema_channel(
    df: pd.DataFrame,
    *,
    length: int = 200,
    atr_series: pd.Series | None = None,
) -> pd.DataFrame:
    """Compute the PlayBit EMA channel and state transitions.

    Source of truth:
    - emaTop = EMA(high, length)
    - emaBot = EMA(close, length)
    - bullish when close > emaTop
    - bearish when close < emaBot
    - neutral otherwise

    Values are only considered valid once `length` bars exist.
    """
    frame = pd.DataFrame(index=df.index)
    enough_history = pd.Series(np.arange(len(df)) >= (length - 1), index=df.index)

    ema_top = _ema(df["high"], length)
    ema_bot = _ema(df["close"], length)
    frame["playbit_ema_top"] = ema_top.where(enough_history)
    frame["playbit_ema_bot"] = ema_bot.where(enough_history)

    close = df["close"].astype(float)
    state = pd.Series(index=df.index, dtype="object")
    valid = enough_history & frame["playbit_ema_top"].notna() & frame["playbit_ema_bot"].notna()
    state.loc[valid & (close > frame["playbit_ema_top"])] = "bullish"
    state.loc[valid & (close < frame["playbit_ema_bot"])] = "bearish"
    state.loc[valid & ~(close > frame["playbit_ema_top"]) & ~(close < frame["playbit_ema_bot"])] = "neutral"
    frame["playbit_state"] = state
    frame["playbit_prior_state"] = state.shift(1)
    frame["playbit_state_changed"] = valid & (state != state.shift(1))

    state_groups = frame["playbit_state_changed"].fillna(False).cumsum()
    bars_in_state = state.groupby(state_groups).cumcount() + 1
    frame["playbit_bars_in_state"] = bars_in_state.where(valid)

    top_distance = ((close - frame["playbit_ema_top"]) / frame["playbit_ema_top"].replace(0, np.nan)) * 100
    bottom_distance = ((frame["playbit_ema_bot"] - close) / frame["playbit_ema_bot"].replace(0, np.nan)) * 100
    channel_width = (
        (frame["playbit_ema_top"] - frame["playbit_ema_bot"])
        / frame["playbit_ema_bot"].replace(0, np.nan)
    ) * 100
    frame["playbit_distance_above_top_percent"] = top_distance.where(valid)
    frame["playbit_distance_below_bottom_percent"] = bottom_distance.where(valid)
    frame["playbit_channel_width_percent"] = channel_width.where(valid)

    if atr_series is not None:
        atr = atr_series.replace(0, np.nan)
        frame["playbit_distance_from_top_atr"] = ((close - frame["playbit_ema_top"]) / atr).where(valid)
        frame["playbit_distance_from_bot_atr"] = ((close - frame["playbit_ema_bot"]) / atr).where(valid)
    else:
        frame["playbit_distance_from_top_atr"] = np.nan
        frame["playbit_distance_from_bot_atr"] = np.nan

    state_change_time = pd.to_datetime(df["timestamp"], utc=True, errors="coerce") if "timestamp" in df.columns else pd.Series(pd.NaT, index=df.index)
    frame["playbit_last_state_change_time"] = state_change_time.where(frame["playbit_state_changed"]).ffill().where(valid)
    return frame


def _adx(df: pd.DataFrame, period: int = 14) -> pd.Series:
    high = df["high"]
    low = df["low"]
    close = df["close"]
    plus_dm = (high.diff()).where((high.diff() > low.diff().abs()) & (high.diff() > 0), 0.0)
    minus_dm = (-low.diff()).where((low.diff().abs() > high.diff()) & (low.diff() < 0), 0.0)
    tr = pd.concat(
        [(high - low), (high - close.shift()).abs(), (low - close.shift()).abs()],
        axis=1,
    ).max(axis=1)
    atr = tr.rolling(period).mean()
    plus_di = 100 * (plus_dm.rolling(period).mean() / atr.replace(0, np.nan))
    minus_di = 100 * (minus_dm.rolling(period).mean() / atr.replace(0, np.nan))
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return dx.rolling(period).mean()


def _intraday_session_id(timestamps: pd.Series) -> pd.Series:
    """Group intraday bars by ET regular-session date so VWAP can reset at 09:30 ET."""
    ts = pd.to_datetime(timestamps, utc=True)
    et = ts.dt.tz_convert(NEW_YORK_TZ)
    return et.dt.date


def _session_vwap_with_bands(frame: pd.DataFrame, session_ids: pd.Series) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Anchored session VWAP and ±1σ / ±2σ bands.

    Bands use the volume-weighted standard deviation of typical price about VWAP within
    the session — the formulation Bloomberg/TradingView call "VWAP standard deviation
    bands" and the one institutional desks reference around the cumulative average price.
    """
    typical = (frame["high"] + frame["low"] + frame["close"]) / 3
    vol = frame["volume"].astype(float)
    pv = typical * vol

    grouped_pv = pv.groupby(session_ids).cumsum()
    grouped_v = vol.groupby(session_ids).cumsum().replace(0, np.nan)
    vwap = grouped_pv / grouped_v

    sq_dev = (typical - vwap) ** 2 * vol
    grouped_sq = sq_dev.groupby(session_ids).cumsum()
    var = grouped_sq / grouped_v
    std = var.clip(lower=0).pow(0.5)

    upper_1 = vwap + std
    upper_2 = vwap + 2 * std
    return vwap, upper_1, upper_2


def calculate_indicators(df: pd.DataFrame, timeframe: str | None = None) -> pd.DataFrame:
    """Compute all indicators on an OHLCV frame.

    `timeframe` should be one of {"5m","15m","1h","1d",...}. When intraday, VWAP is
    anchored per ET regular-session date instead of accumulating across days.
    """
    frame = df.copy()
    typical_price = (frame["high"] + frame["low"] + frame["close"]) / 3

    is_intraday = timeframe in INTRADAY_TIMEFRAMES
    if "timestamp" in frame.columns and is_intraday:
        session_ids = _intraday_session_id(frame["timestamp"])
        vwap, vwap_up1, vwap_up2 = _session_vwap_with_bands(frame, session_ids)
        frame["session_id"] = session_ids
        frame["vwap"] = vwap
        frame["vwap_upper_1sigma"] = vwap_up1
        frame["vwap_upper_2sigma"] = vwap_up2
        frame["vwap_lower_1sigma"] = 2 * vwap - vwap_up1
        frame["vwap_lower_2sigma"] = 2 * vwap - vwap_up2
    else:
        # Daily / weekly: classic cumulative VWAP is meaningless; mark NaN so strategies
        # don't accidentally use it.
        frame["vwap"] = np.nan
        frame["vwap_upper_1sigma"] = np.nan
        frame["vwap_upper_2sigma"] = np.nan
        frame["vwap_lower_1sigma"] = np.nan
        frame["vwap_lower_2sigma"] = np.nan

    frame["sma_20"] = frame["close"].rolling(20).mean()
    frame["sma_50"] = frame["close"].rolling(50).mean()
    frame["sma_200"] = frame["close"].rolling(200).mean()
    frame["ema_9"] = _ema(frame["close"], 9)
    frame["ema_20"] = _ema(frame["close"], 20)
    frame["ema_50"] = _ema(frame["close"], 50)
    frame["ema_200"] = _ema(frame["close"], 200)
    frame["rsi_14"] = _rsi(frame["close"], 14)
    macd, macd_signal, macd_hist = _macd(frame["close"])
    frame["macd"] = macd
    frame["macd_signal"] = macd_signal
    frame["macd_hist"] = macd_hist
    frame["atr_14"] = _atr(frame, 14)
    frame["adx_14"] = _adx(frame, 14)
    frame["avg_volume_20"] = frame["volume"].rolling(20).mean()
    frame["relative_volume"] = frame["volume"] / frame["avg_volume_20"]
    frame["rolling_high_20"] = frame["high"].rolling(20).max()
    frame["rolling_low_20"] = frame["low"].rolling(20).min()
    frame["high_52w"] = frame["high"].rolling(252, min_periods=20).max()
    frame["percent_from_52w_high"] = ((frame["close"] / frame["high_52w"]) - 1) * 100
    bb_mid = frame["close"].rolling(20).mean()
    bb_std = frame["close"].rolling(20).std()
    frame["bb_mid_20"] = bb_mid
    frame["bb_upper_20"] = bb_mid + 2 * bb_std
    frame["bb_lower_20"] = bb_mid - 2 * bb_std
    frame["bb_width_20"] = (frame["bb_upper_20"] - frame["bb_lower_20"]) / bb_mid.replace(0, np.nan)
    frame["price_trend_score"] = (
        (frame["close"] > frame["ema_20"]).astype(int) * 30
        + (frame["close"] > frame["ema_50"]).astype(int) * 30
        + (frame["ema_20"] > frame["ema_50"]).astype(int) * 20
        + (frame["close"] > frame["sma_200"]).astype(int) * 20
    )
    frame["volume_score"] = np.clip(frame["relative_volume"].fillna(0) * 25, 0, 100)
    frame["avg_dollar_volume_20"] = (frame["close"] * frame["volume"]).rolling(20).mean()

    playbit = calculate_playbit_ema_channel(frame, length=200, atr_series=frame["atr_14"])
    for column in playbit.columns:
        frame[column] = playbit[column]
    return frame
