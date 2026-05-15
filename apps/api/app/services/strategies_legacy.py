from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from zoneinfo import ZoneInfo

import pandas as pd

from app.models.enums import Horizon, StrategyType

NEW_YORK_TZ = ZoneInfo("America/New_York")


@dataclass
class StrategySignalCandidate:
    strategy_type: StrategyType
    symbol: str
    horizon: Horizon
    triggered: bool
    entry: float
    stop: float
    target1: float
    target2: float | None
    reasoning: list[str]
    invalidation_conditions: list[str]
    metric_inputs: dict
    feature_snapshot: dict


class Strategy(Protocol):
    name: str
    horizon: Horizon
    required_timeframes: list[str]

    def detect_setup(self, symbol: str, bars: pd.DataFrame, indicators: pd.DataFrame, market_context: dict) -> StrategySignalCandidate: ...


class BaseStrategy:
    name = ""
    horizon = Horizon.SHORT
    required_timeframes = ["1d"]

    def _risk_targets(self, entry: float, stop: float, rr1: float = 2.0, rr2: float = 3.0) -> tuple[float, float]:
        risk = max(entry - stop, 0.01)
        return round(entry + risk * rr1, 2), round(entry + risk * rr2, 2)


def _session_frame(bars: pd.DataFrame, indicators: pd.DataFrame) -> pd.DataFrame:
    frame = indicators.copy()
    if "timestamp" not in bars.columns:
        return frame.iloc[0:0]

    frame["timestamp"] = pd.to_datetime(bars["timestamp"], utc=True)
    frame["timestamp_et"] = frame["timestamp"].dt.tz_convert(NEW_YORK_TZ)
    regular_hours = frame[
        (frame["timestamp_et"].dt.hour > 9)
        | ((frame["timestamp_et"].dt.hour == 9) & (frame["timestamp_et"].dt.minute >= 30))
    ]
    regular_hours = regular_hours[
        (regular_hours["timestamp_et"].dt.hour < 16)
        | ((regular_hours["timestamp_et"].dt.hour == 16) & (regular_hours["timestamp_et"].dt.minute == 0))
    ]
    if regular_hours.empty:
        return regular_hours

    latest_session_date = regular_hours["timestamp_et"].dt.date.iloc[-1]
    return regular_hours[regular_hours["timestamp_et"].dt.date == latest_session_date].reset_index(drop=True)


class VWAPReclaimStrategy(BaseStrategy):
    name = "VWAP Reclaim"
    horizon = Horizon.SHORT
    required_timeframes = ["5m"]

    def detect_setup(self, symbol: str, bars: pd.DataFrame, indicators: pd.DataFrame, market_context: dict) -> StrategySignalCandidate:
        row = indicators.iloc[-1]
        prev = indicators.iloc[-2]
        triggered = bool(prev["close"] < prev["vwap"] and row["close"] > row["vwap"] and row["relative_volume"] > 1.5)
        entry = float(row["close"])
        stop = round(min(row["low"], row["vwap"]) - max(row["atr_14"] * 0.25, 0.1), 2)
        target1, target2 = self._risk_targets(entry, stop)
        return StrategySignalCandidate(
            strategy_type=StrategyType.VWAP_RECLAIM,
            symbol=symbol,
            horizon=self.horizon,
            triggered=triggered,
            entry=entry,
            stop=stop,
            target1=target1,
            target2=target2,
            reasoning=[
                "Price moved from below VWAP to a close back above VWAP.",
                "Relative volume is above 1.5x average.",
            ],
            invalidation_conditions=["Lose VWAP on closing basis", "Break below reclaim candle low"],
            metric_inputs={
                "trend_alignment": 18 if row["close"] > row["ema_20"] else 8,
                "volume_confirmation": min(float(row["relative_volume"]) * 10, 20),
                "setup_quality": 12,
                "risk_reward": 12,
                "recent_bias": 7,
                "market_context": market_context.get("market_score", 5),
                "historical_strategy_performance": market_context.get("strategy_hit_rate_score", 5),
                "sample_size": market_context.get("sample_size", 18),
                "data_age_minutes": market_context.get("data_age_minutes", 5),
            },
            feature_snapshot={
                "rsi": float(row["rsi_14"]),
                "macd": float(row["macd"]),
                "rel_volume": float(row["relative_volume"]),
                "atr": float(row["atr_14"]),
                "distance_from_vwap": float((row["close"] - row["vwap"]) / row["vwap"] * 100),
            },
        )


