# Codex Strategy Quality Review & Implementation Plan

## Role
Act as a quant-minded product engineer and principal engineer.

You are reviewing and improving an existing stock strategy engine. The goal is to move the application from a pattern scanner into a reliable, explainable trading decision-support system.

This is not financial advice. All outputs must be framed as probabilistic trading setups with quantified risk, not predictions.

---

## Current Context

The application already has multiple active trading strategies under:

```text
apps/api/app/services/strategies/
```

The active strategies currently include short-horizon, medium-horizon, and long-horizon strategies.

The current logic review shows that many strategies already define:

- Trigger
- Entry
- Stop
- Target 1
- Target 2
- Invalidation
- Max hold

However, the app still behaves too much like a signal scanner. It needs to become a trade decision system.

The core product-quality gap is this:

> The app should not only say “this strategy triggered.” It should say whether the setup is actionable, whether the user should wait, whether the entry is late, where risk is defined, when the setup is invalidated, and how the trade should be managed after entry.

---

# Executive Objective

Refactor the strategy engine so every active strategy can produce a standardized, explainable decision object containing:

1. Setup detection
2. Entry execution status
3. Risk/reward validation
4. Trade state
5. Suggested action
6. Confidence score
7. Confidence caps
8. Stop/target logic
9. Live-management rules
10. User-facing explanation
11. Backtestable behavior

The app should move from:

```text
Strategy triggered
```

to:

```text
Setup quality: 86
Trade quality: 72
Action: Wait for trigger
Reason: Pattern is valid, but current price has not broken above the signal candle high.
Entry: 148.50
Stop: 142.90
Target 1: 159.70
Target 2: 165.30
Risk/reward: 2.0R / 3.0R
Invalidation: Daily close below 142.90 or loss of 21 EMA after entry.
```

---

# Guiding Principle

Do not create a black-box predictor.

Build a transparent rules engine with explainable outputs.

The app should communicate probabilities, trade structure, and risk clearly. It should never imply certainty.

Avoid wording such as:

- Guaranteed
- Prediction
- Sure thing
- Risk-free
- Cannot lose

---

# Priority 1 — Add a Universal Trade State Engine

Add a standardized trade state model used by every strategy.

## Required Type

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
```

## Purpose

Every strategy should be able to return not only whether a setup exists, but what the user should do next.

Examples:

```text
watchlist = setup is forming, but no entry trigger yet
fresh_trigger = setup just became actionable
active_valid = trade is active and thesis remains valid
thesis_at_risk = setup has weakened but hard stop has not triggered
tighten_stop = risk should be reduced
trim_position = partial profits should be considered
exit_now = soft invalidation or failed follow-through occurred
invalidated = thesis is broken
avoid = setup quality or risk/reward is unacceptable
```

## Acceptance Criteria

- Every strategy returns a valid `tradeState`.
- Invalidation rules are not only text; they map to actual trade states.
- The UI can display the state as a badge and explanation.
- The backtest engine can use these states for simulated management behavior.

---

# Priority 2 — Add Suggested Action Labels

Add a standardized suggested action model.

## Required Type

```ts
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
```

## Examples

```text
Confidence: 84
Action: Wait for trigger
Reason: Setup is constructive, but price has not broken above the signal candle high.
```

```text
Confidence: 71
Action: Late — do not chase
Reason: Breakout is valid, but current price is 0.9 ATR above the trigger level.
```

```text
Confidence: 58
Action: Avoid
Reason: Setup triggered directly into nearby resistance with less than 1.2R to target.
```

## Acceptance Criteria

- Every strategy result includes `suggestedAction`.
- The action must be derived from strategy state, entry quality, risk/reward, and invalidation status.
- The action must be displayed in user-facing strategy cards.

---

# Priority 3 — Separate Setup Quality from Trade Quality

Add two distinct scores.

## Setup Quality

Measures whether the pattern itself is valid.

Examples:

- Trend alignment
- Pattern structure
- Relative strength
- Volume confirmation
- Pullback quality
- Compression quality
- Demand-zone quality

## Trade Quality

Measures whether the trade is actionable at the current price.

Examples:

- Entry not extended
- Risk/reward acceptable
- Stop distance reasonable
- Target realistic
- Not directly under resistance
- Spread/liquidity acceptable
- No immediate earnings risk

## Required Output

```ts
interface StrategyQualityScores {
  setupQuality: number; // 0-100
  tradeQuality: number; // 0-100
  confidenceScore: number; // 0-100 final score after caps
}
```

## Example UI Copy

```text
Setup Quality: 88
Trade Quality: 62
Action: Watch, do not enter yet

