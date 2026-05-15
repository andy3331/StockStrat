from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models.entities import Signal, StrategyDefinition, Symbol
from app.models.enums import Horizon, SignalStatus, StrategyType
from app.services.ticker_analysis import analyze_ticker


class FakeProvider:
    source_name = "alpaca"

    def get_bars(self, symbol: str, timeframe: str, start: datetime, end: datetime) -> pd.DataFrame:
        rows = []
        count = 260 if timeframe in {"1d", "1w"} else 180
        base = pd.Timestamp("2025-01-01", tz="UTC")
        for idx in range(count):
            close = 100 + idx * 0.4
            rows.append(
                {
                    "timestamp": base + (pd.Timedelta(days=idx) if timeframe in {"1d", "1w"} else pd.Timedelta(minutes=15 * idx)),
                    "open": close - 0.5,
                    "high": close + 1,
                    "low": close - 1,
                    "close": close,
                    "volume": 1_500_000,
                }
            )
        return pd.DataFrame(rows)

    def get_symbol_snapshot(self, symbol: str) -> dict:
        return {"latestTrade": {"p": 203.25}}


def test_ticker_analysis_returns_playbit_lines_and_active_signals(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    provider = FakeProvider()

    with Session(bind=engine) as db:
        symbol = Symbol(ticker="AAPL", active=True)
        strategy = StrategyDefinition(
            name="PlayBit EMA Long-Term Swing",
            horizon=Horizon.LONG,
            strategy_type=StrategyType.PLAYBIT_EMA_LONG_SWING,
            description="PlayBit test strategy",
            parameters_json={"user_defined": True},
            weights_json={"trend_alignment": 20},
            enabled=True,
        )
        db.add_all([symbol, strategy])
        db.commit()
        db.refresh(symbol)
        db.refresh(strategy)

        db.add(
            Signal(
                symbol_id=symbol.id,
                strategy_id=strategy.id,
                horizon=Horizon.LONG,
                signal_time=datetime(2026, 5, 14, tzinfo=UTC),
                scan_batch_id="batch-1",
                strategy_version=1,
                data_source="alpaca",
                timeframe="1d",
                entry_price=200.0,
                stop_price=190.0,
                target_1=220.0,
                target_2=235.0,
                confidence_score=72.0,
                reasoning_json={"bullets": ["PlayBit turn"], "meta": {"timeframe": "1d", "data_source": "alpaca"}},
                score_breakdown_json={},
                warnings_json=[],
                invalidation_json=["Close below PlayBit EMA Bottom"],
                status=SignalStatus.OPEN,
            )
        )
        db.commit()

        monkeypatch.setattr("app.services.ticker_analysis.get_market_data_provider", lambda: provider)
        monkeypatch.setattr(
            "app.services.ticker_analysis.get_price_bars",
            lambda _db, _symbol, tf, start, end, provider=None, min_rows=30, prefer_cache=False: FakeProvider().get_bars(_symbol.ticker, tf, start, end),
        )

        payload = analyze_ticker(db, ticker="AAPL", timeframe="1d", indicator_keys=["playbit_ema", "ema_20"])

    assert payload["ticker"] == "AAPL"
    assert payload["latest_price"] == 203.25
    assert len(payload["chart_series"]) > 50
    assert any(line["key"] == "playbit_ema_top" for line in payload["indicator_lines"])
    assert any(line["key"] == "ema_20" for line in payload["indicator_lines"])
    assert len(payload["active_signals"]) == 1
    assert payload["active_signals"][0]["strategy"] == "PlayBit EMA Long-Term Swing"


def test_ticker_analysis_uses_refreshed_active_signal_state(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    provider = FakeProvider()

    with Session(bind=engine) as db:
        symbol = Symbol(ticker="SPY", active=True)
        strategy = StrategyDefinition(
            name="Long-Term Trend Alignment",
            horizon=Horizon.LONG,
            strategy_type=StrategyType.LONG_TERM_TREND_ALIGNMENT,
            description="Refresh-state test strategy",
            parameters_json={},
            weights_json={"trend_alignment": 20},
            enabled=True,
        )
        db.add_all([symbol, strategy])
        db.commit()
        db.refresh(symbol)
        db.refresh(strategy)

        signal = Signal(
            symbol_id=symbol.id,
            strategy_id=strategy.id,
            horizon=Horizon.LONG,
            signal_time=datetime(2026, 5, 14, tzinfo=UTC),
            scan_batch_id="batch-2",
            strategy_version=1,
            data_source="alpaca",
            timeframe="1d",
            entry_price=200.0,
            stop_price=190.0,
            target_1=220.0,
            target_2=235.0,
            confidence_score=72.0,
            reasoning_json={"bullets": ["Trend trigger"], "meta": {"timeframe": "1d", "data_source": "alpaca"}},
            score_breakdown_json={},
            warnings_json=[],
            invalidation_json=["Close below support"],
            status=SignalStatus.OPEN,
        )
        db.add(signal)
        db.commit()
        db.refresh(signal)

        monkeypatch.setattr("app.services.ticker_analysis.get_market_data_provider", lambda: provider)
        monkeypatch.setattr(
            "app.services.ticker_analysis.get_price_bars",
            lambda _db, _symbol, tf, start, end, provider=None, min_rows=30, prefer_cache=False: FakeProvider().get_bars(_symbol.ticker, tf, start, end),
        )

        def fake_refresh(_db: Session, signal_id: int) -> Signal:
            refreshed = _db.query(Signal).filter(Signal.id == signal_id).one()
            refreshed.reasoning_json = {
                "bullets": ["Trend trigger"],
                "meta": {
                    "timeframe": "1d",
                    "data_source": "alpaca",
                    "latest_market_price": 230.0,
                },
            }
            _db.commit()
            _db.refresh(refreshed)
            return refreshed

        monkeypatch.setattr("app.services.ticker_analysis.refresh_signal", fake_refresh)

        payload = analyze_ticker(db, ticker="SPY", timeframe="1d", indicator_keys=["playbit_ema"])

    assert len(payload["active_signals"]) == 1
    assert payload["active_signals"][0]["action_state"] == "too_late"


def test_ticker_analysis_trims_visible_window_to_indicator_validity(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    provider = FakeProvider()

    with Session(bind=engine) as db:
        monkeypatch.setattr("app.services.ticker_analysis.get_market_data_provider", lambda: provider)
        monkeypatch.setattr(
            "app.services.ticker_analysis.get_price_bars",
            lambda _db, _symbol, tf, start, end, provider=None, min_rows=30, prefer_cache=False: FakeProvider().get_bars("QQQ", tf, start, end),
        )

        payload = analyze_ticker(db, ticker="QQQ", timeframe="1d", indicator_keys=["playbit_ema", "sma_200"])

    chart_start = payload["chart_series"][0]["time"]
    playbit_top = next(line for line in payload["indicator_lines"] if line["key"] == "playbit_ema_top")
    sma_200 = next(line for line in payload["indicator_lines"] if line["key"] == "sma_200")

    assert playbit_top["points"][0]["time"] == chart_start
    assert sma_200["points"][0]["time"] == chart_start