class OpeningRangeBreakoutStrategy(BaseStrategy):
    name = "Opening Range Breakout"
    horizon = Horizon.SHORT
    required_timeframes = ["5m"]

    def detect_setup(self, symbol: str, bars: pd.DataFrame, indicators: pd.DataFrame, market_context: dict) -> StrategySignalCandidate:
        session = _session_frame(bars, indicators)
        if len(session) < 7:
            row = indicators.iloc[-1]
            return StrategySignalCandidate(
                strategy_type=StrategyType.OPENING_RANGE_BREAKOUT,
                symbol=symbol,
                horizon=self.horizon,
                triggered=False,
                entry=float(row["close"]),
                stop=round(float(row["low"]), 2),
                target1=float(row["close"]),
                target2=float(row["close"]),
                reasoning=["Not enough regular-hours bars in the current session to define a 30-minute opening range."],
                invalidation_conditions=["Opening range unavailable for the current session"],
                metric_inputs={"data_age_minutes": market_context.get("data_age_minutes", 5), "sample_size": market_context.get("sample_size", 25)},
                feature_snapshot={},
            )

        first_six = session.head(6)
        row = session.iloc[-1]
        prior_row = session.iloc[-2]
        opening_high = float(first_six["high"].max())
        opening_low = float(first_six["low"].min())
        breakout_time = row["timestamp_et"]
        broke_this_bar = prior_row["close"] <= opening_high and row["close"] > opening_high
        held_above_range = row["low"] >= opening_high * 0.997
        triggered = bool(
            len(session) > 6
            and broke_this_bar
            and row["close"] > opening_high
            and row["relative_volume"] > 1.5
            and held_above_range
        )
        entry = float(row["close"])
        stop = round(opening_low, 2)
        target1, target2 = self._risk_targets(entry, stop)
        return StrategySignalCandidate(
            strategy_type=StrategyType.OPENING_RANGE_BREAKOUT,
            symbol=symbol,
            horizon=self.horizon,
            triggered=triggered,
            entry=entry,
            stop=stop,
            target1=target1,
            target2=target2,
            reasoning=[
                f"Opening range high/low was {opening_high:.2f} / {opening_low:.2f} during the first 30 minutes of the current session.",
                f"Breakout bar closed at {row['close']:.2f} on {breakout_time.strftime('%m/%d %I:%M %p ET')}.",
                f"Relative volume is {float(row['relative_volume']):.2f}x average and price is still holding above the opening-range high."
                if triggered
                else f"Latest price is not cleanly holding above the opening-range high of {opening_high:.2f}.",
            ],
            invalidation_conditions=[
                f"Close back below the opening-range high of {opening_high:.2f}",
                f"Break below the opening-range low of {opening_low:.2f}",
            ],
            metric_inputs={
                "trend_alignment": 15,
                "volume_confirmation": min(float(row["relative_volume"]) * 10, 20),
                "setup_quality": 13,
                "risk_reward": 11,
                "recent_bias": 8,
                "market_context": market_context.get("market_score", 5),
                "historical_strategy_performance": market_context.get("strategy_hit_rate_score", 4),
                "sample_size": market_context.get("sample_size", 25),
                "data_age_minutes": market_context.get("data_age_minutes", 5),
            },
            feature_snapshot={
                "range_high": opening_high,
                "range_low": opening_low,
                "rel_volume": float(row["relative_volume"]),
                "breakout_close": float(row["close"]),
            },
        )


