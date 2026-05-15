# Strategy Engine Implementation Workplan

Status legend:
- `[ ]` Not started
- `[-]` In progress
- `[x]` Done
- `[!]` Blocked / decision needed

Last updated: 2026-05-09
Owner: Codex + user review
Reference inputs:
- [codex_strategy_quality_review_plan.md](/E:/Projects/dev/stockstrat/codex_strategy_quality_review_plan.md:1)
- [STRATEGY_LOGIC_REVIEW.md](/E:/Projects/dev/stockstrat/STRATEGY_LOGIC_REVIEW.md:1)

## Executive Summary

This codebase is no longer just a raw scanner, but it is not yet a fully normalized trade-decision engine.

What already exists:
- Strategy implementations are centralized under [apps/api/app/services/strategies/](/E:/Projects/dev/stockstrat/apps/api/app/services/strategies).
- V2 strategies already return structured outputs through [StrategyResult](/E:/Projects/dev/stockstrat/apps/api/app/services/strategy_types.py:162).
- Signals already expose trade plans, management guidance, invalidation rules, chart overlays, watchlist status, and outcome details through [serializers.py](/E:/Projects/dev/stockstrat/apps/api/app/services/serializers.py:1).
- The UI already supports strategy pages, strategy detail, toggle controls, watchlists, live refresh, and signal detail views in [apps/web/components/](/E:/Projects/dev/stockstrat/apps/web/components).
- A basic backtest engine and outcome walker already exist in [backtest.py](/E:/Projects/dev/stockstrat/apps/api/app/services/backtest.py:1) and [outcome_walker.py](/E:/Projects/dev/stockstrat/apps/api/app/services/outcome_walker.py:1).

What is still missing:
- A universal decision object with normalized setup quality, trade quality, entry quality, target typing, confidence caps, and strategy reliability.
- Strategy-specific management logic is still partial and uneven.
- Targets, stops, and invalidation behavior remain inconsistent across strategies.
- Backtesting does not yet model the newer management states or universal confidence caps mechanically.

## Quant Review

My additional review, beyond the existing plan:

1. The biggest quality gap is not signal detection. It is post-detection normalization.
   The app already finds setups reasonably well, but it still describes them with mixed semantics across strategies.

2. The current scoring model is useful but not yet strategy-decision grade.
   The central scorer in [scoring.py](/E:/Projects/dev/stockstrat/apps/api/app/services/scoring.py:1) blends metric contributions into a single confidence score, but it does not clearly separate:
   - setup quality
   - trade geometry quality
   - market permissibility
   - live management state

3. The current signal payload already carries much of the UI surface we need.
   That means Sprint 1 should be a backend normalization pass more than a frontend rewrite.

4. The highest-risk implementation mistake would be trying to refactor every strategy at once.
   The safer path is:
   - add normalized decision types
   - map old strategies into them
   - then refactor the weakest strategies one by one

5. Backtesting should lag the decision-model refactor slightly.
   If we change strategy semantics and management rules, the backtest layer must follow those semantics, not lead them.

## Current Architecture Summary

### Backend strategy engine
- V2 strategy contract:
  - [apps/api/app/services/strategy_types.py](/E:/Projects/dev/stockstrat/apps/api/app/services/strategy_types.py:1)
  - [apps/api/app/services/strategies/base.py](/E:/Projects/dev/stockstrat/apps/api/app/services/strategies/base.py:1)
- Strategy registration:
  - [apps/api/app/services/strategies/__init__.py](/E:/Projects/dev/stockstrat/apps/api/app/services/strategies/__init__.py:1)
- Scan orchestration:
  - [apps/api/app/services/scanner.py](/E:/Projects/dev/stockstrat/apps/api/app/services/scanner.py:1)
- Market regime:
  - [apps/api/app/services/regime.py](/E:/Projects/dev/stockstrat/apps/api/app/services/regime.py:1)
- Central metric calculation:
  - [apps/api/app/services/features.py](/E:/Projects/dev/stockstrat/apps/api/app/services/features.py:1)
