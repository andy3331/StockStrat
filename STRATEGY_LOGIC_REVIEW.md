# Strategy Logic Review

This document reflects the strategy logic currently implemented in code under
`apps/api/app/services/strategies/`.

Purpose:
- make each strategy's trigger, entry, stop, targets, and invalidation explicit
- highlight where the implementation is likely sound vs questionable
- identify where "entry / exit / risk" definitions should be improved

Notes:
- This is a logic review, not a performance review.
- Only strategies currently registered in `apps/api/app/services/strategies/__init__.py`
  are treated as live.
- `M5 Earnings Beat Continuation` and `L5 Sector Rotation Leader` are still deferred
  and are not currently active.

## Cross-Strategy Observations

### Good patterns already present
- Most strategies define explicit entry, stop, target1, target2, and a max-hold.
- Most long strategies use a broader market or trend filter before allowing entries.
- Most short-horizon strategies include volume confirmation and anti-extension checks.

### Common weaknesses
- Many strategies use static target formulas that do not always align with the
  underlying setup structure.
- A number of invalidation rules are phrased well for UI, but are not yet enforced
  as fully modeled live-management exits.
- Some targets are opportunistic rather than mechanically consistent:
  `max(prior high, entry + 2R)` can produce a target much farther away than the
  actual setup likely supports.
- Several strategies depend on "close above level" style triggers, which is fine
  for scanning, but can be late for live execution unless paired with active
  monitoring guidance.

### Priority framework improvements
1. Separate:
   - trigger logic
   - trade plan logic
   - thesis invalidation logic
   - hard stop logic
2. Normalize target construction:
   - either structure-based
   - or true-R multiple based
   - but do not mix them casually without labeling why
3. Add explicit management states for each strategy:
   - `fresh_trigger`
   - `active_but_not_addable`
   - `thesis_at_risk`
   - `invalidated`
   - `take_profit_zone`
4. Add strategy-specific "exit early" rules that are softer than stop-loss:
   - failed follow-through
   - loss of reclaimed level
   - momentum collapse
   - structure break

## Short-Horizon Strategies

### S1 VWAP Reclaim
- File: `apps/api/app/services/strategies/s1_vwap_reclaim.py`
- Trigger:
  - at least 4 of the prior 5 session bars closed below VWAP
  - current bar closes above VWAP and above its open
  - relative volume > 1.5
  - reclaim is not more than 0.5 sigma above VWAP
  - daily bias not bearish
- Entry:
  - reclaim bar close
- Stop:
  - `min(reclaim low, VWAP) - 0.25 * ATR_5m`
- Targets:
  - target1 = closer of `VWAP + 1 sigma` or `entry + 2R`
  - target2 = `VWAP + 2 sigma` or at least `entry + 3R`
- Invalidation:
  - close below VWAP
  - two consecutive closes below VWAP
  - three bars below reclaim low
  - 24-bar time stop
- Assessment:
  - strong and coherent intraday logic
  - one of the better-defined entry frameworks in the app
- Improvement ideas:
  - distinguish "first reclaim of day" from later reclaims
  - require a minimum reclaim distance back above VWAP to avoid micro-fakeouts
  - promote "two closes back below VWAP" into live management state, not just a text rule

### S2 Opening Range Breakout
- File: `apps/api/app/services/strategies/s2_opening_range_breakout.py`
- Trigger:
  - 30-minute opening range from first 6 5m bars
  - current bar closes above OR high
  - prior bar had not already closed above OR high
  - relative volume > 1.5
  - breakout bar not climactic (> 1.5x ATR rejected)
  - pre-breakout volatility <= 0.6x prior session intraday ATR
- Entry:
  - breakout bar close
- Stop:
  - OR midpoint
- Targets:
  - target1 = true `entry + 2R`
  - target2 = max(prior-day high, `entry + 3R`)
- Invalidation:
  - close below OR midpoint stop
  - close back below OR high
  - break below OR low
  - 18-bar time stop
- Assessment:
  - much better after the recent cleanup
  - scheduler cadence now matches strategy timing
- Improvement ideas:
  - consider tracking "breakout quality" by how far above OR high the close finished
  - add a failed-follow-through exit:
    if next 2-3 bars cannot hold OR high, downgrade or exit
  - consider separate variants:
    - conservative ORB close breakout
    - aggressive intrabar ORB

### S3 High Relative Volume Momentum
- File: `apps/api/app/services/strategies/s3_high_rel_volume_momentum.py`
- Trigger:
  - relative volume > 2.0
  - close in top 25% of bar
  - MACD histogram positive and rising vs 3 bars ago
  - bar range between 0.8x and 2.5x ATR
  - last 3 bars not all green
