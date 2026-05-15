# StockStrat

StockStrat is a research-first stock setup platform for screening, monitoring, and reviewing rules-based trade ideas across short, swing, and position horizons.

It is built to:
- scan a universe of symbols on scheduled and manual runs
- explain why a setup is actionable, late, watchlist-only, or invalidated
- track outcomes and live management states
- replay/backtest historical setups without lookahead bias
- research individual tickers with indicator overlays and projected signal levels

It does not place trades.

## What is in the app

- Dashboard screener with active signals and strategy filters
- Strategy Lab with enable/disable controls, strategy detail, and sample setups
- Backtest workbench with replay summaries and diagnostics
- Active watchlist and live management guidance
- Ticker research page with timeframe switching and chart overlays
- Automated scan scheduling plus manual scan controls

## Tech stack

- `apps/web`: Next.js App Router, TypeScript, Tailwind CSS
- `apps/api`: FastAPI, SQLAlchemy, Alembic, pandas
- `packages/shared`: shared TypeScript contracts
- `postgres` + `redis`: local infrastructure via Docker Compose

## Repository layout

- `apps/api/app`: API routes, services, scheduler, models, and strategies
- `apps/api/alembic`: database migrations
- `apps/api/tests`: backend and strategy test coverage
- `apps/web/app`: Next.js routes
- `apps/web/components`: dashboard, signal, strategy, backtest, and chart components
- `scripts`: Windows helper scripts for Docker workflows

## Environment and secrets

Use `.env` for local secrets. Do not commit real keys.

1. Copy `.env.example` to `.env`
2. Fill in any local values you need, such as:
   - `ALPACA_API_KEY`
   - `ALPACA_API_SECRET`

Only `.env.example` should be tracked. Local `.env*` files and local editor/runtime config are ignored by Git.

## Local Docker Commands

This is the recommended Windows workflow. It keeps source mounted for live edits and keeps `node_modules` inside Docker volumes.

- `docker compose up -d`: start `web`, `api`, `postgres`, and `redis`
- `docker compose down`: stop the stack
- `docker compose up -d --build`: rebuild containers after dependency or Docker changes
- `docker compose logs -f web`: follow Next.js logs
- `docker compose logs -f api`: follow FastAPI logs
- `scripts\start.bat`: start the Docker dev stack
- `scripts\stop.bat`: stop the Docker dev stack
- `scripts\restart.bat`: restart the Docker dev stack
- `scripts\logs.bat`: tail all Docker Compose logs
- `scripts\open.bat`: open the app at `http://localhost:3001`

Default local URLs:
- Web: `http://localhost:3001`
- API: `http://localhost:8000`

## Non-Docker local commands

- `npm run dev`: start the local dev workflow
- `npm run dev:api`: start just the API
- `npm run dev:web`: start just the web app
- `npm run test:api`: run backend tests
- `npm run build:web`: run the production web build

## Testing

Useful checks:

- `docker compose exec api sh -lc 'cd /workspace/apps/api && PYTHONPATH=/workspace/apps/api pytest -q'`
- `docker compose exec web sh -lc 'cd /workspace/apps/web && npm exec -- tsc --noEmit'`

## Notes

- Strategy and implementation planning lives in:
  - `STRATEGY_IMPLEMENTATION_WORKPLAN.md`
  - `ACTIONABLE_SIGNAL_PLATFORM_PLAN.md`
  - `STRATEGY_LOGIC_REVIEW.md`
- The app is designed around probabilistic, risk-defined setups rather than predictions or guarantees.