- Central scoring and calibration:
  - [apps/api/app/services/scoring.py](/E:/Projects/dev/stockstrat/apps/api/app/services/scoring.py:1)
  - [apps/api/app/services/calibration.py](/E:/Projects/dev/stockstrat/apps/api/app/services/calibration.py:1)

### Signal and strategy delivery
- Signal schemas:
  - [apps/api/app/schemas/signal.py](/E:/Projects/dev/stockstrat/apps/api/app/schemas/signal.py:1)
- Strategy schemas:
  - [apps/api/app/schemas/strategy.py](/E:/Projects/dev/stockstrat/apps/api/app/schemas/strategy.py:1)
- Serialization and management payload:
  - [apps/api/app/services/serializers.py](/E:/Projects/dev/stockstrat/apps/api/app/services/serializers.py:1)
- Signal refresh:
  - [apps/api/app/services/signal_refresh.py](/E:/Projects/dev/stockstrat/apps/api/app/services/signal_refresh.py:1)
- API surface:
  - [apps/api/app/api.py](/E:/Projects/dev/stockstrat/apps/api/app/api.py:1)

### UI surfaces already in place
- Dashboard screener / inspector:
  - [apps/web/components/dashboard-workbench.tsx](/E:/Projects/dev/stockstrat/apps/web/components/dashboard-workbench.tsx:1)
- Signal detail:
  - [apps/web/components/signal-detail-view.tsx](/E:/Projects/dev/stockstrat/apps/web/components/signal-detail-view.tsx:1)
  - [apps/web/components/signal-detail-chart.tsx](/E:/Projects/dev/stockstrat/apps/web/components/signal-detail-chart.tsx:1)
- Strategy lab:
  - [apps/web/components/strategy-lab-client.tsx](/E:/Projects/dev/stockstrat/apps/web/components/strategy-lab-client.tsx:1)
  - [apps/web/components/strategy-detail-panel.tsx](/E:/Projects/dev/stockstrat/apps/web/components/strategy-detail-panel.tsx:1)

### Backtesting and outcomes
- Historical outcomes:
  - [apps/api/app/services/outcomes.py](/E:/Projects/dev/stockstrat/apps/api/app/services/outcomes.py:1)
  - [apps/api/app/services/outcome_walker.py](/E:/Projects/dev/stockstrat/apps/api/app/services/outcome_walker.py:1)
- Backtest engine:
  - [apps/api/app/services/backtest.py](/E:/Projects/dev/stockstrat/apps/api/app/services/backtest.py:1)

## Repo-Specific Conclusions

### Already partially implemented
- `[x]` Basic trade-state style management exists today as:
  - `management_state`
  - `recommended_action`
  - `management_summary`
  - `management_guidance`
- `[x]` Strategy detail pages and sample alert drill-down already exist.
- `[x]` Manual strategy enable/disable already exists.
- `[x]` Watchlist / active monitoring already exists.

### Not yet normalized
- `[x]` Universal `TradeState` model matching the reviewed plan
- `[x]` Universal `SuggestedAction` model matching the reviewed plan
- `[x]` Distinct `setupQuality` vs `tradeQuality`
- `[x]` Universal `EntryQuality`
- `[x]` Universal `TargetType`
- `[x]` Universal confidence-cap tracking with user-facing reasons
- `[x]` Reliability grades

## Implementation Strategy

### Phase 0: Preserve and align
- `[x]` Keep existing management payload fields for UI stability during migration.
- `[x]` Add new normalized decision fields alongside old fields first.
- `[x]` Migrate UI to new fields only after backend mapping is stable.

Rationale:
- Lowest-risk path.
- Avoids breaking the dashboard and strategy detail pages while the model evolves.

## Proposed Type / Interface Changes

### 1. Add normalized decision types
- `[x]` Introduce new backend-side enums / literals in a shared strategy decision module.

Suggested backend shapes:

