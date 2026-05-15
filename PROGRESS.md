# StockStrat Rebuild — Progress Tracker

This file is the **single source of truth** for resuming work across sessions. Update it whenever a task moves states. Read it first when picking up.

Last updated: 2026-05-06 (session 4 — frontend redesign + new field surfacing; 59 tests green)

---

## Decisions taken (defaults; user can override)

| # | Decision | Choice | Rationale |
|---|----------|--------|-----------|
| 1 | Universe size | 10 mega-caps for now; abstracted seeding for S&P 500 later | Keeps Alpaca rate-limit and dev cycle small |
| 2 | Data provider | Alpaca only; second provider deferred | M5 (PEAD), L5 (sector rotation), VIX regime stubbed/disabled until extended provider added |
| 3 | Learning model | Single-version + `weights_version` column | Champion/challenger added later (Phase 5b); schema forward-compatible |
| 4 | Short-side strategies | Skipped; long-only | Will mirror long → short after foundation is solid |
| 5 | Position sizing | Included | Low cost, high practical value |
| 6 | Supply/Demand | One per horizon (S6, M6, L6) | Sam Seiden DBR/RBR framework with 7-point quality score |

---

## Phase status

| Phase | Status | Notes |
|-------|--------|-------|
| P1 — Foundation fixes | ✅ | Bar-walker + per-session VWAP + scan_batch_id + scheduler |
| P2 — Strategy framework contract | ✅ | ScanContext / StrategyResult / central feature pipeline / scoring |
| P3 — 16 V2 strategies + 2 stubs | ✅ | All 16 register, 6 short / 5 medium / 5 long |
| P4 — Real calibration | ✅ | Real buckets, isotonic, Brier, scanner hook |
| P5 — Closed-loop learning | ✅ | Logistic regression + EWMA blend + auto-disable |
| P6 — Regime + execution + walk-forward | ✅ | Slippage model, next-bar entry, walk-forward windows |
| P7 — Hygiene | ✅ | datetime UTC, lifespan, CORS, mock determinism, vectorized backtest |

Status: **MVP rebuild complete.** Ready for real-data validation.

---

## Phase 1 — Foundation fixes (complete)

| ID | Task | Status | Notes |
|----|------|--------|-------|
| 1.1 | Stop deleting signals on rescan; promote `scan_batch_id` to indexed column | ✅ | Upsert by (symbol_id, strategy_id, scan_batch_id); migration 0002 |
| 1.2 | Per-session VWAP + 1σ/2σ bands | ✅ | Resets at 09:30 ET; tests cover session reset + band widening |
| 1.3 | Sequencing fix in outcomes + backtest (bar-walker) | ✅ | Module `outcome_walker.py` + 10 unit tests |
| 1.4 | Time-bound signal lifetimes (max_hold_bars) | ✅ | parameters_json field + walker enforcement |
| 1.5 | Seed ↔ registry alignment | ✅ | startup assert; missing strategies replaced by P3 |
| 1.6 | Real-data hard gate (refuse scan/backtest on mock) | ✅ | `ALLOW_MOCK_RESULTS=true` env override |
| 1.7 | Multi-timeframe data fetch | ✅ | Folded into P2.5 ScanContext |
| 1.8 | Move learning + outcomes to scheduler | ✅ | APScheduler in-process; lifespan-managed; mock-aware |

## Phase 2 — Strategy framework contract (complete)

| ID | Task | Status | Notes |
|----|------|--------|-------|
| 2.1 | ScanContext / StrategyResult / MarketRegime types | ✅ | `app/services/strategy_types.py` |
| 2.2 | Centralized feature pipeline | ✅ | `app/services/features.py` — 18 unit tests |
| 2.3 | Score assembly with calibration hook | ✅ | `app/services/scoring.py` rewritten |
| 2.4 | SignalFeature schema extension | ✅ | metric_*, regime_*, suggested_position_size_pct + migration 0003 |
| 2.5 | Scanner refactor | ✅ | Multi-tf fetch + ScanContext + LegacyStrategyAdapter |
| 2.6 | Strategy test harness | ✅ | `tests/strategies/conftest.py` — fixture builders |

## Phase 3 — Strategies (16 V2 + 2 stubs)

### Short (5m primary)
| ID | Strategy | Status | Module |
|----|----------|--------|--------|
| S1 | VWAP Reclaim w/ band confirmation | ✅ | `s1_vwap_reclaim.py` (4 tests) |
| S2 | Opening Range Breakout (ORB-30) | ✅ | `s2_opening_range_breakout.py` |
| S3 | High Relative Volume Momentum | ✅ | `s3_high_rel_volume_momentum.py` |
| S4 | Bull Flag Continuation 5m | ✅ | `s4_bull_flag_5m.py` |
| S5 | Prior-Day-Level Reaction | ✅ | `s5_prior_day_level.py` |
| S6 | Demand Zone Reaction 5m (supply/demand) | ✅ | `s6_demand_zone_5m.py` (Sam Seiden DBR/RBR) |

