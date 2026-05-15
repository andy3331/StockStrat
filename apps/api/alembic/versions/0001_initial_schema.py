"""initial schema

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-05-04 00:00:00
"""

from alembic import op
import sqlalchemy as sa

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None

horizon_enum = sa.Enum("short", "medium", "long", name="horizon")
signal_status_enum = sa.Enum(
    "open", "target_hit", "stopped", "expired", "invalidated", name="signal_status"
)
strategy_type_enum = sa.Enum(
    "vwap_reclaim",
    "opening_range_breakout",
    "high_relative_volume_momentum",
    "ema_trend_continuation",
    "consolidation_breakout",
    "rsi_reset",
    "long_term_trend_alignment",
    "relative_strength_trend",
    "support_retest",
    name="strategy_type",
)


def upgrade() -> None:
    bind = op.get_bind()
    horizon_enum.create(bind, checkfirst=True)
    signal_status_enum.create(bind, checkfirst=True)
    strategy_type_enum.create(bind, checkfirst=True)

    op.create_table(
        "symbols",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ticker", sa.String(length=16), nullable=False, unique=True),
        sa.Column("sector", sa.String(length=128), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "price_bars",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("symbol_id", sa.Integer(), sa.ForeignKey("symbols.id"), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open", sa.Float(), nullable=False),
        sa.Column("high", sa.Float(), nullable=False),
        sa.Column("low", sa.Float(), nullable=False),
        sa.Column("close", sa.Float(), nullable=False),
        sa.Column("volume", sa.BigInteger(), nullable=False),
    )
    op.create_index("ix_price_bars_symbol_timeframe_timestamp", "price_bars", ["symbol_id", "timeframe", "timestamp"], unique=True)

    op.create_table(
        "strategy_definitions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=128), nullable=False, unique=True),
        sa.Column("horizon", horizon_enum, nullable=False),
        sa.Column("strategy_type", strategy_type_enum, nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("parameters_json", sa.JSON(), nullable=False),
        sa.Column("weights_json", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "signals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("symbol_id", sa.Integer(), sa.ForeignKey("symbols.id"), nullable=False),
        sa.Column("strategy_id", sa.Integer(), sa.ForeignKey("strategy_definitions.id"), nullable=False),
        sa.Column("horizon", horizon_enum, nullable=False),
        sa.Column("signal_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("entry_price", sa.Float(), nullable=False),
        sa.Column("stop_price", sa.Float(), nullable=False),
        sa.Column("target_1", sa.Float(), nullable=False),
        sa.Column("target_2", sa.Float(), nullable=True),
        sa.Column("confidence_score", sa.Float(), nullable=False),
        sa.Column("reasoning_json", sa.JSON(), nullable=False),
        sa.Column("score_breakdown_json", sa.JSON(), nullable=False),
        sa.Column("warnings_json", sa.JSON(), nullable=False),
        sa.Column("invalidation_json", sa.JSON(), nullable=False),
        sa.Column("status", signal_status_enum, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "signal_features",
        sa.Column("signal_id", sa.Integer(), sa.ForeignKey("signals.id"), primary_key=True),
        sa.Column("rsi", sa.Float(), nullable=True),
        sa.Column("macd", sa.Float(), nullable=True),
        sa.Column("rel_volume", sa.Float(), nullable=True),
        sa.Column("atr", sa.Float(), nullable=True),
        sa.Column("distance_from_vwap", sa.Float(), nullable=True),
        sa.Column("trend_score", sa.Float(), nullable=True),
        sa.Column("market_score", sa.Float(), nullable=True),
        sa.Column("risk_reward", sa.Float(), nullable=True),
        sa.Column("feature_snapshot_json", sa.JSON(), nullable=False),
    )

    op.create_table(
        "signal_outcomes",
        sa.Column("signal_id", sa.Integer(), sa.ForeignKey("signals.id"), primary_key=True),
        sa.Column("target_hit", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("stop_hit", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("max_gain_pct", sa.Float(), nullable=True),
        sa.Column("max_loss_pct", sa.Float(), nullable=True),
        sa.Column("outcome_score", sa.Float(), nullable=True),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "backtest_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_time", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("lookback_days", sa.Integer(), nullable=False),
        sa.Column("strategy_id", sa.Integer(), sa.ForeignKey("strategy_definitions.id"), nullable=False),
        sa.Column("symbol_universe_json", sa.JSON(), nullable=False),
        sa.Column("timeframe", sa.String(length=8), nullable=False),
        sa.Column("results_json", sa.JSON(), nullable=False),
    )

    op.create_table(
        "strategy_performance_daily",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("strategy_id", sa.Integer(), sa.ForeignKey("strategy_definitions.id"), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("signals_count", sa.Integer(), nullable=False),
        sa.Column("win_rate", sa.Float(), nullable=False),
        sa.Column("avg_gain", sa.Float(), nullable=False),
        sa.Column("avg_loss", sa.Float(), nullable=False),
        sa.Column("calibration_json", sa.JSON(), nullable=False),
        sa.Column("proposed_weight_changes_json", sa.JSON(), nullable=False),
    )
    op.create_index("ix_strategy_performance_daily_strategy_date", "strategy_performance_daily", ["strategy_id", "as_of_date"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_strategy_performance_daily_strategy_date", table_name="strategy_performance_daily")
    op.drop_table("strategy_performance_daily")
    op.drop_table("backtest_runs")
    op.drop_table("signal_outcomes")
    op.drop_table("signal_features")
    op.drop_table("signals")
    op.drop_table("strategy_definitions")
    op.drop_index("ix_price_bars_symbol_timeframe_timestamp", table_name="price_bars")
    op.drop_table("price_bars")
    op.drop_table("symbols")

    bind = op.get_bind()
    strategy_type_enum.drop(bind, checkfirst=True)
    signal_status_enum.drop(bind, checkfirst=True)
    horizon_enum.drop(bind, checkfirst=True)