- Entry:
  - trigger bar close
- Stop:
  - trigger bar low - 0.15 * ATR_5m
- Targets:
  - target1 = 1.5R
  - target2 = 2.5R
- Invalidation:
  - lose trigger bar low
  - MACD histogram turns negative within 3 bars
  - 12-bar time stop
- Assessment:
  - sensible for fast momentum bursts
  - strongest weakness is lack of structure-awareness beyond the trigger bar
- Improvement ideas:
  - add "news / gap context" filter if data becomes available
  - use intraday VWAP hold after trigger as a live-management filter
  - if entry is a closing breakout, consider stop under trigger midpoint for very extended bars

### S4 Bull Flag Continuation 5m
- File: `apps/api/app/services/strategies/s4_bull_flag_5m.py`
- Trigger:
  - recent pole >= 1.5x ATR in <= 6 bars
  - majority green in pole
  - 3-10 flag bars
  - flag range <= 40% of pole
  - flag slope flat/down
  - current close above flag high on rel vol > 1.3
- Entry:
  - trigger bar close
- Stop:
  - below lower of flag low and pole 50% retrace
- Targets:
  - target1 = pole * 0.8
  - target2 = pole * 1.5
- Invalidation:
  - close below flag low
  - lose pole 50% retrace
  - 18-bar time stop
- Assessment:
  - solid structure logic
  - entry is reasonable, stop is coherent
- Improvement ideas:
  - add rule that trigger bar should not be too far above flag high
  - consider target1 at nearby liquidity/swing level when available
  - add "flag too short / too loose" management warning after trigger

### S5 Prior-Day-Level Reaction
- File: `apps/api/app/services/strategies/s5_prior_day_level.py`
- Trigger:
  - daily trend up
  - current bar tests prior-day low within 0.2 ATR_daily
  - close back above PDL
  - relative volume > 1.2
  - only between 10:00 and 15:30 ET
- Entry:
  - reclaim bar close
- Stop:
  - `PDL - 0.2 * ATR_daily`
- Targets:
  - target1 = VWAP if above, else day open, else 1.5R fallback
  - target2 = prior-day high if above target1, else mirrored extension
- Invalidation:
  - close back below PDL
  - break stop
  - 30-bar time stop
- Assessment:
  - the trigger logic is understandable
  - target logic is inconsistent and somewhat ad hoc
- Improvement ideas:
  - choose one target framework:
    - mean-reversion to VWAP/open
    - or full range rotation toward PDH
  - add distinction between:
    - first test of PDL
    - repeated grind around PDL
  - consider tighter rejection criteria, such as reclaim candle closing in top quartile

### S6 Demand Zone Reaction 5m
- File: `apps/api/app/services/strategies/s6_demand_zone_5m.py`
- Trigger:
  - detect a fresh demand zone from ERC + NRC base logic
  - latest 1-3 bars touched zone
  - latest close back above zone high
  - relative volume > 1.2
  - daily trend non-bearish
- Entry:
  - reaction bar close
- Stop:
  - zone low - 0.5 ATR_5m
- Targets:
  - target1 = prior swing high or 1.5R minimum
  - target2 = departure-based measured move
- Invalidation:
  - close below zone low
  - two bars below zone high
  - 24-bar time stop
- Assessment:
  - conceptually strong
  - one of the better "thesis-driven" strategies
- Improvement ideas:
  - demand zone freshness should probably decay harder after multiple touches
  - target1 should probably prefer nearest opposing supply / swing high consistently
  - explicitly model "deep touch inside zone but still valid" vs "zone failure"

## Medium-Horizon Strategies

### M1 EMA Trend Continuation
- File: `apps/api/app/services/strategies/m1_ema_trend_continuation.py`
- Trigger:
  - close > EMA20 > EMA50 > SMA200
  - ADX > 20
  - pullback to EMA20 in last 1-4 bars, but all pullback closes held above EMA20
  - current close above prior day's high
- Entry:
  - latest close
- Stop:
  - lower of `pullback low - 0.5 ATR` or `EMA20 - 1 ATR`
- Targets:
  - target1 = prior 30-bar swing high or 2R
  - target2 = 3R
- Invalidation:
  - close below EMA20
  - EMA20 loses upward slope
  - 5-day time stop
- Assessment:
  - very coherent swing continuation logic
  - one of the cleaner medium-term strategies
- Improvement ideas:
  - five-day max hold may be too short for some names unless this is meant to be strict swing-only
  - add management state when price stalls under prior swing high after trigger