```ts
type TradeState =
  | "watchlist"
  | "fresh_trigger"
  | "active_valid"
  | "active_but_not_addable"
  | "thesis_at_risk"
  | "take_profit_zone"
  | "tighten_stop"
  | "trim_position"
  | "exit_now"
  | "invalidated"
  | "avoid";

type SuggestedAction =
  | "avoid"
  | "watch"
  | "wait_for_trigger"
  | "actionable_entry"
  | "late_do_not_chase"
  | "active_hold"
  | "active_tighten_stop"
  | "take_partial"
  | "exit";

type EntryQuality =
  | "early"
  | "ideal"
  | "acceptable"
  | "late"
  | "chasing";

type TargetType =
  | "structure_based"
  | "r_multiple"
  | "measured_move"
  | "mean_reversion"
  | "liquidity_level"
  | "trailing_exit";
```

### 2. Add a universal strategy decision object
- `[x]` Create a normalized `StrategyDecision` payload model and attach it to signal serialization.

Suggested home:
- `apps/api/app/services/strategy_decision.py`
or
- `apps/api/app/schemas/strategy_decision.py`

### 3. Add confidence-cap records
- `[x]` Add `confidence_caps` to signal detail payloads.
- `[x]` Preserve `raw_score`, `is_calibrated`, and current breakdown during migration.

### 4. Add quality score separation
- `[x]` Add:
  - `setup_quality_score`
  - `trade_quality_score`
  - `final_confidence_score`
- `[x]` Keep current `confidence` field for compatibility until frontend fully migrates.

## Ordered Implementation Plan

## Sprint 1: Foundation Refactor

Goal:
Normalize decision-making without rewriting every strategy immediately.

### Backend
- `[x]` Create new shared decision types and helper builders.
- `[x]` Add universal confidence-cap evaluation helpers.
- `[x]` Add universal entry-quality evaluation helpers.
- `[x]` Add target typing helpers.
- `[x]` Add setup quality vs trade quality composition rules.
- `[x]` Update serializers to expose normalized decision payloads.
- `[x]` Map current `management_state` / `recommended_action` into the new models for all existing signals.

### UI
- `[x]` Add support for:
  - trade state
  - suggested action
  - setup quality
  - trade quality
  - entry quality
  - confidence cap explanations
- `[x]` Do this first in signal detail and strategy sample detail.
- `[x]` Then add compact card/table versions in dashboard and strategy lab.

### Tests
- `[x]` Add unit tests for:
  - confidence caps
  - entry quality
  - target typing
  - setup vs trade quality separation
  - serializer decision payload

## Sprint 2: Refactor weakest trade plans

Goal:
Fix the strategies with the biggest mismatch between setup detection and trade plan quality.

### Priority order
- `[x]` S5 Prior-Day-Level Reaction
- `[x]` L1 Long-Term Trend Alignment
- `[x]` L4 Stage-2 Breakout

### Required outputs per strategy
- `[x]` Explicit entry method
- `[x]` Explicit stop type
- `[x]` Target type and reason
- `[x]` Soft invalidation rules
- `[x]` Management rules
- `[x]` Confidence caps

## Sprint 3: Strategy-specific live management

Goal:
Turn management from generic prose into mechanical, strategy-aware state transitions.

### First wave
- `[x]` S1 VWAP Reclaim
- `[x]` S2 Opening Range Breakout
- `[x]` M1 EMA Trend Continuation
- `[x]` L2 Relative Strength Pullback
- `[x]` M6 Daily Demand Zone
- `[x]` S5 Prior-Day-Level Reaction
- `[x]` L1 Long-Term Trend Alignment
- `[x]` L4 Stage-2 Breakout

### Deliverables
- `[x]` Real `thesis_at_risk` conditions
- `[x]` Real `tighten_stop` conditions
- `[x]` Real `trim_position` / `take_partial` conditions
- `[x]` Real `exit_now` conditions
- `[x]` UI copy that names the actual violated condition

## Sprint 4: Expand medium/long horizon strategy quality

Goal:
Bring the rest of the medium and long strategies up to the same trade-plan standard.

### Medium
- `[x]` M2 Volatility Contraction Breakout
- `[x]` M3 RSI Reset
- `[x]` M4 Daily Bull Flag

### Long
- `[x]` L3 Major Support Retest
- `[ ]` L6 Weekly Demand Zone
- `[x]` L6 Weekly Demand Zone
- `[ ]` Review whether the newer `Relative Strength Trend Pullback` user-defined strategy should become the default RS swing strategy once validated

