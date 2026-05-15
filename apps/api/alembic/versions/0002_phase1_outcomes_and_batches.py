"""phase1: scan_batch_id, strategy_version, outcome bar-walker columns, weights_version

Revision ID: 0002_phase1_outcomes_and_batches
Revises: 0001_initial_schema
Create Date: 2026-05-04 00:00:00

Adds:
- signals.scan_batch_id (indexed) and signals.strategy_version, plus a unique
  composite index on (symbol_id, strategy_id, scan_batch_id) so the scanner can
  upsert instead of deleting prior signals.
- signal_outcomes columns to store the bar-walker exit decision: exit_reason,
  exit_price, exit_time, held_bars, realized_pnl_pct, was_partial.
- strategy_definitions.weights_version (cohort tag) and disabled_reason (audit).

Note: signals existing prior to this migration will have NULL scan_batch_id. The
upgrade backfills them with their created_at iso string so the unique index can
be created without conflicts.
"""

from alembic import op
import sqlalchemy as sa


revision = "0002_phase1_outcomes_and_batches"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # --- signals ----------------------------------------------------------
    op.add_column("signals", sa.Column("scan_batch_id", sa.String(length=64), nullable=True))
    op.add_column("signals", sa.Column("strategy_version", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("signals", sa.Column("data_source", sa.String(length=32), nullable=False, server_default="mock"))
    op.add_column("signals", sa.Column("timeframe", sa.String(length=8), nullable=False, server_default="1d"))

    # Backfill from reasoning_json for any existing rows so the new NOT NULL columns
    # have meaningful values.
    op.execute(
        "UPDATE signals SET scan_batch_id = COALESCE(scan_batch_id, signal_time::text), "
        "data_source = COALESCE(reasoning_json->'meta'->>'data_source', 'mock'), "
        "timeframe = COALESCE(reasoning_json->'meta'->>'timeframe', '1d')"
    )
    op.alter_column("signals", "scan_batch_id", nullable=False)

    op.create_index("ix_signals_scan_batch_id", "signals", ["scan_batch_id"])
    op.create_index(
        "ix_signals_symbol_strategy_batch",
        "signals",
        ["symbol_id", "strategy_id", "scan_batch_id"],
        unique=True,
    )
    op.create_index("ix_signals_data_source", "signals", ["data_source"])

    # --- signal_outcomes --------------------------------------------------
    op.add_column("signal_outcomes", sa.Column("exit_reason", sa.String(length=16), nullable=True))
    op.add_column("signal_outcomes", sa.Column("exit_price", sa.Float(), nullable=True))
    op.add_column("signal_outcomes", sa.Column("exit_time", sa.DateTime(timezone=True), nullable=True))
    op.add_column("signal_outcomes", sa.Column("held_bars", sa.Integer(), nullable=True))
    op.add_column("signal_outcomes", sa.Column("realized_pnl_pct", sa.Float(), nullable=True))
    op.add_column(
        "signal_outcomes",
        sa.Column("was_partial", sa.Boolean(), nullable=False, server_default=sa.false()),
    )

    # --- strategy_definitions --------------------------------------------
    op.add_column(
        "strategy_definitions",
        sa.Column("weights_version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column(
        "strategy_definitions",
        sa.Column("disabled_reason", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("strategy_definitions", "disabled_reason")
    op.drop_column("strategy_definitions", "weights_version")

    op.drop_column("signal_outcomes", "was_partial")
    op.drop_column("signal_outcomes", "realized_pnl_pct")
    op.drop_column("signal_outcomes", "held_bars")
    op.drop_column("signal_outcomes", "exit_time")
    op.drop_column("signal_outcomes", "exit_price")
    op.drop_column("signal_outcomes", "exit_reason")

    op.drop_index("ix_signals_data_source", table_name="signals")
    op.drop_index("ix_signals_symbol_strategy_batch", table_name="signals")
    op.drop_index("ix_signals_scan_batch_id", table_name="signals")
    op.drop_column("signals", "timeframe")
    op.drop_column("signals", "data_source")
    op.drop_column("signals", "strategy_version")
    op.drop_column("signals", "scan_batch_id")
