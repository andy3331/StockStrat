# Actionable Trade Signal Platform Plan

Status legend:
- `[ ]` Not started
- `[-]` In progress
- `[x]` Done
- `[!]` Needs product decision

Last updated: 2026-05-09
Scope: turn the current app into a dependable, explainable, end-to-end actionable trade signal platform

## Platform Thesis

The app is no longer just a scanner.

It already has:
- multi-strategy signal generation
- normalized decision payloads
- signal detail and strategy lab UX
- live monitoring / watchlist support
- scheduled and manual scans
- outcome tracking
- first-pass decision-aware backtesting

What it still lacks is platform-grade closure around:
- signal trust
- execution readiness
- live management consistency
- evidence quality
- operational reliability

The goal is to move from:

`interesting signals appear`

to:

`I can trust what triggered, know whether it is actionable, monitor it intelligently, and evaluate whether the strategy deserves capital.`

## Current State Review

### What is already strong
- `[x]` Strategy logic is centralized and reviewable.
- `[x]` Signals now carry normalized decision metadata:
  - trade state
  - suggested action
  - entry quality
  - setup quality
  - trade quality
  - confidence caps
  - typed targets
- `[x]` Strategy-specific monitoring exists for many active strategies.
- `[x]` Strategy lab exposes management maturity and reliability state.
- `[x]` Scan scheduling, manual scans, watchlist monitoring, and alerts exist.
- `[x]` The app now distinguishes scheduled scans from manual scans in the UI.
- `[x]` Backtest reliability has improved materially:
  - no-lookahead guard
  - confidence-cap impact tracking
  - regime summaries
  - walk-forward summaries
  - first-pass directive reuse

### What is still weak
- `[ ]` Not every active strategy has equally deep trigger / stop / target / invalidation testing.
- `[ ]` Backtests still only partially simulate real monitored trade-management behavior.
- `[ ]` Reliability grades are better, but they still depend on local heuristics rather than a formal evidence framework tied to deployment quality.
- `[ ]` The app does not yet have a clean “capital readiness” or “do I actually take this trade?” layer above raw strategy output.
- `[ ]` Position sizing is present conceptually but not yet a first-class user workflow.
- `[ ]` There is not yet a portfolio / overlap / exposure layer.
- `[ ]` Universe quality and data quality controls are still not surfaced enough for trust.
- `[ ]` Operational observability is still light:
  - scan success is shown
  - but strategy failures, data staleness by subsystem, and per-job drift are not yet first-class

## Product Definition Of “Actionable”

A signal is only actionable if all of the following are true:

1. Setup validity
- the pattern is real and strategy-compliant

2. Trade geometry validity
- entry, stop, and target still make sense at the current price

3. Market permissibility
- the market regime and benchmark context do not materially veto the trade

4. Execution readiness
- the setup is not stale, too extended, or under immediate invalidation pressure

5. Management clarity
- the user knows:
  - what breaks the thesis
  - when to reduce risk
  - when to take partials
  - when to exit

6. Evidence quality
- the strategy has enough real evidence to justify user trust

If any of those are missing, the platform should say so explicitly.

## Strategic Gaps To Close

### 1. Signal Trust Layer
- `[ ]` Add a platform-level `actionability_status` independent of raw trigger state.
- `[ ]` Add a `capital_readiness` label:
  - `paper_only`
  - `small_size_ok`
  - `normal_size_ok`
  - `high_caution`
- `[ ]` Add user-facing reasons for why a signal is not ready for capital even if the setup exists.

Why this matters:
- A strategy can be valid while the current trade is still a bad bet.

### 2. Management Consistency Layer
- `[ ]` Reuse live monitoring directives in backtests more comprehensively.
- `[ ]` Normalize directive semantics across all active strategies:
  - `tighten_stop`
  - `take_partial`
  - `exit`
  - `review`
- `[ ]` Add strategy-specific staged management where appropriate:
  - breakout hold failure
  - reclaim loss
  - support retest weakening
  - RS decay
  - trend stall under prior highs

