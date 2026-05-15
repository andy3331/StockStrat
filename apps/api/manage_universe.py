"""CLI tool to manage the StockStrat symbol universe.

Usage:
    python manage_universe.py expand     # Add all S&P 500 components
    python manage_universe.py status     # Show current universe stats
    python manage_universe.py list       # List all active tickers
    python manage_universe.py set-mode mvp|sp500  # Change UNIVERSE_MODE in .env
"""
from __future__ import annotations

import sys
from pathlib import Path

# Ensure the app package is importable
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sqlalchemy.orm import Session

from app.db.session import engine
from app.models.entities import Symbol
from app.services.seed import expand_universe
from app.services.sp500_components import get_sp500_tickers, get_sector_list


def cmd_expand():
    """Add all S&P 500 components to the database."""
    from app.db.base import Base
    Base.metadata.create_all(bind=engine)

    with Session(bind=engine) as db:
        result = expand_universe(db)
    print(f"Universe expanded: {result['added']} new tickers added ({result['total']} total in S&P 500 list).")
    if result["new_tickers"]:
        print("New tickers:", ", ".join(sorted(result["new_tickers"][:20])))
        if len(result["new_tickers"]) > 20:
            print(f"  ... and {len(result['new_tickers']) - 20} more.")


def cmd_status():
    """Show current universe statistics."""
    with Session(bind=engine) as db:
        total = db.query(Symbol).count()
        active = db.query(Symbol).filter(Symbol.active.is_(True)).count()
        sectors = (
            db.query(Symbol.sector, db.query(Symbol).filter(Symbol.active.is_(True)).correlate(None).count())
        )
        # Simple sector breakdown
        from sqlalchemy import func
        sector_counts = (
            db.query(Symbol.sector, func.count(Symbol.id))
            .filter(Symbol.active.is_(True))
            .group_by(Symbol.sector)
            .order_by(func.count(Symbol.id).desc())
            .all()
        )

    print(f"Universe: {active} active / {total} total symbols")
    print(f"\nSector breakdown:")
    for sector, count in sector_counts:
        print(f"  {sector or 'Unknown':<30} {count:>4}")


def cmd_list():
    """List all active tickers."""
    with Session(bind=engine) as db:
        symbols = (
            db.query(Symbol)
            .filter(Symbol.active.is_(True))
            .order_by(Symbol.ticker)
            .all()
        )
    for s in symbols:
        print(f"{s.ticker:<8} {s.sector or ''}")
    print(f"\nTotal: {len(symbols)} active symbols")


def cmd_set_mode(mode: str):
    """Update the .env file with the chosen universe mode."""
    if mode not in ("mvp", "sp500"):
        print(f"Invalid mode: {mode}. Must be 'mvp' or 'sp500'.")
        sys.exit(1)

    env_path = Path(__file__).resolve().parents[2] / ".env"
    if not env_path.exists():
        env_path.write_text(f"UNIVERSE_MODE={mode}\n", encoding="utf-8")
        print(f"Created {env_path} with UNIVERSE_MODE={mode}")
        return

    lines = env_path.read_text(encoding="utf-8").splitlines()
    found = False
    for i, line in enumerate(lines):
        if line.startswith("UNIVERSE_MODE="):
            lines[i] = f"UNIVERSE_MODE={mode}"
            found = True
            break
    if not found:
        lines.append(f"UNIVERSE_MODE={mode}")

    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Updated {env_path}: UNIVERSE_MODE={mode}")
    print("Restart the API server for the change to take effect.")


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    command = sys.argv[1].lower()
    if command == "expand":
        cmd_expand()
    elif command == "status":
        cmd_status()
    elif command == "list":
        cmd_list()
    elif command == "set-mode":
        if len(sys.argv) < 3:
            print("Usage: python manage_universe.py set-mode mvp|sp500")
            sys.exit(1)
        cmd_set_mode(sys.argv[2])
    else:
        print(f"Unknown command: {command}")
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main()
