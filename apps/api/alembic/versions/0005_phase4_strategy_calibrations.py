"""phase4: strategy_calibrations table

Revision ID: 0005_phase4_strategy_calibrations
Revises: 0004_phase3_strategy_types
Create Date: 2026-05-04 00:00:00

Adds the per-strategy + per-weights-version isotonic calibration store. The
calibration job writes one row per (strategy_id, weights_version) cohort; the
scanner reads it at score time to map raw → calibrated confidence.
"""
from alembic import op
import sqlalchemy as sa


revision = "0005_phase4_strategy_calibrations"
down_revision = "0004_phase3_strategy_types"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "strategy_calibrations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("strategy_id", sa.Integer(), sa.ForeignKey("strategy_definitions.id"), nullable=False),
        sa.Column("weights_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("fitted_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("sample_size", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("brier_score", sa.Float(), nullable=True),
        sa.Column("x_breaks_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")),
        sa.Column("y_values_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")),
        sa.Column("bucket_accuracy_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")),
        sa.Column("reliability_diagram_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")),
        sa.Column("is_valid", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index(
        "ix_strategy_calibrations_strategy_version",
        "strategy_calibrations",
        ["strategy_id", "weights_version"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_strategy_calibrations_strategy_version", table_name="strategy_calibrations")
    op.drop_table("strategy_calibrations")