Reason:
The bull flag structure is strong, but current price is extended above the breakout level, reducing risk/reward.
```

## Acceptance Criteria

- A high setup quality must not automatically imply actionable entry.
- Bad trade geometry must reduce trade quality even if setup quality is high.
- UI should display both scores or make the distinction clear.

---

# Priority 4 — Normalize Target Construction

Many current strategies mix structure-based targets and R-multiple targets too casually.

Add a target classification model.

## Required Type

```ts
type TargetType =
  | "structure_based"
  | "r_multiple"
  | "measured_move"
  | "mean_reversion"
  | "liquidity_level"
  | "trailing_exit";
```

## Required Target Interface

```ts
interface StrategyTarget {
  price: number;
  type: TargetType;
  rMultiple?: number;
  reason: string;
  confidence?: number;
}
```

## Target Construction Rules

Use a clear hierarchy:

1. Prefer nearby structure when the strategy thesis is structure-based.
2. Prefer mean-reversion levels when the strategy thesis is mean reversion.
3. Prefer measured moves when the strategy thesis is pattern expansion.
4. Use R-multiple fallback only when no clean structure level exists.
5. Always calculate R-multiple for every target.
6. Downgrade or avoid if target 1 is less than 1.5R away.

## Acceptance Criteria

- Every target includes a type and reason.
- Every target includes calculated R multiple when entry and stop are available.
- The system does not blindly use `max(prior high, entry + 2R)` unless the reason is explicitly modeled.
- The UI explains why each target exists.

---

# Priority 5 — Add Universal Risk/Reward Gates

A setup should not be high confidence unless the trade is actually worth taking.

## Required Confidence Caps

```ts
if (riskRewardToTarget1 < 1.5) capScoreAt(69);
if (riskRewardToTarget1 < 1.2) markAsAvoid();
if (stopDistancePercent > maxReasonableStopPercent) capScoreAt(64);
if (entryIsExtendedFromTriggerLevel) capScoreAt(69);
if (averageVolumeTooLow) capScoreAt(59);
if (spreadTooWide) capScoreAt(59);
if (setupTriggeredIntoResistanceWithin1R) capScoreAt(69);
if (earningsWithinNextNDays) capScoreAt(69);
```

## Acceptance Criteria

- Risk/reward is calculated for every actionable setup.
- Poor risk/reward reduces trade quality and final confidence.
- The app can explain confidence caps.
- The user sees why a setup was downgraded.

---

# Priority 6 — Add Late Entry / Chasing Detection

Many strategies use close-based triggers. This is acceptable for scanning, but can create late entries.

## Required Type

```ts
type EntryQuality =
  | "early"
  | "ideal"
  | "acceptable"
  | "late"
  | "chasing";
```

## Suggested Logic

```ts
if (entryPrice > triggerLevel + 0.5 * atr) {
  entryQuality = "late";
  capScoreAt(74);
}

if (entryPrice > triggerLevel + 1.0 * atr) {
  entryQuality = "chasing";
  capScoreAt(59);
}
```

## User-Facing Explanation

```text
Setup is valid, but entry is extended. Wait for pullback or consolidation.
```

## Acceptance Criteria

- Every strategy with breakout/reclaim logic calculates entry quality.
- Late entries are downgraded.
- Chasing entries are marked avoid or capped sharply.
- UI displays late-entry warnings clearly.

---

# Universal Strategy Decision Object

Implement or refactor toward a common decision object.

```ts
interface StrategyDecision {
  strategyId: string;
  strategyName: string;
  symbol: string;
  timeframe: "intraday" | "swing" | "position" | "long_term";

  setupDetected: boolean;
  actionableNow: boolean;

  tradeState: TradeState;
  suggestedAction: SuggestedAction;
  entryQuality?: EntryQuality;

  setupQuality: number;
  tradeQuality: number;
  confidenceScore: number;
  confidenceLabel: "elite" | "strong" | "acceptable" | "weak" | "avoid";

  confidenceCaps: ConfidenceCap[];

  entry?: TradeEntry;
  stop?: TradeStop;
  targets: StrategyTarget[];
  riskReward?: RiskRewardSummary;