### Medium (1d primary, 15m timing)
| ID | Strategy | Status | Module |
|----|----------|--------|--------|
| M1 | EMA Trend Continuation (Pullback to 20 EMA) | ✅ | `m1_ema_trend_continuation.py` |
| M2 | Volatility Contraction Breakout | ✅ | `m2_volatility_contraction.py` |
| M3 | RSI Reset in Uptrend | ✅ | `m3_rsi_reset.py` |
| M4 | Daily Bull Flag | ✅ | `m4_daily_bull_flag.py` |
| M5 | Earnings Beat Continuation (PEAD) | ⛔ STUB | `m5_earnings_beat_continuation.py` — needs earnings provider |
| M6 | Daily Demand Zone Bounce | ✅ | `m6_daily_demand_zone.py` |

### Long (1d primary)
| ID | Strategy | Status | Module |
|----|----------|--------|--------|
| L1 | Long-Term Trend Alignment (50/200 + RS) | ✅ | `l1_long_term_trend_alignment.py` |
| L2 | Relative Strength Pullback (50 SMA) | ✅ | `l2_relative_strength_pullback.py` |
| L3 | Major Support Retest (200 SMA) | ✅ | `l3_major_support_retest.py` |
| L4 | Stage-2 Breakout (Weinstein) | ✅ | `l4_stage_2_breakout.py` |
| L5 | Sector Rotation Leader | ⛔ STUB | `l5_sector_rotation_leader.py` — needs sector ETF data |
| L6 | Weekly Demand Zone | ✅ | `l6_weekly_demand_zone.py` |

## Phase 4 — Calibration (complete)

| ID | Task | Status | Notes |
|----|------|--------|-------|
| 4.1 | Real bucket accuracy | ✅ | `app/services/calibration.py` |
| 4.2 | Brier score + reliability diagram | ✅ | (same module) |
| 4.3 | Isotonic regression mapping raw → calibrated | ✅ | Pool-Adjacent-Violators implementation |
| 4.4 | Sample-size gating (`is_calibrated` flag) | ✅ | `apply_calibration` only fires when valid |
| 4.5 | StrategyCalibration table + scanner hook | ✅ | Migration 0005 + nightly fit job |

## Phase 5 — Closed-loop learning (complete)

| ID | Task | Status | Notes |
|----|------|--------|-------|
| 5.1 | Persist all metric features | ✅ | Done in P2.4 |
| 5.2 | Per-strategy logistic regression + EWMA blend | ✅ | `app/services/weight_learner.py` (in-house GD logistic, 6 tests) |
| 5.3 | Auto-disable on persistent underperformance | ✅ | 50-trade rolling < 40% → disabled with reason |
| 5.4 | Champion/challenger | ⏭ DEFERRED | weights_version field present; full A/B in Phase 5b |
| 5.5 | Health dashboard | ✅ | `summarize_strategy_health` exposes calibration payload |

## Phase 6 — Regime + execution (complete)

| ID | Task | Status | Notes |
|----|------|--------|-------|
| 6.1 | MarketRegime calculator | ✅ | `app/services/regime.py` (SPY trend + vol + breadth; VIX deferred) |
| 6.2 | Earnings/event blackout | ⏭ DEFERRED | Pending earnings provider |
| 6.3 | Realistic execution model | ✅ | `app/services/execution_model.py`; backtest uses next-bar open + slippage |
| 6.4 | Walk-forward validation | ✅ | Rolling train/test windows in backtest output |
| 6.5 | Stale data hard gate | ✅ | Done in P2.5 scanner |
| 6.6 | Position sizing recommendation | ✅ | 1%-account-risk → suggested_position_size_pct |

## Phase 7 — Hygiene (complete)

| ID | Task | Status |
|----|------|--------|
| 7.1 | datetime.utcnow → datetime.now(UTC) | ✅ |
| 7.2 | CORS tightening (localhost only by default) | ✅ |
| 7.3 | FastAPI lifespan replaces on_event | ✅ |
| 7.4 | Mock data deterministic seeding | ✅ |
| 7.5 | Remove placeholder _risk_targets | ✅ (V2 strategies use explicit r_targets helper) |
| 7.6 | Vectorized backtest (one indicator pass per symbol) | ✅ |
| 7.7 | explanation_bullets covers all 7 components | ✅ |

