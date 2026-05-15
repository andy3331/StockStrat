import enum


class Horizon(str, enum.Enum):
    SHORT = "short"
    MEDIUM = "medium"
    LONG = "long"


class SignalStatus(str, enum.Enum):
    OPEN = "open"
    TARGET_HIT = "target_hit"
    STOPPED = "stopped"
    EXPIRED = "expired"
    INVALIDATED = "invalidated"


class StrategyType(str, enum.Enum):
    # SHORT
    VWAP_RECLAIM = "vwap_reclaim"
    OPENING_RANGE_BREAKOUT = "opening_range_breakout"
    HIGH_RELATIVE_VOLUME_MOMENTUM = "high_relative_volume_momentum"
    BULL_FLAG_5M = "bull_flag_5m"
    PRIOR_DAY_LEVEL_REACTION = "prior_day_level_reaction"
    DEMAND_ZONE_5M = "demand_zone_5m"

    # MEDIUM
    EMA_TREND_CONTINUATION = "ema_trend_continuation"
    VOLATILITY_CONTRACTION_BREAKOUT = "volatility_contraction_breakout"
    RSI_RESET = "rsi_reset"
    DAILY_BULL_FLAG = "daily_bull_flag"
    EARNINGS_BEAT_CONTINUATION = "earnings_beat_continuation"
    DAILY_DEMAND_ZONE = "daily_demand_zone"
    RELATIVE_STRENGTH_TREND_PULLBACK = "relative_strength_trend_pullback"

    # LONG
    LONG_TERM_TREND_ALIGNMENT = "long_term_trend_alignment"
    RELATIVE_STRENGTH_PULLBACK = "relative_strength_pullback"
    MAJOR_SUPPORT_RETEST = "major_support_retest"
    STAGE_2_BREAKOUT = "stage_2_breakout"
    SECTOR_ROTATION_LEADER = "sector_rotation_leader"
    WEEKLY_DEMAND_ZONE = "weekly_demand_zone"
    PLAYBIT_EMA_LONG_SWING = "playbit_ema_long_swing"

    # Legacy aliases — kept so old DB rows still resolve. Do NOT use in new seeds.
    CONSOLIDATION_BREAKOUT = "consolidation_breakout"
    RELATIVE_STRENGTH_TREND = "relative_strength_trend"
    SUPPORT_RETEST = "support_retest"