  invalidationRules: InvalidationRule[];
  managementRules: ManagementRule[];

  explanation: StrategyExplanation;
  warnings: string[];
}
```

Supporting types:

```ts
interface ConfidenceCap {
  cap: number;
  reason: string;
  triggered: boolean;
}

interface TradeEntry {
  price: number;
  triggerLevel: number;
  method: "close_confirmation" | "buy_stop" | "intrabar_break" | "reclaim" | "pullback_entry";
  reason: string;
}

interface TradeStop {
  price: number;
  type: "hard_stop" | "structure_stop" | "atr_stop" | "hybrid_stop";
  reason: string;
}

interface RiskRewardSummary {
  riskPerShare: number;
  stopDistancePercent: number;
  target1R: number;
  target2R?: number;
  isAcceptable: boolean;
}

interface InvalidationRule {
  condition: string;
  stateIfTriggered: TradeState;
  suggestedActionIfTriggered: SuggestedAction;
  severity: "soft" | "medium" | "hard";
}

interface ManagementRule {
  condition: string;
  resultingState: TradeState;
  suggestedAction: SuggestedAction;
  reason: string;
}

interface StrategyExplanation {
  summary: string;
  whySetupExists: string[];
  whyActionableOrNot: string[];
  riskExplanation: string;
  invalidationExplanation: string;
  managementExplanation?: string;
}
```

---

# Strategy-Specific Refactor Priorities

## Tier 1 — Fix Immediately

These strategies have the biggest trade-plan mismatch.

---

## S5 Prior-Day-Level Reaction

### Problem

The current target logic mixes mean reversion, structure, and synthetic extension.

Current behavior:

```text
target1 = VWAP if above, else day open, else 1.5R fallback
target2 = prior-day high if above target1, else mirrored extension
```

### Required Refactor

Split into two explicit variants.

## S5A — Prior-Day Low Mean Reversion

Use when the thesis is reclaiming prior-day low and reverting toward VWAP/open.

Targets:

```text
target1 = VWAP
target2 = day open or nearest intraday supply
```

Invalidation:

```text
close back below PDL
failure to reclaim VWAP within N bars
repeated grind around PDL
```

## S5B — Prior-Day Low Full Range Rotation

Use when the thesis is reclaiming PDL and rotating toward prior-day high.

Additional requirements:

```text
daily trend up
market regime supportive
strong reclaim candle
close in top quartile
relative volume > 1.5
VWAP reclaimed or near reclaim
```

Targets:

```text
target1 = VWAP / day open
target2 = prior-day midpoint
target3 = prior-day high
```

---

## L1 Long-Term Trend Alignment

### Problem

This is better as a ranking or campaign strategy than a single trade setup.

### Required Refactor

Convert L1 into:

```text
L1 Trend Campaign Candidate
```

Rules should support:

```text
initial entry
add-on entries
partial profit
trailing stop
trend invalidation
relative strength failure
```

Suggested logic:

```text
Initial stop:
- below SMA50 - 1.5 ATR

Take partial:
- at 3R or after 15% move, whichever comes first

Trail:
- use SMA50 for normal trend
- use SMA20/EMA21 for aggressive trend

Add-on:
- after constructive pullback to EMA20/50
- only if RS remains positive
- only if price remains above prior add-on entry

Exit:
- close below SMA50 by 1 ATR
- SMA50 slope turns negative
- RS versus SPY negative for 30 bars
- market regime turns bearish
```

---

## L4 Stage-2 Breakout

### Problem

The current stop at base midpoint is often too loose and may distort R-multiples.

### Required Refactor

Use dynamic stop selection:

```ts
const stopOptions = {
  aggressive: breakoutPivot - 0.5 * ATR,
  balanced: breakoutWeekLow - 0.5 * ATR,
  conservative: lowerThirdOfBase,
  investor: baseMidpoint,
};
```

Selection logic:

```ts
if (strategyHorizon === "swing") use balanced;
if (strategyHorizon === "position") use conservative;
if (strategyHorizon === "investor") use investor;
```

Add breakout quality scoring:

```text
base tightness
relative volume
close location
distance above pivot
overhead supply
market regime
sector leadership
```

---

# Tier 2 — Improve Live Management

## S1 VWAP Reclaim

Add:

```text
first reclaim of day = higher quality
late reclaim = lower quality
minimum reclaim distance above VWAP
two closes below VWAP = exit_now
one close below VWAP = thesis_at_risk
```

Suggested state logic:

```ts
if (closeBelowVWAPOnce) state = "thesis_at_risk";
if (twoConsecutiveClosesBelowVWAP) state = "exit_now";
if (priceHoldsVWAPAndMovesToward1Sigma) state = "active_valid";
```

Micro-fakeout protection:

```ts
if ((close - vwap) < 0.1 * atr5m) {
  capScoreAt(74);
  warning = "Reclaim distance is small; higher fakeout risk.";
}
```

---

## S2 Opening Range Breakout

Add failed-follow-through logic:

```ts
if (barsSinceBreakout <= 3 && close < openingRangeHigh) {
  state = "thesis_at_risk";
}