Why this matters:
- If live monitoring and backtesting diverge, the platform will teach the wrong lessons.

### 3. Evidence / Reliability Layer
- `[ ]` Formalize reliability requirements for each grade.
- `[ ]` Split evidence into:
  - logic coverage
  - historical backtest evidence
  - walk-forward evidence
  - live paper-tracking evidence
- `[ ]` Show evidence counts directly in strategy UI.
- `[ ]` Add residual-risk warnings even for “validated” strategies.

Why this matters:
- Users should trust evidence, not badges.

### 4. Execution Workflow Layer
- `[ ]` Add a clearer “if you take this trade” workflow in signal detail:
  - entry plan
  - stop plan
  - target plan
  - position sizing
  - management checkpoints
- `[ ]` Add a “promote to active trade” workflow from watchlist.
- `[ ]` Distinguish:
  - watched setup
  - planned trade
  - active trade
  - resolved trade

Why this matters:
- The app needs a stateful user workflow, not just stateful signals.

### 5. Portfolio / Exposure Layer
- `[ ]` Add overlap awareness:
  - same sector clustering
  - same theme clustering
  - same benchmark beta clustering
- `[ ]` Add per-horizon exposure guidance.
- `[ ]` Prevent five identical semiconductor breakout signals from being treated as five independent bets.

Why this matters:
- A signal platform without portfolio context is only half-actionable.

### 6. Data / Universe Trust Layer
- `[ ]` Expose why a symbol is in the universe.
- `[ ]` Surface stale or incomplete data warnings more aggressively.
- `[ ]` Show which signals were skipped because of data quality or missing context.
- `[ ]` Revisit universe curation and liquidity thresholds by horizon.

Why this matters:
- Users need to know whether they are seeing “no signal” or “insufficient data.”

### 7. Operational Reliability Layer
- `[ ]` Add a per-job health panel:
  - last success
  - last failure
  - duration
  - symbols scanned
  - strategies scanned
- `[ ]` Add strategy-level scan diagnostics:
  - triggered count
  - skipped count
  - veto count
  - failure count
- `[ ]` Add stale-data and provider warnings to the dashboard header.

Why this matters:
- A platform is only actionable if users trust that it actually ran correctly.

## Recommended Implementation Order

### Phase 1: Finish the decision engine
- `[-]` Complete backtest/live directive alignment.
- `[-]` Finish deeper management-rule simulation.
- `[-]` Expand active-strategy tests:
  - positive trigger
  - negative trigger
  - stop / target consistency
  - invalidation transition
  - cap-trigger behavior

Exit condition:
- Every active strategy has credible trigger/plan/management coverage.

### Phase 2: Add capital-readiness workflow
- `[ ]` Add `actionability_status`.
- `[ ]` Add `capital_readiness`.
- `[ ]` Add signal-detail workflow sections:
  - before entry
  - after entry
  - if weakening
  - if target approaching

Exit condition:
- A user can tell in one screen whether the setup is interesting, actionable, late, risky, or paper-only.

### Phase 3: Promote watchlist into active trade workflow
- `[ ]` Add explicit `planned` and `active` trade tracking.
- `[ ]` Let users mark “I took this trade.”
- `[ ]` Base monitoring on actual trade state where appropriate, not only raw signal state.
- `[ ]` Add trade journal metadata:
  - entered
  - skipped
  - exited
  - reason

Exit condition:
- The platform can track a signal from discovery through actual user monitoring.

### Phase 4: Build evidence and trust surfaces
- `[ ]` Add evidence cards in strategy detail:
  - test samples
  - walk-forward samples
  - paper-tracked samples
  - early-failure rates
  - management-exit rates
- `[ ]` Add “why not trusted yet?” messaging.
- `[ ]` Revisit reliability-grade thresholds with explicit platform rules.

Exit condition:
- Strategy trust is evidence-backed and inspectable.

