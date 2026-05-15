"""scan run tracking table

Revision ID: 0006_scan_runs
Revises: 0005_phase4_strategy_calibrations
Create Date: 2026-05-08 00:00:00

Adds a first-class scan_runs table so the UI can report actual manual and
scheduled scan completions even when a scan produces zero signals.
"""
from alembic import op
import sqlalchemy as sa


revision = "0006_scan_runs"
down_revision = "0005_phase4_strategy_calibrations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "scan_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("scan_batch_id", sa.String(length=96), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("horizon", sa.Enum("SHORT", "MEDIUM", "LONG", name="horizon"), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="running"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("signals_created", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("symbols_scanned", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("strategies_scanned", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.Text(), nullable=True),
    )
    op.create_index("ix_scan_runs_scan_batch_id", "scan_runs", ["scan_batch_id"], unique=True)
    op.create_index("ix_scan_runs_completed_at", "scan_runs", ["completed_at"])
    op.create_index("ix_scan_runs_source_completed_at", "scan_runs", ["source", "completed_at"])
    op.create_index(
        "ix_scan_runs_horizon_source_completed_at",
        "scan_runs",
        ["horizon", "source", "completed_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_scan_runs_horizon_source_completed_at", table_name="scan_runs")
    op.drop_index("ix_scan_runs_source_completed_at", table_name="scan_runs")
    op.drop_index("ix_scan_runs_completed_at", table_name="scan_runs")
    op.drop_index("ix_scan_runs_scan_batch_id", table_name="scan_runs")
    op.drop_table("scan_runs")