### M2 Volatility Contraction Breakout
- File: `apps/api/app/services/strategies/m2_volatility_contraction.py`
- Trigger:
  - last 7 ATR readings below 30-day median
  - current bar is NR7
  - BB width near 6-month low
  - close above prior 7-bar high
  - relative volume > 1.5
- Entry:
  - latest close
- Stop:
  - lower of `7-bar low - 0.25 ATR` or lower Bollinger band
- Targets:
  - target1 = prior 30-day high or 2R
  - target2 = 3.5R
- Invalidation:
  - close back inside 7-bar range
  - break below 7-bar low
  - 10-day time stop
- Assessment:
  - good compression breakout framework
  - stop and invalidation are reasonably aligned
- Improvement ideas:
  - target1 should probably be the next true supply / resistance zone, not necessarily prior 30-day high if already exceeded
  - consider broad-market volatility filter because these setups fail more in unstable indices

### M3 RSI Reset
- File: `apps/api/app/services/strategies/m3_rsi_reset.py`
- Trigger:
  - close > SMA50 > SMA200
  - RSI reset into 38-52 zone 3-8 bars ago
  - all reset closes held above SMA50
  - RSI turned up today and close > prior high
- Entry:
  - latest close
- Stop:
  - reset-zone low - 0.5 ATR
- Targets:
  - target1 = prior swing high or 2R
  - target2 = 3R
- Invalidation:
  - RSI stuck in reset zone > 10 bars
  - close below SMA50
  - 8-day time stop
- Assessment:
  - solid trend-resumption concept
  - stop logic is sensible
- Improvement ideas:
  - "RSI in reset zone >10 bars" is not currently a very direct live-management signal
  - could benefit from confirming that the reset happened on declining volume and improving breadth

### M4 Daily Bull Flag
- File: `apps/api/app/services/strategies/m4_daily_bull_flag.py`
- Trigger:
  - multi-day pole >= 8% and >= 2 ATR
  - 3-10 day flag <= 35% of pole
  - flag slope flat/slightly down
  - close above flag high on rel vol > 1.3
- Entry:
  - trigger close
- Stop:
  - below lower of flag low and pole 38.2% retrace
- Targets:
  - target1 = pole * 0.8
  - target2 = pole * 1.3
- Invalidation:
  - close below flag low
  - lose pole 38.2% retrace
  - 15-day time stop
- Assessment:
  - probably one of the better positional pattern definitions
- Improvement ideas:
  - consider structure-based partials at prior highs rather than only measured move
  - add rule to reject breakouts that trigger directly into higher-timeframe overhead supply

### M6 Daily Demand Zone
- File: `apps/api/app/services/strategies/m6_daily_demand_zone.py`
- Trigger:
  - fresh demand zone found over last 120 daily bars
  - last 1-3 bars touched zone
  - close above zone high
  - relative volume > 1.2
  - 50 SMA slope not negative
- Entry:
  - latest close
- Stop:
  - zone low - 0.5 ATR_daily
- Targets:
  - target1 = prior 30-day high or 2R
  - target2 = departure-based measured move
- Invalidation:
  - close below zone low
  - two daily closes back inside zone
  - 10-day time stop
- Assessment:
  - coherent and readable
  - one of the better structure-based swing entries
- Improvement ideas:
  - ten-day max hold may be too short for some daily demand-zone bounces
  - target logic should consistently prefer nearest opposing resistance first

## Long-Horizon Strategies

### L1 Long-Term Trend Alignment
- File: `apps/api/app/services/strategies/l1_long_term_trend_alignment.py`
- Trigger:
  - close > SMA50 > SMA200
  - both key SMA slopes positive
  - 6-month return beats SPY
  - close above prior 20-day midpoint and prior 5-day high
- Entry:
  - latest close
- Stop:
  - `SMA50 - 1.5 ATR`
- Targets:
  - target1 = 3R
  - target2 = synthetic high target used as placeholder for trailing exit
- Invalidation:
  - close below 50 SMA by 1 ATR
  - RS negative vs SPY for 30+ bars
  - 60-day time stop
- Assessment:
  - excellent as a ranking / selection strategy
  - weaker as an actual trade-plan strategy because exits are only loosely tied to the thesis
- Improvement ideas:
  - convert this into a true "trend campaign" strategy with:
    - initial stop
    - add-on rules
    - trailing stop rules
    - partial profit plan
  - current target2 is a placeholder and should be treated as such

