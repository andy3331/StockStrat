"""phase2: extend signal_features with metric inputs and regime snapshot

Revision ID: 0003_phase2_feature_extension
Revises: 0002_phase1_outcomes_and_batches
Create Date: 2026-05-04 00:00:00

Adds the columns the centralized scoring + Phase 5 learning need, in two groups:
- metric_*_input: the seven 0..max metric values at trigger time (these become
  the regression features for weight learning).
- regime_*: a flat snapshot of the global MarketRegime at trigger time.
- suggested_position_size_pct: 1% account-risk recommendation.
"""

from alembic import op
import sqlalchemy as sa


revision = "0003_phase2_feature_extension"
down_revision = "0002_phase1_outcomes_and_batches"
branch_labels = None
depends_on = None


METRIC_COLUMNS = [
    "metric_trend_alignment",
    "metric_volume_confirmation",
    "metric_setup_quality",
    "metric_risk_reward",
    "metric_recent_bias",
    "metric_market_context",
    "metric_historical_strategy_performance",
]


def upgrade() -> None:
    for col in METRIC_COLUMNS:
        op.add_column("signal_features", sa.Column(col, sa.Float(), nullable=True))

    op.add_column("signal_features", sa.Column("regime_trend", sa.String(length=16), nullable=True))
    op.add_column("signal_features", sa.Column("regime_volatility", sa.String(length=16), nullable=True))
    op.add_column("signal_features", sa.Column("regime_breadth_pct", sa.Float(), nullable=True))
    op.add_column("signal_features", sa.Column("regime_spy_above_200sma", sa.Boolean(), nullable=True))
    op.add_column("signal_features", sa.Column("regime_vix_level", sa.Float(), nullable=True))
    op.add_column("signal_features", sa.Column("regime_score", sa.Float(), nullable=True))

    op.add_column("signal_features", sa.Column("suggested_position_size_pct", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("signal_features", "suggested_position_size_pct")
    op.drop_column("signal_features", "regime_score")
    op.drop_column("signal_features", "regime_vix_level")
    op.drop_column("signal_features", "regime_spy_above_200sma")
    op.drop_column("signal_features", "regime_breadth_pct")
    op.drop_column("signal_features", "regime_volatility")
    op.drop_column("signal_features", "regime_trend")
    for col in reversed(METRIC_COLUMNS):
        op.drop_column("signal_features", col)