class HighRelativeVolumeMomentumStrategy(BaseStrategy):
    name = "High Relative Volume Momentum"
    horizon = Horizon.SHORT
    required_timeframes = ["5m"]

    def detect_setup(self, symbol: str, bars: pd.DataFrame, indicators: pd.DataFrame, market_context: dict) -> StrategySignalCandidate:
        row = indicators.iloc[-1]
        close_location = (row["close"] - row["low"]) / max(row["high"] - row["low"], 0.01)
        triggered = bool(row["relative_volume"] > 2 and close_location > 0.75 and row["macd_hist"] > 0)
        entry = float(row["close"])
        stop = round(row["low"] - max(row["atr_14"] * 0.2, 0.1), 2)
        target1, target2 = self._risk_targets(entry, stop, 1.8, 2.8)
        return StrategySignalCandidate(
            strategy_type=StrategyType.HIGH_RELATIVE_VOLUME_MOMENTUM,
            symbol=symbol,
            horizon=self.horizon,
            triggered=triggered,
            entry=entry,
            stop=stop,
            target1=target1,
            target2=target2,
            reasoning=["Relative volume exceeds 2x average.", "Candle closed in the upper portion of its range with positive momentum."],
            invalidation_conditions=["Momentum candle low fails", "MACD histogram reverses negative quickly"],
            metric_inputs={
                "trend_alignment": 16,
                "volume_confirmation": min(float(row["relative_volume"]) * 10, 20),
                "setup_quality": 12,
                "risk_reward": 10,
                "recent_bias": 9,
                "market_context": market_context.get("market_score", 5),
                "historical_strategy_performance": market_context.get("strategy_hit_rate_score", 5),
                "sample_size": market_context.get("sample_size", 22),
                "data_age_minutes": market_context.get("data_age_minutes", 5),
            },
            feature_snapshot={"close_location": float(close_location), "macd_hist": float(row["macd_hist"]), "rel_volume": float(row["relative_volume"])},
        )


class EMATrendContinuationStrategy(BaseStrategy):
    name = "EMA Trend Continuation"
    horizon = Horizon.MEDIUM
    required_timeframes = ["15m", "1d"]

    def detect_setup(self, symbol: str, bars: pd.DataFrame, indicators: pd.DataFrame, market_context: dict) -> StrategySignalCandidate:
        row = indicators.iloc[-1]
        pullback = abs((row["close"] - row["ema_20"]) / row["ema_20"])
        triggered = bool(row["close"] > row["ema_20"] > row["ema_50"] and pullback < 0.012 and row["macd"] > row["macd_signal"])
        entry = float(row["close"])
        stop = round(row["ema_20"] - max(row["atr_14"] * 0.5, 0.25), 2)
        target1, target2 = self._risk_targets(entry, stop)
        return StrategySignalCandidate(
            strategy_type=StrategyType.EMA_TREND_CONTINUATION,
            symbol=symbol,
            horizon=self.horizon,
            triggered=triggered,
            entry=entry,
            stop=stop,
            target1=target1,
            target2=target2,
            reasoning=["Price is holding above the 20 and 50 EMA.", "Pullback stayed controlled near the 20 EMA before a strong close."],
            invalidation_conditions=["Close below 20 EMA", "20 EMA loses support slope"],
            metric_inputs={
                "trend_alignment": 24,
                "volume_confirmation": 12,
                "setup_quality": 13,
                "risk_reward": 13,
                "recent_bias": 8,
                "market_context": market_context.get("market_score", 7),
                "historical_strategy_performance": market_context.get("strategy_hit_rate_score", 5),
                "sample_size": market_context.get("sample_size", 38),
                "data_age_minutes": market_context.get("data_age_minutes", 15),
            },
            feature_snapshot={"pullback_pct": float(pullback), "ema_20": float(row["ema_20"]), "ema_50": float(row["ema_50"]), "rsi": float(row["rsi_14"])},
        )


