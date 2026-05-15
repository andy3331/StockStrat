"""phase3: extend strategy_type enum with the new V2 strategies

Revision ID: 0004_phase3_strategy_types
Revises: 0003_phase2_feature_extension
Create Date: 2026-05-04 00:00:00

Postgres requires `ALTER TYPE ... ADD VALUE` outside of transactions for enums.
We use the autocommit_block context manager. Legacy values are preserved.
"""
from alembic import op


revision = "0004_phase3_strategy_types"
down_revision = "0003_phase2_feature_extension"
branch_labels = None
depends_on = None


NEW_VALUES = [
    "bull_flag_5m",
    "prior_day_level_reaction",
    "demand_zone_5m",
    "volatility_contraction_breakout",
    "daily_bull_flag",
    "earnings_beat_continuation",
    "daily_demand_zone",
    "relative_strength_pullback",
    "major_support_retest",
    "stage_2_breakout",
    "sector_rotation_leader",
    "weekly_demand_zone",
]


def upgrade() -> None:
    with op.get_context().autocommit_block():
        for value in NEW_VALUES:
            op.execute(f"ALTER TYPE strategy_type ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    # Postgres has no clean way to remove enum values without rebuilding the type
    # and rewriting every dependent column. We accept the asymmetry.
    pass