## Sprint 5: Backtesting and reliability grades

Goal:
Make the decision engine testable, not just explainable.

### Backtest work
- `[-]` Refactor backtest engine to consume normalized decision objects where possible.
- `[-]` Simulate management rules mechanically.
- `[-]` Record performance before and after confidence caps.
- `[-]` Record performance by market regime.
- `[-]` Record performance by entry quality bucket.
- `[-]` Record false-trigger / failed-follow-through metrics where applicable.

### Reliability framework
- `[x]` Add:
  - `unverified`
  - `logic_validated`
  - `backtested`
  - `walk_forward_validated`
  - `live_paper_validated`
- `[x]` Surface reliability grade in strategy lab and strategy detail pages.

## UI Change Plan

### Phase A: Signal detail first
- `[x]` Add normalized decision panel to signal detail view.
- `[x]` Show:
  - setup quality
  - trade quality
  - trade state
  - suggested action
  - entry quality
  - confidence caps
  - target types

### Phase B: Dashboard compact display
- `[x]` Add small badges / columns for:
  - action
  - setup quality
  - trade quality
  - entry quality

### Phase C: Strategy lab / sample drill-down
- `[x]` Show per-strategy reliability grade.
- `[x]` Show whether the strategy has normalized management rules yet.
- `[x]` Show whether backtests are legacy or decision-model aware.

## Testing Plan

### Unit tests
- `[x]` Decision type helpers
- `[x]` Confidence cap engine
- `[x]` Entry quality engine
- `[x]` Target typing and R-multiple computation
- `[x]` Risk/reward gates

### Strategy tests
- `[-]` Add positive + negative trigger tests for each active strategy
- `[-]` Add stop / target consistency tests
- `[ ]` Add invalidation / management transition tests
- `[-]` Add cap-trigger tests for poor geometry and late entries

### Integration tests
- `[x]` Signal serialization includes normalized decision data
- `[x]` Strategy detail API surfaces strategy quality and reliability fields
- `[-]` Dashboard remains stable with old and new fields during migration

### Backtest tests
- `[x]` No lookahead bias
- `[-]` Management rules applied consistently
- `[x]` Confidence caps modify outcomes only through defined rules

## Risks and Assumptions

### Risks
- `[!]` Over-refactoring too early could break current useful workflows.
- `[!]` Some strategies are better viewed as ranking/campaign systems than one-shot trade plans.
- `[!]` Existing scorer and calibration assumptions may need staged migration to avoid invalidating prior historical comparisons.
- `[!]` The frontend already has unrelated Next build/prerender issues; those are outside this workstream but can slow verification.

### Assumptions
- `[x]` We can introduce new payload fields without breaking existing consumers because this is a local app stack we control.
- `[x]` We should preserve current signal and strategy pages while migrating, not rewrite the whole interface up front.
- `[x]` The best implementation path is additive first, replacement second.

## Recommended Working Order For Us

1. `[x]` Implement shared decision types and confidence-cap helpers.
2. `[x]` Add serializer support and UI read support for the new normalized fields.
3. `[x]` Migrate one strong strategy end to end as the reference pattern:
   - suggested candidate: `M1 EMA Trend Continuation`
4. `[x]` Refactor S5, L1, and L4 next.
5. `[x]` Convert live management for S1, S2, M1, L2, and M6.
6. `[-]` Upgrade backtest engine after decision models stabilize.

## Progress Log

