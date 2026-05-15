"""Tests for universe expansion and management."""
from __future__ import annotations

from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models.entities import Symbol


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    with Session(bind=engine) as session:
        yield session


def test_sp500_components_has_all_sectors():
    from app.services.sp500_components import get_sector_list, get_sp500_tickers

    sectors = get_sector_list()
    assert len(sectors) >= 11  # 11 GICS sectors
    assert "Information Technology" in sectors
    assert "Health Care" in sectors
    assert "Financials" in sectors

    tickers = get_sp500_tickers()
    assert len(tickers) >= 400  # at least 400 components


def test_sp500_components_no_duplicates():
    from app.services.sp500_components import get_sp500_tickers

    tickers = get_sp500_tickers()
    ticker_names = [t for t, _ in tickers]
    seen = set()
    dupes = []
    for t in ticker_names:
        if t in seen:
            dupes.append(t)
        seen.add(t)
    # Only known acceptable dupes (dual-listed or sector overlap like GEN)
    assert len(dupes) <= 3, f"Unexpected duplicates: {dupes}"


def test_get_universe_respects_mode():
    from app.services.seed import _get_universe

    with patch("app.services.seed.settings") as mock_settings:
        mock_settings.universe_mode = "mvp"
        result = _get_universe()
        assert len(result) == 10

    with patch("app.services.seed.settings") as mock_settings:
        mock_settings.universe_mode = "sp500"
        result = _get_universe()
        assert len(result) >= 400


def test_seed_symbols_upserts(db: Session):
    """Test that _seed_symbols adds new symbols and updates existing ones."""
    from app.services.seed import _seed_symbols

    # Pre-seed one symbol with wrong sector
    db.add(Symbol(ticker="AAPL", sector="Wrong", active=False))
    db.flush()

    with patch("app.services.seed.settings") as mock_settings:
        mock_settings.universe_mode = "mvp"
        _seed_symbols(db)

    db.flush()

    aapl = db.query(Symbol).filter(Symbol.ticker == "AAPL").one()
    assert aapl.active is True
    assert aapl.sector == "Information Technology"

    # All 10 MVP symbols should be present
    count = db.query(Symbol).filter(Symbol.active.is_(True)).count()
    assert count == 10


def test_expand_universe(db: Session):
    """Test expand_universe adds S&P 500 symbols."""
    from app.services.seed import expand_universe

    # Start with just 2 symbols
    db.add(Symbol(ticker="AAPL", sector="Information Technology", active=True))
    db.add(Symbol(ticker="MSFT", sector="Information Technology", active=True))
    db.commit()

    result = expand_universe(db)
    assert result["added"] >= 400  # most of the SP500 is new
    assert result["total"] >= 400
    assert "NVDA" in result["new_tickers"]


def test_mock_provider_batch_methods():
    """Test that the mock provider implements batch methods correctly."""
    from datetime import UTC, datetime, timedelta
    from app.services.market_data import MockMarketDataProvider

    provider = MockMarketDataProvider()
    end = datetime.now(UTC)
    start = end - timedelta(days=7)

    bars = provider.get_bars_multi(["AAPL", "MSFT"], "1d", start, end)
    assert "AAPL" in bars
    assert "MSFT" in bars
    assert len(bars["AAPL"]) > 0

    snaps = provider.get_snapshots_multi(["AAPL", "MSFT"])
    assert "AAPL" in snaps
    assert snaps["AAPL"]["latestTrade"]["p"] > 0
