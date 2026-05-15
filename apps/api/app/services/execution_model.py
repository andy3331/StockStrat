"""Realistic execution model for backtesting.

Touch-based win/loss accounting overstates expectancy in two ways:

1. The signal evaluates at the trigger BAR's CLOSE, but in real life you can't
   get filled at a price that's already gone. A realistic backtest enters at
   the NEXT bar's OPEN.

2. Stops fill at stop − slippage. With illiquid names or volatile bars, the
   slippage from "stop level touched" to "actually filled" can be 10-30 cents
   on a $100 stock, enough to flip expectancy negative on a tight-stop strat.

This module exposes:
- AdjustedTradeLevels: shifted entry/stop/target accounting for slippage.
- adjust_for_execution(...) : compute the adjusted levels for a backtest signal.
- ExecutionModel: knob bag (slippage_bps, slippage_atr_pct, commission_per_share).

Defaults are chosen to be slightly conservative for retail accounts on
mega-cap names — tighten them once you trade real size or smaller names.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ExecutionModel:
    """Slippage + commission assumptions used during backtest fills."""

    # Slippage as basis points of price (5 bp = 0.05%). Default for mega-caps.
    slippage_bps: float = 5.0
    # Additional slippage as a fraction of ATR — captures the wider-than-bp
    # slippage on stop fills during volatile bars.
    slippage_atr_pct: float = 0.10
    # Commission per share. Most retail brokers are zero today; non-zero for
    # institutional or international names.
    commission_per_share: float = 0.0
    # Whether to enter at next-bar open instead of trigger close. Always True
    # for honest backtests; the toggle exists for diagnostic comparisons.
    enter_at_next_open: bool = True


@dataclass(frozen=True)
class AdjustedTradeLevels:
    """Adjusted entry / stop / target for a single backtest signal.

    `effective_*` values are what the bar-walker should test against — they
    bake in slippage so realized P&L reflects what you'd actually receive.
    """

    effective_entry: float
    effective_stop: float
    effective_target1: float
    effective_target2: float | None
    slippage_per_share: float
    commission_per_share: float


def adjust_for_execution(
    *,
    next_open: float | None,
    trigger_close: float,
    stop: float,
    target1: float,
    target2: float | None,
    atr: float,
    model: ExecutionModel = ExecutionModel(),
) -> AdjustedTradeLevels:
    """Apply the execution model to a triggered signal.

    The entry price moves to next_open (slippage on entry is 0 — you took the
    next-open fill). The stop and targets are adjusted for slippage so the
    walker resolves them at fillable prices, not theoretical touches.
    """
    base_entry = next_open if (model.enter_at_next_open and next_open is not None) else trigger_close

    # Slippage estimate combines a basis-point component and an ATR-fraction.
    bp_slip = base_entry * (model.slippage_bps / 10_000)
    atr_slip = atr * model.slippage_atr_pct
    slippage = max(bp_slip, atr_slip)

    # Stop fills WORSE for the trader: long stop fills below the level by `slippage`.
    effective_stop = round(stop - slippage, 4)
    # Target fills SAME-OR-WORSE; we treat target as filled AT level (limit order).
    # That's optimistic but standard backtesting practice.
    effective_target1 = round(target1, 4)
    effective_target2 = round(target2, 4) if target2 is not None else None

    return AdjustedTradeLevels(
        effective_entry=round(base_entry, 4),
        effective_stop=effective_stop,
        effective_target1=effective_target1,
        effective_target2=effective_target2,
        slippage_per_share=round(slippage, 4),
        commission_per_share=model.commission_per_share,
    )