- `[x]` Existing strategy logic review completed in [STRATEGY_LOGIC_REVIEW.md](/E:/Projects/dev/stockstrat/STRATEGY_LOGIC_REVIEW.md:1)
- `[x]` User-defined `Relative Strength Trend Pullback` strategy added
- `[x]` Strategy filtering added to screener
- `[x]` Strategy lab drill-down and enable/disable controls already in place
- `[x]` Active watchlist and live monitoring framework already in place
- `[x]` Universal decision model foundation added to backend signal serialization
- `[x]` Universal confidence-cap engine foundation added
- `[x]` Entry-quality inference foundation added
- `[x]` Initial target typing foundation added
- `[x]` Normalized decision UI added to signal detail, dashboard, signal cards, and strategy samples
- `[x]` `M1 EMA Trend Continuation` now emits explicit pullback anchor, invalidation level, and target-type metadata
- `[x]` Mechanical live-management directives added for `M1 EMA Trend Continuation`
- `[x]` Mechanical live-management directives added for `S2 Opening Range Breakout`
- `[x]` Mechanical live-management directives added for `S1 VWAP Reclaim`
- `[x]` Mechanical live-management directives added for `L2 Relative Strength Pullback`
- `[x]` Mechanical live-management directives added for `M6 Daily Demand Zone`
- `[x]` Detail serialization now exposes clearer support / invalidation anchors for `L2` and `M6`
- `[x]` UI now explicitly surfaces the rule that fired for tighten-stop / partial-profit / invalidation states
- `[x]` `S5 Prior-Day-Level Reaction` now emits explicit PDL anchor, hard invalidation level, and target-type metadata
- `[x]` `L1 Long-Term Trend Alignment` now emits explicit breakout trigger, hard invalidation level, and target-type metadata
- `[x]` `L4 Stage-2 Breakout` now emits explicit base pivot, hard invalidation level, and measured-move target metadata
- `[x]` Mechanical live-management directives added for `S5 Prior-Day-Level Reaction`
- `[x]` Mechanical live-management directives added for `L1 Long-Term Trend Alignment`
- `[x]` Mechanical live-management directives added for `L4 Stage-2 Breakout`
- `[x]` `M2 Volatility Contraction Breakout` now emits explicit breakout pivot, hard invalidation level, and target-type metadata
- `[x]` `M3 RSI Reset` now emits explicit reset support, hard invalidation level, and target-type metadata
- `[x]` `M4 Daily Bull Flag` now emits explicit flag pivot, hard invalidation level, and measured-move target metadata
- `[x]` Mechanical live-management directives added for `M2 Volatility Contraction Breakout`
- `[x]` Mechanical live-management directives added for `M3 RSI Reset`
- `[x]` Mechanical live-management directives added for `M4 Daily Bull Flag`
- `[x]` Strategy lab now surfaces management maturity, provisional reliability grade, and backtest-engine state per strategy
- `[x]` `L3 Major Support Retest` now emits explicit 200 SMA anchor, hard invalidation level, and target-type metadata
- `[x]` `L6 Weekly Demand Zone` now emits explicit weekly-zone anchor, hard invalidation level, and target-type metadata
- `[x]` Mechanical live-management directives added for `L3 Major Support Retest`
- `[x]` Mechanical live-management directives added for `L6 Weekly Demand Zone`
- `[-]` Backtest engine now emits decision-aware confidence caps, target typing, and decision summaries per run
- `[-]` Backtest engine now simulates early management exits from normalized soft/hard invalidation levels
- `[-]` Soft management failure in backtests now arms a tightened stop instead of forcing an immediate exit, and reclaim-above-support clears that tightened stop
- `[-]` Backtest engine now arms a profit-lock stop when price reaches the live-management `take_partial` zone near target 1
- `[-]` Backtest engine now distinguishes hard thesis-break exits from softer re-entry / support-failure exits
- `[-]` Backtest V2 context now uses real benchmark slices for SPY/QQQ instead of a static neutral placeholder
- `[-]` Backtest results now include confidence-cap impact, regime summaries, and false-trigger metrics
- `[x]` Reliability grading now uses the explicit ladder: `unverified` -> `logic_validated` -> `backtested` -> `walk_forward_validated` -> `live_paper_validated`
- `[x]` Strategy detail now surfaces the latest persisted backtest summary and whether it used the decision-aware engine
- `[x]` Strategy detail now surfaces walk-forward test win rate and walk-forward test expectancy alongside the latest backtest summary
- `[x]` Focused reliability tests now cover all explicit grade transitions, including `live_paper_validated`
- `[x]` Backtest tests now explicitly guard against lookahead leakage in `_evaluate_at_index`
- `[x]` Strategy detail API test now verifies reliability grade, reason, engine, and walk-forward backtest fields end to end
- `[x]` Strategy list API test now verifies reliability grade and decision-aware engine state
- `[x]` Backtest tests now verify confidence caps change decision metadata without changing exit-path geometry
- `[x]` Backtest tests now verify profit-lock stop behavior when a trade reaches the take-partial zone but rolls over before target 1
- `[x]` Backtest tests now verify strategy-specific directive reuse can tighten stops even when no generic soft threshold is available
- `[x]` Dedicated trigger and metric suites added for `S3 High Relative Volume Momentum`
- `[x]` Dedicated trigger and metric suites added for `S4 Bull Flag Continuation 5m`
- `[x]` Dedicated trigger and metric suites added for `S6 Demand Zone Reaction 5m`
- `[x]` Dedicated trigger and metric suites added for `M2 Volatility Contraction Breakout`
- `[x]` Dedicated trigger and metric suites added for `M3 RSI Reset`
- `[x]` Dedicated trigger and metric suites added for `M4 Daily Bull Flag`
- `[x]` Dedicated trigger and metric suites added for `M6 Daily Demand Zone`
- `[x]` Dedicated trigger and metric suites added for `S5 Prior-Day-Level Reaction`
- `[x]` Dedicated trigger and metric suites added for `L1 Long-Term Trend Alignment`
- `[x]` Dedicated trigger and metric suites added for `L2 Relative Strength Pullback`
- `[x]` `M6 Daily Demand Zone` slope validation now tolerates shorter available `SMA-50` history instead of assuming a full 20 populated points.
- `[x]` Focused verification passed:
  - API decision tests
  - signal-management rule tests
  - M1 strategy tests
  - S1 regression tests
  - ORB and M7 regression tests
  - S5 / L1 / L4 management rule tests
  - M2 / M3 / M4 management rule tests
  - L3 / L6 management rule tests
  - backtest decision-hook tests
  - cap-impact / regime-summary backtest tests
  - hard-vs-soft management-exit backtest tests
  - strategy reliability grade tests
  - no-lookahead backtest tests
  - strategy-detail API reliability payload tests
  - strategy-list API reliability payload tests
  - confidence-cap separation backtest tests
  - directive-reuse backtest tests
  - S3 / S4 / S6 strategy trigger tests
  - M2 / M3 / M4 / M6 strategy trigger tests
  - S5 / L1 / L2 strategy trigger tests
  - web TypeScript compile
  - dashboard and strategy-lab runtime smoke checks
