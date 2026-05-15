import numpy as np
import pandas as pd

from app.services.indicators import calculate_indicators, calculate_playbit_ema_channel


def test_calculate_indicators_generates_expected_columns_for_daily():
    rows = []
    for idx in range(260):
        price = 100 + idx * 0.5
        rows.append(
            {
                "timestamp": pd.Timestamp("2025-01-01", tz="UTC") + pd.Timedelta(days=idx),
                "open": price,
                "high": price + 1,
                "low": price - 1,
                "close": price + 0.5,
                "volume": 1_000_000 + idx * 1_000,
            }
        )
    frame = pd.DataFrame(rows)

    result = calculate_indicators(frame, timeframe="1d")

    expected = {
        "sma_20",
        "sma_50",
        "sma_200",
        "ema_9",
        "ema_20",
        "ema_50",
        "rsi_14",
        "macd",
        "atr_14",
        "adx_14",
        "vwap",
        "relative_volume",
        "rolling_high_20",
        "rolling_low_20",
        "percent_from_52w_high",
        "price_trend_score",
        "volume_score",
        "bb_upper_20",
        "bb_lower_20",
        "bb_width_20",
        "vwap_upper_1sigma",
        "vwap_upper_2sigma",
    }
    assert expected.issubset(result.columns)
    assert result["ema_20"].iloc[-1] > 0
    # Daily VWAP should be NaN (only intraday is meaningful).
    assert pd.isna(result["vwap"].iloc[-1])


def test_intraday_vwap_resets_each_session():
    """Two ET trading sessions of 5-minute bars; VWAP at the start of session 2
    must reset and NOT continue accumulating from session 1."""
    bars: list[dict] = []
    # Session 1: 09:30 - 10:00 ET = 13:30 - 14:00 UTC (during DST: 13:30 UTC).
    # Use winter dates (no DST) for stable arithmetic: ET = UTC-5.
    # Session 1: 09:30-10:00 ET on 2025-01-06 = 14:30-15:00 UTC.
    base_session_1 = pd.Timestamp("2025-01-06 14:30:00", tz="UTC")
    base_session_2 = pd.Timestamp("2025-01-07 14:30:00", tz="UTC")

    # Session 1: price moves around 100, volume 1M each bar.
    for i in range(7):
        bars.append(
            {
                "timestamp": base_session_1 + pd.Timedelta(minutes=5 * i),
                "open": 100.0,
                "high": 101.0,
                "low": 99.0,
                "close": 100.0,
                "volume": 1_000_000,
            }
        )
    # Session 2: price jumps to 200, volume 1M. If VWAP didn't reset, the first session 2
    # bar's VWAP would still be ~100 (dominated by 7 bars × 1M @ 100).
    for i in range(7):
        bars.append(
            {
                "timestamp": base_session_2 + pd.Timedelta(minutes=5 * i),
                "open": 200.0,
                "high": 201.0,
                "low": 199.0,
                "close": 200.0,
                "volume": 1_000_000,
            }
        )

    frame = pd.DataFrame(bars)
    result = calculate_indicators(frame, timeframe="5m")

    session_2_first_vwap = result["vwap"].iloc[7]
    # First session-2 bar VWAP should equal that bar's typical price (~200), not ~100.
    assert 195 < session_2_first_vwap < 205, f"Session 2 VWAP did not reset: {session_2_first_vwap}"

    # Last session-2 bar VWAP should also be in session-2 territory.
    assert 195 < result["vwap"].iloc[-1] < 205


def test_intraday_vwap_bands_widen_with_dispersion():
    """Within a single session, VWAP bands should widen as price disperses."""
    base = pd.Timestamp("2025-01-06 14:30:00", tz="UTC")
    bars = []
    # First 5 bars: tight range
    for i in range(5):
        bars.append(
            {
                "timestamp": base + pd.Timedelta(minutes=5 * i),
                "open": 100.0,
                "high": 100.2,
                "low": 99.8,
                "close": 100.0,
                "volume": 1_000_000,
            }
        )
    # Next 5 bars: large dispersion
    for i in range(5, 10):
        bars.append(
            {
                "timestamp": base + pd.Timedelta(minutes=5 * i),
                "open": 100.0,
                "high": 105.0,
                "low": 95.0,
                "close": 100.0 + (i - 5) * 0.1,
                "volume": 1_000_000,
            }
        )

    frame = pd.DataFrame(bars)
    result = calculate_indicators(frame, timeframe="5m")
    width_after_tight = result["vwap_upper_1sigma"].iloc[4] - result["vwap"].iloc[4]
    width_after_dispersion = result["vwap_upper_1sigma"].iloc[-1] - result["vwap"].iloc[-1]
    assert width_after_dispersion > width_after_tight
    assert np.isfinite(width_after_dispersion)


def test_playbit_channel_uses_high_for_top_and_close_for_bottom():
    rows = []
    for idx in range(205):
        rows.append(
            {
                "timestamp": pd.Timestamp("2025-01-01", tz="UTC") + pd.Timedelta(days=idx),
                "open": 99.0,
                "high": 100.0,
                "low": 98.0,
                "close": 99.0,
                "volume": 1_000_000,
            }
        )
    frame = pd.DataFrame(rows)
    channel = calculate_playbit_ema_channel(frame, length=200)

    assert round(float(channel["playbit_ema_top"].iloc[-1]), 2) == 100.0
    assert round(float(channel["playbit_ema_bot"].iloc[-1]), 2) == 99.0


def test_playbit_channel_classifies_bullish_neutral_and_bearish_states():
    base_rows = []
    for idx in range(205):
        base_rows.append(
            {
                "timestamp": pd.Timestamp("2025-01-01", tz="UTC") + pd.Timedelta(days=idx),
                "open": 99.0,
                "high": 100.0,
                "low": 98.0,
                "close": 99.0,
                "volume": 1_000_000,
            }
        )

    bullish = pd.DataFrame(base_rows)
    bullish.loc[bullish.index[-1], "close"] = 101.5
    bullish_channel = calculate_playbit_ema_channel(bullish, length=200)
    assert bullish_channel["playbit_state"].iloc[-1] == "bullish"

    bearish = pd.DataFrame(base_rows)
    bearish.loc[bearish.index[-1], "close"] = 97.5
    bearish_channel = calculate_playbit_ema_channel(bearish, length=200)
    assert bearish_channel["playbit_state"].iloc[-1] == "bearish"

    neutral = pd.DataFrame(base_rows)
    neutral.loc[neutral.index[-1], "close"] = 99.4
    neutral_channel = calculate_playbit_ema_channel(neutral, length=200)
    assert neutral_channel["playbit_state"].iloc[-1] == "neutral"


def test_playbit_channel_handles_insufficient_history():
    rows = []
    for idx in range(150):
        rows.append(
            {
                "timestamp": pd.Timestamp("2025-01-01", tz="UTC") + pd.Timedelta(days=idx),
                "open": 99.0,
                "high": 100.0,
                "low": 98.0,
                "close": 99.0,
                "volume": 1_000_000,
            }
        )
    frame = pd.DataFrame(rows)
    channel = calculate_playbit_ema_channel(frame, length=200)

    assert pd.isna(channel["playbit_ema_top"].iloc[-1])
    assert pd.isna(channel["playbit_ema_bot"].iloc[-1])
    assert pd.isna(channel["playbit_state"].iloc[-1])