class ConsolidationBreakoutStrategy(BaseStrategy):
    name = "Consolidation Breakout"
    horizon = Horizon.MEDIUM
    required_timeframes = ["1d"]

    def detect_setup(self, symbol: str, bars: pd.DataFrame, indicators: pd.DataFrame, market_context: dict) -> StrategySignalCandidate:
        row = indicators.iloc[-1]
        recent = indicators.tail(20)
        range_pct = (recent["high"].max() - recent["low"].min()) / max(row["close"], 0.01)
        triggered = bool(row["close"] > row["rolling_high_20"] * 0.998 and row["relative_volume"] > 1.5 and range_pct < 0.12)
        entry = float(row["close"])
        stop = round(recent["low"].min(), 2)
        target1, target2 = self._risk_targets(entry, stop, 2.2, 3.5)
        return StrategySignalCandidate(
            strategy_type=StrategyType.CONSOLIDATION_BREAKOUT,
            symbol=symbol,
            horizon=self.horizon,
            triggered=triggered,
            entry=entry,
            stop=stop,
            target1=target1,
            target2=target2,
            reasoning=["Price is breaking a 20-bar high.", "The prior range stayed relatively tight and volume expanded on the move."],
            invalidation_conditions=["Breakout fails back into base", "Volume confirmation disappears"],
            metric_inputs={
                "trend_alignment": 22,
                "volume_confirmation": min(float(row["relative_volume"]) * 9, 20),
                "setup_quality": 15,
                "risk_reward": 14,
                "recent_bias": 8,
                "market_context": market_context.get("market_score", 7),
                "historical_strategy_performance": market_context.get("strategy_hit_rate_score", 6),
                "sample_size": market_context.get("sample_size", 41),
                "data_age_minutes": market_context.get("data_age_minutes", 30),
            },
            feature_snapshot={"range_pct": float(range_pct), "rolling_high_20": float(row["rolling_high_20"]), "rel_volume": float(row["relative_volume"])},
        )


class LongTermTrendAlignmentStrategy(BaseStrategy):
    name = "Long-Term Trend Alignment"
    horizon = Horizon.LONG
    required_timeframes = ["1d"]

    def detect_setup(self, symbol: str, bars: pd.DataFrame, indicators: pd.DataFrame, market_context: dict) -> StrategySignalCandidate:
        row = indicators.iloc[-1]
        relative_strength = market_context.get("relative_strength_vs_spy", 0.04)
        triggered = bool(row["close"] > row["sma_50"] > row["sma_200"] and relative_strength > 0)
        entry = float(row["close"])
        stop = round(row["sma_50"] - max(row["atr_14"], 0.5), 2)
        target1, target2 = self._risk_targets(entry, stop, 2.5, 4.0)
        return StrategySignalCandidate(
            strategy_type=StrategyType.LONG_TERM_TREND_ALIGNMENT,
            symbol=symbol,
            horizon=self.horizon,
            triggered=triggered,
            entry=entry,
            stop=stop,
            target1=target1,
            target2=target2,
            reasoning=["Price is above both the 50 and 200 SMA.", "Relative strength versus SPY remains positive."],
            invalidation_conditions=["Close below the 50 SMA", "Relative strength deteriorates versus benchmark"],
            metric_inputs={
                "trend_alignment": 25,
                "volume_confirmation": 10,
                "setup_quality": 13,
                "risk_reward": 14,
                "recent_bias": 7,
                "market_context": market_context.get("market_score", 8),
                "historical_strategy_performance": market_context.get("strategy_hit_rate_score", 6),
                "sample_size": market_context.get("sample_size", 55),
                "data_age_minutes": market_context.get("data_age_minutes", 60),
            },
            feature_snapshot={"sma_50": float(row["sma_50"]), "sma_200": float(row["sma_200"]), "relative_strength_vs_spy": float(relative_strength)},
        )


STRATEGY_REGISTRY = {
    StrategyType.VWAP_RECLAIM: VWAPReclaimStrategy(),
    StrategyType.OPENING_RANGE_BREAKOUT: OpeningRangeBreakoutStrategy(),
    StrategyType.HIGH_RELATIVE_VOLUME_MOMENTUM: HighRelativeVolumeMomentumStrategy(),
    StrategyType.EMA_TREND_CONTINUATION: EMATrendContinuationStrategy(),
    StrategyType.CONSOLIDATION_BREAKOUT: ConsolidationBreakoutStrategy(),
    StrategyType.LONG_TERM_TREND_ALIGNMENT: LongTermTrendAlignmentStrategy(),
}