if (twoClosesBelowOpeningRangeHigh) {
  state = "exit_now";
}
```

Add breakout quality logic:

```text
If close barely above OR high, reduce confidence.
If breakout bar is too extended, mark as chasing.
If next 2–3 bars fail to hold OR high, downgrade.
```

Consider variants:

```text
Conservative ORB = enter on 5m close above range
Aggressive ORB = enter on intrabar break and hold
```

---

## S3 High Relative Volume Momentum

Add structure/context filters:

```text
above VWAP
not directly under prior-day high resistance
not after third/fourth extension candle
not into major overhead supply
```

Add management:

```text
If price loses VWAP after trigger, exit.
If MACD histogram turns negative within 3 bars, exit.
If trigger bar was very extended, use trigger midpoint as soft risk line.
```

Suggested logic:

```ts
if (triggerBarRange > 1.8 * atr5m) {
  softStop = triggerBarMidpoint;
  hardStop = triggerBarLow - 0.15 * atr5m;
}
```

---

## S4 Bull Flag Continuation 5m

Add anti-chase logic:

```ts
if (entry > flagHigh + 0.35 * atr5m) {
  state = "late";
  capScoreAt(74);
}

if (entry > flagHigh + 0.75 * atr5m) {
  state = "avoid";
  capScoreAt(59);
}
```

Improve target hierarchy:

```text
target1 = nearest prior swing high / liquidity level if available
target2 = measured move
```

---

## S6 Demand Zone Reaction 5m

Add zone quality scoring:

```text
freshness
touch count
departure strength
time spent in base
volume on departure
depth of retest
market alignment
```

Touch decay:

```ts
if (zoneTouchCount >= 3) capScoreAt(69);
if (zoneTouchCount >= 4) markAsAvoid();
```

Distinguish:

```text
deep valid retest
zone midpoint hold
zone low sweep and reclaim
zone failure
```

---

# Tier 3 — Improve Medium-Horizon Strategies

## M1 EMA Trend Continuation

Increase or refine hold logic.

Suggested:

```text
maxHold = 10 trading days
or exit earlier if:
- close below EMA20
- no progress after 5 days
- failure under prior swing high
```

Management state:

```ts
if (daysSinceEntry >= 5 && maxFavorableExcursion < 1R) {
  state = "tighten_stop";
  suggestedAction = "active_tighten_stop";
}
```

---

## M2 Volatility Contraction Breakout

Add market volatility filter:

```text
Avoid or downgrade if:
- VIX rising sharply
- SPY below 20 EMA
- QQQ below 20 EMA
- market breadth weak
```

Breakout quality rules:

```text
close must finish in top 30% of range
relative volume > 1.5
distance above breakout level not more than 1 ATR
no major resistance within 1R
```

Target hierarchy:

```text
target1 = nearest resistance/supply
target2 = 2R or measured expansion
```

---

## M3 RSI Reset

Add confirmation:

```text
RSI reset should occur on declining volume
price should remain above SMA50
RSI should turn up with price reclaiming prior high
market should be supportive
```

Live management:

```ts
if (rsi remains between 38 and 52 for more than 10 bars) {
  state = "thesis_at_risk";
  suggestedAction = "active_tighten_stop";
}
```

---

## M4 Daily Bull Flag

Add overhead supply detection:

```text
Reject or downgrade if breakout triggers directly into:
- prior major high
- 6-month resistance
- large gap-fill level
- declining 200 SMA
```

Target hierarchy:

```text
target1 = prior high / nearby resistance
target2 = measured move 0.8x pole
target3 = measured move 1.3x pole
```

Anti-chase:

```ts
if (entry > flagHigh + 0.75 * atrDaily) capScoreAt(69);
```

---

## M6 Daily Demand Zone

Increase max hold:

```text
maxHold = 15–20 trading days
```

No-progress exit:

```ts
if (daysSinceEntry >= 7 && maxFavorableExcursion < 1R) {
  state = "tighten_stop";
  suggestedAction = "active_tighten_stop";
}
```

Target hierarchy:

```text
nearest opposing resistance
prior swing high
2R fallback
measured move
```

---

# Tier 4 — Improve Long-Horizon Strategies

## L2 Relative Strength Pullback

Improve target hierarchy:

```text
target1 = recent pivot high
target2 = prior 3-month high
target3 = prior 6-month high or 3.5R
```

Failed reclaim rule:

```ts
if (entryTriggeredAfterSMA50Reclaim && closeBackBelowSMA50Within3Bars) {
  state = "exit_now";
  suggestedAction = "exit";
}
```

Relative strength decay:

```ts
if (rsTrendTurnsNegativeFor10Days) state = "thesis_at_risk";
if (rsExcessNegativeFor30Days) state = "invalidated";
```

---

## L3 Major Support Retest

Add failed-bounce logic:

```text
If price tests SMA200 but cannot reclaim SMA20 or SMA50 within 10 trading days, downgrade.
```

Suggested states:

```ts
if (closeAboveSMA200 && closeBelowSMA50) state = "watchlist";
if (reclaimsSMA50) state = "active_valid";
if (closesBelowSMA200ByATR) state = "invalidated";
```

---

## L6 Weekly Demand Zone

Increase max hold:

```text
maxHold = 60–90 trading days
```

Staged management:

```text
first 10 days: must hold zone
first 20 days: should reclaim short-term moving averages
after 30 days: trail using SMA50 or structure
```

Target hierarchy:

```text
target1 = nearest major resistance
target2 = prior 6-month high
target3 = measured move
```

---

# Universal Scoring Model Upgrade

Replace or supplement existing confidence scoring with this model.

```ts
interface ScoreBreakdown {
  setupQuality: number;        // 0-25
  marketAlignment: number;     // 0-15
  relativeStrength: number;    // 0-15
  volumeConfirmation: number;  // 0-10
  entryQuality: number;        // 0-15
  riskRewardQuality: number;   // 0-15
  managementClarity: number;   // 0-5
}
```

Total = 100.

The score should measure trade quality, not just pattern existence.

---

# Universal Confidence Caps

Apply these across all strategies.

```ts
if (!marketAligned) capScoreAt(74);
if (marketBearish && longStrategy) capScoreAt(59);
if (riskRewardToTarget1 < 1.5) capScoreAt(69);
if (riskRewardToTarget1 < 1.2) markAsAvoid();
if (entryQuality === "chasing") capScoreAt(59);
if (volumeConfirmationFails) capScoreAt(69);
if (averageDollarVolumeTooLow) capScoreAt(59);
if (spreadTooWide) capScoreAt(59);
if (earningsWithinNextNDays) capScoreAt(69);
if (setupTriggeredIntoResistanceWithin1R) capScoreAt(69);
```

Every cap should return a user-facing explanation.

---

# UI Requirements

Update strategy cards to show:

- Strategy name
- Setup quality
- Trade quality
- Final confidence score
- Suggested action
- Trade state
- Entry price
- Stop loss
- Target 1
- Target 2
- Target R multiples
- Risk/reward
- Entry quality
- Invalidation rules
- Management guidance
- Warnings
- Explanation

## Required UX Messaging Examples

```text
Actionable Entry
The setup has triggered and risk/reward is acceptable.
```

```text
Wait for Trigger
The setup is constructive, but price has not confirmed entry yet.
```

```text
Late — Do Not Chase
The setup is valid, but current price is extended beyond the preferred entry zone.
```

```text
Avoid
The setup triggered into nearby resistance and offers less than 1.2R to the first target.
```

```text
Thesis at Risk
Price has weakened against the setup thesis, but the hard stop has not triggered yet.
```

---

# Backtesting Requirements

Every strategy should eventually support a standardized backtest result.

## Required Metrics

```ts
interface StrategyBacktestResult {
  strategyId: string;
  symbolUniverse: string;
  startDate: string;
  endDate: string;
  trades: BacktestTrade[];
  triggerCount: number;
  winRate: number;
  averageR: number;
  medianR: number;
  profitFactor: number;
  maxDrawdown: number;
  averageHoldDays: number;
  falseBreakoutRate?: number;
  lateEntryPerformance?: number;
  bullishRegimePerformance?: RegimePerformance;
  neutralRegimePerformance?: RegimePerformance;
  bearishRegimePerformance?: RegimePerformance;
}
```

## Required Backtest Principles

- Avoid lookahead bias.
- Use only data available at the signal date.
- Model entry, stop, target, and management rules mechanically.
- Track performance by market regime.
- Track performance before and after confidence caps.
- Track whether late-entry penalties improve results.

## Suggested Regime Testing

Evaluate each strategy separately in:

```text
bullish market
neutral market
bearish market
high-volatility market
low-volatility market
```

---

# Reliability Grade

Add a reliability grade to every strategy.

```ts
type StrategyReliabilityGrade =
  | "unverified"
  | "logic_validated"
  | "backtested"
  | "walk_forward_validated"
  | "live_paper_validated";