### Phase 5: Add portfolio-awareness
- `[ ]` Sector concentration warnings
- `[ ]` correlated-signal clustering
- `[ ]` exposure summary by horizon
- `[ ]` duplicate-theme suppression or warnings

Exit condition:
- The platform helps the user avoid over-concentrating in the same idea.

### Phase 6: Add operational trust dashboard
- `[ ]` scan/job health panel
- `[ ]` data/provider freshness panel
- `[ ]` symbol/strategy skip diagnostics
- `[ ]` error surfacing for background jobs

Exit condition:
- The platform can explain when something did not run, not just when it did.

## Immediate Next Step Recommendation

Recommended next execution slice:

`Phase 1, Step 1: complete live/backtest directive alignment and expand strategy test coverage for the remaining active strategies.`

Why this should be next:
- It increases trust in both the signals and the evidence system.
- It keeps the platform from teaching users one management behavior while backtesting another.
- It strengthens the base before we add user-trade workflows and portfolio features.

## What “Done” Looks Like

This becomes a real actionable trade signal platform when a user can:

1. See only setups that are clearly explained.
2. Know whether the signal is:
   - watchlist only
   - actionable now
   - too late
   - at risk
   - exit-worthy
3. Understand exactly:
   - where risk is defined
   - what invalidates the thesis
   - what would cause a trim
   - what would cause an exit
4. Trust the strategy badge because the evidence is inspectable.
5. Monitor trades over time, not just view one-time alerts.
6. Avoid concentration and operational blind spots.

Until those are true, the app is a strong evolving signal engine, but not yet a fully dependable actionable trading platform.

## Progress Log

- `[x]` Normalized decision engine is in place across signal payloads and UI.
- `[x]` Reliability ladder is implemented and surfaced:
  - `unverified`
  - `logic_validated`
  - `backtested`
  - `walk_forward_validated`
  - `live_paper_validated`
- `[x]` Strategy detail and strategy list API surfaces are covered by reliability payload tests.
- `[x]` Backtest coverage now includes:
  - no-lookahead protection
  - confidence-cap separation from exit geometry
  - hard/soft management exits
  - profit-lock behavior near target 1
  - first-pass reuse of live management directives
- `[x]` Dedicated strategy trigger suites now cover:
  - `S1 VWAP Reclaim`
  - `S2 Opening Range Breakout`
  - `S3 High Relative Volume Momentum`
  - `S4 Bull Flag Continuation 5m`
  - `S5 Prior-Day-Level Reaction`
  - `S6 Demand Zone Reaction 5m`
  - `M1 EMA Trend Continuation`
  - `M2 Volatility Contraction Breakout`
  - `M3 RSI Reset`
  - `M4 Daily Bull Flag`
  - `M6 Daily Demand Zone`
  - `M7 Relative Strength Trend Pullback`
  - `L1 Long-Term Trend Alignment`
  - `L2 Relative Strength Pullback`
- `[x]` `M6 Daily Demand Zone` now handles short SMA history safely during slope checks instead of crashing on newer databases or compact test windows.
- `[-]` Remaining active strategies still need dedicated trigger/plan suites:
  - `L3`
  - `L4`
  - `L6`
- `[x]` New user-defined strategy `PlayBit EMA Long-Term Swing` added as a normalized long-horizon strategy with:
  - channel-state indicator support
  - explicit setup / entry / stop / target / invalidation semantics
  - management and backtest coverage
- `[x]` PlayBit live-signal behavior now distinguishes:
  - raw bullish indicator events
  - watchlist / pre-trigger candidates
  - filtered actionable entries
  - late / do-not-chase states
- `[x]` Raw PlayBit turns are now preserved in live scans instead of being silently suppressed by stricter market / volume / extension gates.
- `[x]` Backtest trust improved for replay-driven workflows:
  - UI no longer clamps long-horizon lookbacks to 365 days
  - expectancy now reflects mean realized return instead of the narrow full-target win formula
  - per-trade backtest replay records now include trigger/exit details plus chart data for inspection
  - strategy-lab visibility through seeded metadata