- `[x]` Reliability grade framework implemented and surfaced in the UI
- `[x]` New user-defined long strategy `L7 PlayBit EMA Long-Term Swing` implemented with:
  - reusable PlayBit EMA indicator fields (`emaTop = EMA(high, 200)`, `emaBot = EMA(close, 200)`)
  - fresh bullish turn / bullish hold / bullish reclaim setup detection
  - next-bar-break entry planning, structured stops, staged targets, and runner plan
  - live-management directives for neutral/gray warning and bearish/red exit behavior
- `[x]` PlayBit live-signal semantics tightened to preserve the raw indicator event:
  - fresh bullish turns now persist even when stricter filters downgrade them to watchlist-only
  - watchlist / pre-trigger / late states are now explicit in the serialized signal payload
  - stricter market, liquidity, volume, extension, and risk/reward rules now classify the event instead of suppressing it
- `[x]` Backtest replay usability upgraded for strategy review:
  - removed the stale 365-day frontend clamp so long-horizon runs honor the requested lookback
  - corrected aggregate expectancy to use realized trade outcomes
  - added inspectable per-trade replay payloads with chart bars and overlays to support trigger-by-trigger review
  - strategy-page visibility as `user_defined`
  - long-horizon end-of-day scan inclusion via seeded registration
  - focused indicator / strategy / management / backtest / API metadata tests

## Immediate Next Step

Recommended next implementation task:

`Sprint 5, Step 6: reuse more of the live monitoring directive model inside backtests, especially strategy-specific tighten-stop and take-partial behavior, then expand coverage to those richer directive paths.`

That is now the next highest-leverage step because the reliability ladder and its API surface are covered, and the backtest now has first-pass profit locking. The remaining quality gap is deeper reuse of the live directive model so simulated management behavior stays aligned with what the user sees on monitored signals.