### L2 Relative Strength Pullback
- File: `apps/api/app/services/strategies/l2_relative_strength_pullback.py`
- Trigger:
  - strong 6-month RS vs benchmark
  - pullback to SMA50 in last 1-6 sessions
  - closes stayed above SMA50
  - latest close > prior high and > SMA50
  - SPY above SMA200
- Entry:
  - latest close
- Stop:
  - pullback low - 0.5 ATR
- Targets:
  - target1 = prior 6-month high or 2R
  - target2 = 3.5R
- Invalidation:
  - daily close below SMA50
  - RS excess turns negative vs SPY for 30+ bars
  - 30-day time stop
- Assessment:
  - very plausible long swing strategy
- Improvement ideas:
  - prior 6-month high can be too ambitious if the setup is still mid-base
  - consider using recent pivot high first, then 6-month high
  - add rule for failed reclaim of 50 SMA after trigger

### L3 Major Support Retest
- File: `apps/api/app/services/strategies/l3_major_support_retest.py`
- Trigger:
  - 60+ sessions above SMA200
  - SMA200 slope non-negative
  - last 1-5 bars tested SMA200 within 0.5 ATR but closed above
  - current close above prior 3-bar midpoint on rel vol > 1.2
- Entry:
  - latest close
- Stop:
  - `SMA200 - 1 ATR`
- Targets:
  - target1 = prior 3-month high or 2R
  - target2 = 3R
- Invalidation:
  - close below SMA200 by 1 ATR
  - 200 SMA slope turns down
  - 45-day time stop
- Assessment:
  - strong thesis-based long-term setup
  - stop is sensible
- Improvement ideas:
  - add explicit "failed bounce" management rule:
    if price cannot reclaim 20/50-day moving averages after the test, thesis weakens
  - consider scaling in near support rather than always using close of reversal bar

### L4 Stage-2 Breakout
- File: `apps/api/app/services/strategies/l4_stage_2_breakout.py`
- Trigger:
  - 30+ session base with width < 18%
  - 150-day SMA flat/up
  - close above prior 30-session high
  - relative volume > 1.5
  - close above 150-day SMA
- Entry:
  - latest close
- Stop:
  - base midpoint
- Targets:
  - target1 = base width * 1
  - target2 = base width * 2
- Invalidation:
  - close below base midpoint
  - 150 SMA turns down
  - 90-day time stop
- Assessment:
  - good selection logic
  - stop at base midpoint is pretty loose and may not fit all breakout types
- Improvement ideas:
  - often stage-2 breakout stops are better at:
    - below breakout pivot
    - below breakout week's low
    - or below lower third of the base
  - midpoint stop can distort R-multiples and position sizing

### L6 Weekly Demand Zone
- File: `apps/api/app/services/strategies/l6_weekly_demand_zone.py`
- Trigger:
  - weekly-grade demand zone from daily data over ~1 year
  - departure >= 2 ATR
  - recent touch
  - close above zone high
  - relative volume > 1.3
  - close above SMA200 with positive slope
- Entry:
  - latest close
- Stop:
  - zone low - 0.75 ATR
- Targets:
  - target1 = prior 6-month high or 2R
  - target2 = 1.5x departure measured move
- Invalidation:
  - close below zone low
  - two closes back inside zone
  - 40-day time stop
- Assessment:
  - conceptually strong
  - closer to a true institutional accumulation setup than most others
- Improvement ideas:
  - because it is "weekly-grade," 40 trading days may still be too short
  - target logic should prioritize major overhead resistance before generic measured move

## Deferred / Stubbed Strategies

These are not currently active in the registry:
- `M5 Earnings Beat Continuation`
- `L5 Sector Rotation Leader`

They should not be reviewed as live until implemented and registered.

## Recommended Next Refactor Pass

### Tier 1: Fix the biggest trade-plan mismatches
- `S5 Prior-Day-Level Reaction`
  - normalize target framework
- `L1 Long-Term Trend Alignment`
  - replace placeholder trailing-target behavior with real campaign rules
- `L4 Stage-2 Breakout`
  - rethink base-mid stop placement

### Tier 2: Improve invalidation and live management
- add per-strategy soft invalidation logic to produce:
  - `review`
  - `trim`
  - `tighten_stop`
  - `exit`
- map those from actual conditions, not generic text

### Tier 3: Normalize exits
- For every strategy, define:
  - hard stop
  - thesis invalidation
  - first profit objective
  - runner logic
  - max-hold rule

### Tier 4: Add tests
- Every strategy should eventually get:
  - positive trigger test
  - near-miss negative test
  - target/stop consistency test
  - invalidation/management test
