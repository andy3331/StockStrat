"""Bar-by-bar trade outcome resolution.

Replaces the old broken approach of `target_hit = max_high >= target` and
`stop_hit = min_low <= stop` evaluated independently — that logic counted any
trade whose stop was *ever* touched as a loss, even if the target had already
hit first. Real P&L depends on which level the price reached first.

This walker iterates bars in order and resolves the first level touched per the
following rules:

1. If a single bar has both `low <= stop` and `high >= target1`, the order is
   ambiguous from OHLC alone. Conservative rule: assume stop-first → loss. The
   outcome is tagged `ambiguous` so callers can exclude it from calibration if
   they want a stricter dataset.

2. Otherwise, the first bar that touches a level wins:
   - `low <= stop` → stop loss; exit at stop price.
   - `high >= target2` (when a target2 exists) → full exit at target2.
   - `high >= target1` → take partial: half off at target1, trail stop to entry,
     keep walking. If a later bar hits target2 → blended win. If a later bar
     comes back to entry → flat half (so net P&L = +0.5R from the first half).
   - `high >= target1` and no target2 → full exit at target1.

3. If max_hold_bars elapse without resolution → exit at last bar's close
   (`time_stop`).

Outputs OutcomeReport with everything callers need to persist into SignalOutcome
or aggregate into per-strategy stats.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

import pandas as pd


EXIT_TARGET1 = "target1"
EXIT_TARGET2 = "target2"
EXIT_STOP = "stop"
EXIT_TIME_STOP = "time_stop"
EXIT_AMBIGUOUS = "ambiguous"
EXIT_OPEN = "open"


@dataclass(frozen=True)
class OutcomeReport:
    """Result of walking the bars after a signal trigger.

    realized_pnl_pct is signed: positive for profitable exits, negative for losses,
    expressed as percentage of entry.
    """

    exit_reason: str
    exit_price: float
    exit_time: datetime | None
    held_bars: int
    realized_pnl_pct: float
    max_gain_pct: float
    max_loss_pct: float
    target_hit: bool
    stop_hit: bool
    was_partial: bool
    # outcome_score in [-1, +1], primarily used by learning. Wins (target_hit and not
    # stop after) → +1; full stops → 0; partial / time stops scaled proportionally.
    outcome_score: float | None


def _row_time(row) -> datetime | None:
    ts = row.get("timestamp")
    if ts is None:
        return None
    if hasattr(ts, "to_pydatetime"):
        return ts.to_pydatetime()
    if isinstance(ts, datetime):
        return ts
    return pd.to_datetime(ts, utc=True).to_pydatetime()


def walk_long_trade(
    bars: pd.DataFrame,
    entry: float,
    stop: float,
    target1: float,
    target2: float | None,
    max_hold_bars: int,
) -> OutcomeReport:
    """Resolve the outcome of a long trade by walking forward in time.

    `bars` must be ordered ascending by time and contain at least columns
    high/low/close (timestamp optional but recommended).

    Important: `bars` should *exclude* the trigger bar itself. Pass the bars
    *after* the signal_time only — typically bars[idx+1:].
    """
    if entry <= 0:
        raise ValueError("entry must be positive")
    if stop >= entry:
        raise ValueError("stop must be below entry for a long trade")

    risk = entry - stop
    max_gain_pct = 0.0
    max_loss_pct = 0.0
    target_hit_flag = False
    stop_hit_flag = False

    walk = bars.iloc[:max_hold_bars] if max_hold_bars and len(bars) > max_hold_bars else bars
    if walk.empty:
        return OutcomeReport(
            exit_reason=EXIT_OPEN,
            exit_price=entry,
            exit_time=None,
            held_bars=0,
            realized_pnl_pct=0.0,
            max_gain_pct=0.0,
            max_loss_pct=0.0,
            target_hit=False,
            stop_hit=False,
            was_partial=False,
            outcome_score=None,
        )

    state_partial_taken = False
    trailing_stop = stop  # raised to `entry` after a partial take

    for i, (_, row) in enumerate(walk.iterrows(), start=1):
        high = float(row["high"])
        low = float(row["low"])
        close = float(row["close"])

        bar_gain_pct = ((high - entry) / entry) * 100
        bar_loss_pct = ((low - entry) / entry) * 100
        if bar_gain_pct > max_gain_pct:
            max_gain_pct = bar_gain_pct
        if bar_loss_pct < max_loss_pct:
            max_loss_pct = bar_loss_pct

        hit_target2 = target2 is not None and high >= target2
        hit_target1 = high >= target1
        hit_stop = low <= trailing_stop

        # Ambiguous bar: both stop and target1 touched in the same bar.
        if hit_target1 and hit_stop and not state_partial_taken:
            # Stop and a target hit on the same bar — OHLC cannot tell us which came
            # first. Conservative: treat as stop loss and tag ambiguous.
            stop_hit_flag = True
            realized = ((trailing_stop - entry) / entry) * 100
            return OutcomeReport(
                exit_reason=EXIT_AMBIGUOUS,
                exit_price=trailing_stop,
                exit_time=_row_time(row),
                held_bars=i,
                realized_pnl_pct=round(realized, 4),
                max_gain_pct=round(max_gain_pct, 4),
                max_loss_pct=round(max_loss_pct, 4),
                target_hit=True,
                stop_hit=True,
                was_partial=False,
                outcome_score=0.0,
            )

        # Once partial is taken we're trailing at break-even on the runner. Stop on the
        # runner = flat half of the trade at target1.
        if state_partial_taken and hit_stop:
            partial_pct = ((target1 - entry) / entry) * 100
            runner_pct = ((trailing_stop - entry) / entry) * 100  # ≈ 0 if trailing == entry
            realized = 0.5 * partial_pct + 0.5 * runner_pct
            return OutcomeReport(
                exit_reason=EXIT_TARGET1 if abs(runner_pct) < 1e-6 else EXIT_STOP,
                exit_price=(target1 + trailing_stop) / 2,
                exit_time=_row_time(row),
                held_bars=i,
                realized_pnl_pct=round(realized, 4),
                max_gain_pct=round(max_gain_pct, 4),
                max_loss_pct=round(max_loss_pct, 4),
                target_hit=True,
                stop_hit=True,
                was_partial=True,
                outcome_score=round(0.5, 4),
            )

        if hit_target2:
            target_hit_flag = True
            partial_pct = ((target1 - entry) / entry) * 100 if state_partial_taken else 0.0
            runner_pct = ((target2 - entry) / entry) * 100
            if state_partial_taken:
                realized = 0.5 * partial_pct + 0.5 * runner_pct
                was_partial = True
            else:
                realized = runner_pct
                was_partial = False
            return OutcomeReport(
                exit_reason=EXIT_TARGET2,
                exit_price=target2,
                exit_time=_row_time(row),
                held_bars=i,
                realized_pnl_pct=round(realized, 4),
                max_gain_pct=round(max_gain_pct, 4),
                max_loss_pct=round(max_loss_pct, 4),
                target_hit=True,
                stop_hit=False,
                was_partial=was_partial,
                outcome_score=1.0,
            )

        if hit_target1 and not state_partial_taken:
            if target2 is None:
                # No runner; full exit at target1.
                target_hit_flag = True
                realized = ((target1 - entry) / entry) * 100
                return OutcomeReport(
                    exit_reason=EXIT_TARGET1,
                    exit_price=target1,
                    exit_time=_row_time(row),
                    held_bars=i,
                    realized_pnl_pct=round(realized, 4),
                    max_gain_pct=round(max_gain_pct, 4),
                    max_loss_pct=round(max_loss_pct, 4),
                    target_hit=True,
                    stop_hit=False,
                    was_partial=False,
                    outcome_score=1.0,
                )
            # Take half off, trail to break-even, continue walking.
            state_partial_taken = True
            trailing_stop = entry
            target_hit_flag = True
            continue

        if hit_stop:
            stop_hit_flag = True
            realized = ((trailing_stop - entry) / entry) * 100
            return OutcomeReport(
                exit_reason=EXIT_STOP,
                exit_price=trailing_stop,
                exit_time=_row_time(row),
                held_bars=i,
                realized_pnl_pct=round(realized, 4),
                max_gain_pct=round(max_gain_pct, 4),
                max_loss_pct=round(max_loss_pct, 4),
                target_hit=False,
                stop_hit=True,
                was_partial=False,
                outcome_score=0.0,
            )

    # If we have not yet observed enough forward bars to reach the configured
    # hold window, the trade is still open.
    if max_hold_bars and len(walk) < max_hold_bars:
        return OutcomeReport(
            exit_reason=EXIT_OPEN,
            exit_price=float(walk.iloc[-1]["close"]),
            exit_time=_row_time(walk.iloc[-1]),
            held_bars=len(walk),
            realized_pnl_pct=0.0,
            max_gain_pct=round(max_gain_pct, 4),
            max_loss_pct=round(max_loss_pct, 4),
            target_hit=target_hit_flag,
            stop_hit=stop_hit_flag,
            was_partial=state_partial_taken,
            outcome_score=None,
        )

    # Time stop: exit at last bar's close once the full hold window has elapsed.
    last = walk.iloc[-1]
    last_close = float(last["close"])
    held = len(walk)
    if state_partial_taken:
        partial_pct = ((target1 - entry) / entry) * 100
        runner_pct = ((last_close - entry) / entry) * 100
        realized = 0.5 * partial_pct + 0.5 * runner_pct
        was_partial = True
    else:
        realized = ((last_close - entry) / entry) * 100
        was_partial = False
    score: float | None
    if realized >= 0:
        # Map favorable time-stops to a positive partial score relative to planned reward.
        planned_reward_pct = ((target1 - entry) / entry) * 100
        score = round(min(realized / planned_reward_pct, 1.0), 4) if planned_reward_pct > 0 else 0.5
    else:
        # planned_loss_pct is a positive number representing the planned downside
        # in percent. realized is negative; their ratio is negative → score in [-1, 0).
        planned_loss_pct = ((entry - stop) / entry) * 100
        score = round(max(realized / planned_loss_pct, -1.0), 4) if planned_loss_pct > 0 else 0.0

    return OutcomeReport(
        exit_reason=EXIT_TIME_STOP,
        exit_price=last_close,
        exit_time=_row_time(last),
        held_bars=held,
        realized_pnl_pct=round(realized, 4),
        max_gain_pct=round(max_gain_pct, 4),
        max_loss_pct=round(max_loss_pct, 4),
        target_hit=target_hit_flag,
        stop_hit=stop_hit_flag,
        was_partial=was_partial,
        outcome_score=score,
    )


def walk_long_trade_from_iter(
    rows: Iterable[dict],
    entry: float,
    stop: float,
    target1: float,
    target2: float | None,
    max_hold_bars: int,
) -> OutcomeReport:
    """Convenience wrapper for tests / non-pandas callers."""
    return walk_long_trade(
        pd.DataFrame(list(rows)),
        entry=entry,
        stop=stop,
        target1=target1,
        target2=target2,
        max_hold_bars=max_hold_bars,
    )