```

## Meaning

```text
unverified = strategy exists but has not been tested
logic_validated = strategy has unit tests and deterministic rules
backtested = historical backtest exists
walk_forward_validated = out-of-sample validation exists
live_paper_validated = paper trading results are tracked
```

The UI should not overstate confidence for unverified strategies.

---

# Walk-Forward Validation

Do not optimize strategy rules on the full dataset.

Suggested validation:

```text
train: 2018–2021
validate: 2022
test: 2023–2025
walk-forward: rolling 12-month windows
```

Track:

```text
Does this strategy still work out-of-sample?
Which parameters are stable?
Which filters overfit?
Which confidence caps improve results?
```

---

# Recommended Implementation Order

## Sprint 1 — Foundation Refactor

Implement:

```text
TradeState
SuggestedAction
TargetType
EntryQuality
ConfidenceCaps
SetupQuality vs TradeQuality
Universal risk/reward gates
Late-entry detection
```

Expected result:

Every strategy becomes easier to interpret without changing all individual strategy logic immediately.

---

## Sprint 2 — Fix Weakest Trade Plans

Refactor:

1. S5 Prior-Day-Level Reaction
2. L1 Long-Term Trend Alignment
3. L4 Stage-2 Breakout

Expected result:

The biggest plan-quality issues are removed.

---

## Sprint 3 — Add Live Management

Add hard-coded live management states for:

1. S1 VWAP Reclaim
2. S2 Opening Range Breakout
3. M1 EMA Trend Continuation
4. L2 Relative Strength Pullback
5. M6 Daily Demand Zone

Expected result:

The app starts guiding users after entry, not just before entry.

---

## Sprint 4 — Backtesting and Reliability Grades

Add:

```text
strategy backtest summary
regime-specific performance
out-of-sample flag
paper-trading tracker
strategy reliability grade
```

Expected result:

The app becomes more credible and testable.

---

# Strategy Ranking

## Most Promising / Keep and Invest

1. M1 EMA Trend Continuation
2. L2 Relative Strength Pullback
3. M2 Volatility Contraction Breakout
4. M4 Daily Bull Flag
5. S1 VWAP Reclaim
6. S6 / M6 Demand Zone Reaction

## Good but Needs More Guardrails

7. S2 Opening Range Breakout
8. S4 Bull Flag 5m
9. L3 Major Support Retest
10. L6 Weekly Demand Zone

## Needs Refactor Before Trusting Heavily

11. S5 Prior-Day-Level Reaction
12. L1 Long-Term Trend Alignment
13. L4 Stage-2 Breakout
14. S3 High Relative Volume Momentum

---

# Final Instruction to Codex

Review the current codebase and produce an implementation plan before making broad changes.

First, inspect:

```text
apps/api/app/services/strategies/
apps/api/app/services/strategies/__init__.py
any existing strategy result types
any existing scoring utilities
any existing backtest utilities
any existing UI components that render strategy cards
```

Then produce:

1. Current architecture summary
2. Proposed type/interface changes
3. Strategy engine refactor plan
4. UI changes needed
5. Backtest changes needed
6. Testing plan
7. Ordered implementation steps
8. Risks and assumptions

After the plan, implement Sprint 1 first unless the codebase indicates a safer smaller first step.

Prioritize reliability, explainability, and risk control over generating more signals.