---

## Files added this session

```
apps/api/app/services/
  outcome_walker.py             — bar-walker outcome resolver
  strategy_types.py             — ScanContext, StrategyResult, MarketRegime, etc.
  strategy_adapter.py           — legacy → V2 adapter
  features.py                   — central 7-component feature pipeline
  regime.py                     — MarketRegime calculator
  calibration.py                — isotonic + Brier + bucket accuracy
  calibration_job.py            — nightly fit + persist
  weight_learner.py             — logistic regression + EWMA blend + auto-disable
  execution_model.py            — slippage + next-bar open
  strategies_legacy.py          — old strategies kept for back-compat
  strategies/__init__.py        — registry merging V2 + legacy
  strategies/base.py            — StrategyBaseV2 + helpers
  strategies/s1..s6, m1..m6, l1..l6  — 16 V2 strategies + 2 stubs

apps/api/app/jobs/
  __init__.py
  scheduler.py                  — APScheduler: outcomes 5min, learning daily

apps/api/alembic/versions/
  0002_phase1_outcomes_and_batches.py
  0003_phase2_feature_extension.py
  0004_phase3_strategy_types.py
  0005_phase4_strategy_calibrations.py

apps/api/tests/
  test_outcome_walker.py        (10 tests)
  test_outcomes_integration.py  (3 tests)
  test_features.py              (18 tests)
  test_calibration.py           (8 tests)
  test_weight_learner.py        (6 tests)
  strategies/conftest.py
  strategies/test_s1_vwap_reclaim.py   (4 tests)
```

Total: **53 tests, all green** (session 1).

### Session 3 — S&P 500 Universe Expansion

```
apps/api/app/services/sp500_components.py   — 424 S&P 500 tickers with GICS sectors
apps/api/app/services/seed.py               — updated: _get_universe(), _seed_symbols(), expand_universe()
apps/api/app/services/market_data.py        — added: get_bars_multi(), get_snapshots_multi() on both providers
apps/api/app/services/scanner.py            — added: _prefetch_snapshots(), bulk snapshot pre-fetch
apps/api/app/config.py                      — added: universe_mode, scan_batch_size settings
apps/api/app/api.py                         — added: /universe, /universe/expand-sp500, /universe/toggle endpoints
apps/api/manage_universe.py                 — CLI tool: expand, status, list, set-mode
apps/api/tests/test_universe.py             — 6 tests
```

Total: **59 tests, all green** (session 3).

### Session 4 — Frontend Redesign + New Fields

Complete UI overhaul to match professional trading platforms (TradingView, Koyfin, Deepvue). Replaced generic AI-looking card layout with dense, data-first design.

**Design system:**
- New color palette: ink=#0a0e14, accent=#3b9eff (blue), muted=#6b7a8d
- Fonts: Inter (sans) + JetBrains Mono (mono) with tabular numbers
- Compact metric cells, horizontal bar charts, status pills, dense data tables
- Narrow 220px sidebar, no oversized cards or rounded corners

**Files rewritten:**
```
apps/web/tailwind.config.ts          — new color palette, fonts, custom sizes
apps/web/app/globals.css             — Google Fonts, thin scrollbars, data-table styles
apps/web/app/layout.tsx              — 220px sidebar, compact nav with icon badges
apps/web/app/page.tsx                — compact spacing, simplified headers
apps/web/app/backtest/page.tsx       — bucket bar visualization, compact panels
apps/web/app/strategy-lab/page.tsx   — weight bars, disabled strategy banners
apps/web/app/learning-monitor/page.tsx — weight change +/- with color coding
apps/web/app/universe/page.tsx       — NEW: sector-grouped ticker pills, search, expand
apps/web/components/scan-controls.tsx        — single-line toolbar, provider dot
apps/web/components/dashboard-workbench.tsx  — dense table, score bars, inspector tabs
apps/web/components/recent-signals.tsx       — compact table with inline stats
apps/web/components/section-header.tsx       — minimal eyebrow + line
apps/web/components/score-breakdown.tsx      — horizontal bar visualization
apps/web/components/signal-detail-view.tsx   — pills, metric cells, position sizing
apps/web/components/ui/badge.tsx             — smaller compact badges
apps/web/lib/types.ts                — added: raw_score, is_calibrated, suggested_position_size_pct, regime_score, max_hold_bars, UniverseStatus, UniverseExpandResult
apps/web/lib/api.ts                  — added: getUniverse(), expandUniverse(), toggleSymbol()
```

