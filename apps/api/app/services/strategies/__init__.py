"""Strategy registry — single source of truth for the scanner.

During migration this package merges:
  - V2 (Phase 3) strategies, registered by their modules below.
  - Legacy strategies still living in `app.services.strategies_legacy`.

`STRATEGY_REGISTRY` is the dict the scanner consults. Its values may be either
- a `StrategyBaseV2` instance (Phase 3), or
- a legacy strategy object (old Strategy contract).
The scanner's `LegacyStrategyAdapter` handles the latter case transparently.

Once Phase 3 is feature-complete, `strategies_legacy.py` is deleted and this
file becomes Phase 3-only.
"""
from __future__ import annotations

from typing import Mapping

from app.models.enums import StrategyType
from app.services.strategies.base import StrategyBaseV2
from app.services.strategies_legacy import STRATEGY_REGISTRY as _LEGACY_REGISTRY

# Built-in V2 registry, populated as Phase 3 strategies are added.
_V2_REGISTRY: dict[StrategyType, StrategyBaseV2] = {}


def register(strategy: StrategyBaseV2) -> None:
    """Register a Phase 3 strategy by its strategy_type."""
    if strategy.strategy_type in _V2_REGISTRY:
        raise RuntimeError(
            f"Duplicate Phase 3 registration for {strategy.strategy_type}: "
            f"{type(_V2_REGISTRY[strategy.strategy_type]).__name__} vs {type(strategy).__name__}"
        )
    _V2_REGISTRY[strategy.strategy_type] = strategy


def _bootstrap() -> None:
    """Import strategy modules so they self-register via `register(...)`."""
    # Short
    from app.services.strategies import s1_vwap_reclaim  # noqa: F401
    from app.services.strategies import s2_opening_range_breakout  # noqa: F401
    from app.services.strategies import s3_high_rel_volume_momentum  # noqa: F401
    from app.services.strategies import s4_bull_flag_5m  # noqa: F401
    from app.services.strategies import s5_prior_day_level  # noqa: F401
    from app.services.strategies import s6_demand_zone_5m  # noqa: F401

    # Medium
    from app.services.strategies import m1_ema_trend_continuation  # noqa: F401
    from app.services.strategies import m2_volatility_contraction  # noqa: F401
    from app.services.strategies import m3_rsi_reset  # noqa: F401
    from app.services.strategies import m4_daily_bull_flag  # noqa: F401
    # M5 (Earnings PEAD) is stubbed — registration deferred until earnings provider exists.
    from app.services.strategies import m6_daily_demand_zone  # noqa: F401
    from app.services.strategies import m7_relative_strength_trend_pullback  # noqa: F401

    # Long
    from app.services.strategies import l1_long_term_trend_alignment  # noqa: F401
    from app.services.strategies import l2_relative_strength_pullback  # noqa: F401
    from app.services.strategies import l3_major_support_retest  # noqa: F401
    from app.services.strategies import l4_stage_2_breakout  # noqa: F401
    # L5 (Sector Rotation) is stubbed — registration deferred until sector ETF data exists.
    from app.services.strategies import l6_weekly_demand_zone  # noqa: F401
    from app.services.strategies import l7_playbit_ema_long_swing  # noqa: F401


_bootstrap()


def _merged_registry() -> Mapping[StrategyType, object]:
    """V2 takes precedence over legacy when both exist for a strategy_type."""
    merged: dict[StrategyType, object] = dict(_LEGACY_REGISTRY)
    merged.update(_V2_REGISTRY)
    return merged


# The name `STRATEGY_REGISTRY` is what the scanner imports. Computed at import
# time after _bootstrap has populated _V2_REGISTRY.
STRATEGY_REGISTRY: Mapping[StrategyType, object] = _merged_registry()


def v2_registry() -> Mapping[StrategyType, StrategyBaseV2]:
    """Read-only view of just the V2 strategies."""
    return dict(_V2_REGISTRY)


__all__ = ["register", "v2_registry", "STRATEGY_REGISTRY"]