**New fields surfaced in UI:**
- `raw_score` + `is_calibrated`: score column shows calibration checkmark, inspector shows calibrated/raw label
- `suggested_position_size_pct`: position sizing card in inspector Risk tab + signal detail sidebar
- `regime_score`: displayed in inspector overview metrics
- `max_hold_bars`: shown in inspector overview

**Build verified:** `npx next build` — all 8 pages compiled successfully.

## Where the cursor is right now

**Currently working on:** Real-data Alpaca validation complete (session 4). Scan logic verified on live data.

**Last green checkpoint:** `pytest tests/` → 59 passed. `next build` → all pages compiled. All 3 horizon scans produce signals on live Alpaca data.

---

## How to resume after a context window break

1. Read this file top to bottom.
2. Find ⬜ / 🟡 rows (none currently — Phase 1-7 complete).
3. Run `cd apps/api && DISABLE_SCHEDULER=true ./.venv/Scripts/python.exe -m pytest tests/ -q` to confirm 59 tests still green.
4. Review the "Open work" section below for the next batch.

---

## Open work (post-MVP)

These were deferred during session 1; pick up in priority order.

### Real-data validation (priority 1) — ✅ MOSTLY DONE
1. ✅ Verify Alpaca creds load and IEX feed responds — confirmed bars, multi-bar, snapshots all work.
2. ✅ Run scanner for each horizon; confirm signals trigger — SHORT: FFIV (conf=84), MEDIUM: 70 signals (top: BWA, DVA, GWW), LONG: 33 signals (top: AMD, BWA, VTRS).
3. ⬜ Run `POST /backtests/run` over 90 days for each strategy; review walk-forward output.
4. ⬜ Spot-check 3-5 signals per strategy against TradingView charts to verify trigger logic.

**Scanner performance optimization (session 4):**
- Added batch bar pre-fetch: `_prefetch_bars()` uses `get_bars_multi()` (adaptive batch size) to bulk-fetch all bars before the per-symbol loop.
- Adaptive batch sizing: `_estimate_bars_per_symbol()` computes optimal symbols-per-API-call based on timeframe × lookback (e.g., 1d/400-day → batch=35, 5m/14-day → batch=13).
- Raised Alpaca limit from 1,000 to 10,000 bars per multi-symbol request.
- Added `db.rollback()` on per-symbol errors to prevent PostgreSQL transaction poisoning.
- Per-symbol `_fetch_timeframes` now uses `prefer_cache=True` to read from DB instead of re-fetching.
- Result: full 423-symbol scan across all 3 horizons in ~6.5 minutes (was 15+ minutes and never finishing).

### Frontend (priority 2) — ✅ MOSTLY DONE
1. ✅ Surface new fields: `raw_score`, `is_calibrated`, `suggested_position_size_pct`, `regime_score`, `max_hold_bars`.
2. ⬜ Build calibration diagram component (uses `reliability_diagram` payload from /learning-monitor).
3. ⬜ Add walk-forward visualization on the backtest page (train vs test win rate per window).
4. ✅ "Strategy disabled" banner with reason on auto-disabled strategies.
5. ✅ Complete UI redesign — professional trading platform aesthetic (TradingView/Koyfin style).
6. ✅ Universe management page with sector-grouped ticker pills.

### Provider expansion (priority 3, unlocks M5 + L5 + VIX)
1. Choose: Polygon (best earnings, most expensive), FMP (cheapest), or yfinance (free, rate-limited).
2. Implement adapter behind the existing `MarketDataProvider` protocol.
3. Add VIX series → `MarketRegime.vix_level`.
4. Wire earnings calendar → un-stub M5 (`m5_earnings_beat_continuation.py`).
5. Wire sector ETFs → un-stub L5 (`l5_sector_rotation_leader.py`).

### Champion/challenger (priority 4, Phase 5b)
1. Allow multiple `StrategyDefinition` rows per `strategy_type` with `is_champion` flag.
2. When the weight learner produces new weights, create a challenger row instead of mutating the champion.
3. After 30 days OR 30 challenger signals, compare expectancy and promote/retire.

### Universe expansion (priority 5) — ✅ DONE
1. ✅ Replace hardcoded MVP_SYMBOLS with configurable `UNIVERSE_MODE` (env: "mvp" or "sp500").
2. ✅ Implement S&P 500 component list (424 tickers, 11 GICS sectors + Index ETFs).
3. ✅ Add batch bar/snapshot fetching (`get_bars_multi`, `get_snapshots_multi`) + rate-limit constants.
4. ✅ CLI tool: `python manage_universe.py expand|status|list|set-mode`.
5. ✅ API endpoints: `GET /universe`, `POST /universe/expand-sp500`, `POST /universe/toggle`.
6. ✅ Scanner pre-fetches snapshots in bulk (50 per API call) for 500-symbol performance.

### Operational
1. Production CORS list (currently localhost only).
2. Postgres-only assertion in production env.
3. Sentry / error tracking on the scheduler exception paths.
4. Health endpoint that reports last-scan timestamp + scheduler status.

---

## Session 2 UI coordination note (2026-05-05)

This section was added after a dedicated UI/UX redesign pass. It is intended to
help backend / logic work continue without stepping on the new frontend shell.

### What changed in the UI

- The home experience was reworked into a fuller workstation shell instead of a
  "dashboard cards" layout.
- The global app shell now uses:
  - left navigation rail
  - no desktop hero banner; users land directly in the workspace
  - a minimal mobile top bar only
  - main screener / inspector workspace
- The homepage now emphasizes:
  - a compact desk strip instead of a hero section
  - a system + scan deck
  - one primary screener table
  - a right-side selected signal inspector
  - a recent outcome tape below
- The screener page was later tightened again so the queue starts much sooner:
  - desktop hero/banner removed
  - scan controls collapsed into a compact operator bar
  - table row state moved into the setup column instead of its own separate
    column
  - workbench header reduced to tabs + filters + search + inline queue stats
- The screener table remains the primary interaction surface:
  - horizon tabs
  - presets / search
  - sorting
  - row selection
  - in-row sparkline preview
  - sticky identity columns
- The selected signal inspector remains tabbed:
  - Overview
  - Chart
  - Risk
  - History
- The standalone analytical pages were also brought into the same shell/system:
  - signal detail
  - backtest
  - strategy lab
  - learning monitor

### Files primarily affected by the redesign

- `apps/web/app/layout.tsx`
- `apps/web/app/page.tsx`
- `apps/web/app/signals/[id]/page.tsx`
- `apps/web/app/backtest/page.tsx`
- `apps/web/app/strategy-lab/page.tsx`
- `apps/web/app/learning-monitor/page.tsx`
- `apps/web/app/globals.css`
- `apps/web/components/section-header.tsx`
- `apps/web/components/scan-controls.tsx`
- `apps/web/components/dashboard-workbench.tsx`
- `apps/web/components/recent-signals.tsx`
- `apps/web/components/signal-detail-view.tsx`

### Important coordination boundary

The redesign intentionally avoided backend contract changes.

Safe assumption for follow-up logic work:
- existing API endpoints should continue to be the source of truth
- new fields may be added without reworking the new layout
- the new shell expects richer data, but does not require renamed endpoints or
  changed response shapes to function

### Frontend slots intentionally left available for future logic work

The following upcoming items from the Open work section should plug into the new
UI without needing a shell rewrite:

- `raw_score`
- `is_calibrated`
- `suggested_position_size_pct`
- `regime_score`
- calibration diagram on Learning Monitor
- walk-forward visualization on Backtest
- strategy disabled banner / reason

Recommended insertion points:

- Screener row / inspector summary:
  - `raw_score`
  - `is_calibrated`
  - `regime_score`
- Inspector Overview / Risk:
  - `suggested_position_size_pct`
- Learning Monitor:
  - calibration diagram / reliability view
- Backtest page:
  - walk-forward train vs test panels
- Strategy Lab / strategy health:
  - disabled banner and reason
- Signal detail:
  - calibrated vs raw score split
  - position sizing recommendation
  - regime score / calibration trust affordance

### What was intentionally not changed

- No backend endpoint contracts were edited as part of the redesign.
- No new required frontend data dependencies were introduced.
- The redesign was scoped to presentation architecture, hierarchy, and
  interaction flow only.

### Current recommendation for parallel work

Backend / logic work can proceed in parallel with the new UI as long as:

- new fields are additive
- endpoint names stay stable unless coordinated
- strategy / calibration / validation work does not assume the old card-based
  dashboard layout still exists

---

## Session 5 checkpoint (2026-05-08)

- Added `L7` / `playbit_ema_long_swing` as a new user-defined long-horizon strategy.
- Added reusable PlayBit EMA indicator support using:
  - `emaTop = EMA(high, 200)`
  - `emaBot = EMA(close, 200)`
  - bullish / neutral / bearish channel-state classification
- Added seeded end-of-day strategy metadata so the strategy appears in Strategy Lab and participates in long-horizon scanning.
- Added trade-plan, chart-overlay, and live-management support for PlayBit neutral/gray warnings and bearish/red invalidation.
- Added focused validation coverage for:
  - indicator math
  - strategy trigger/setup detection
  - strategy registration and seed metadata
  - management directives
  - backtest management exits
  - strategy-list metadata exposure
