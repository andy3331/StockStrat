"use client";

import { useEffect, useMemo, useState, useTransition, type ReactNode } from "react";

import { LocalTimeText } from "@/components/local-time-text";
import { SectionHeader } from "@/components/section-header";
import { SignalDetailChart } from "@/components/signal-detail-chart";
import { api } from "@/lib/api";
import { BacktestResult, StrategyDefinition, StrategyDetail } from "@/lib/types";

const DEFAULT_SYMBOLS = "SPY, QQQ, AAPL, MSFT, NVDA";
const LOOKBACK_BY_HORIZON: Record<string, number> = {
  short: 30,
  medium: 90,
  long: 180,
};

function minimumRecommendedLookback(strategy: StrategyDefinition | null): number {
  if (!strategy) return 30;
  const params = strategy.parameters_json ?? {};
  if (strategy.strategy_type === "playbit_ema_long_swing") {
    const playbitLength =
      typeof params.playbit_ema_length === "number" ? params.playbit_ema_length : 200;
    return playbitLength + 25;
  }
  if (
    [
      "long_term_trend_alignment",
      "relative_strength_pullback",
      "major_support_retest",
      "stage_2_breakout",
      "weekly_demand_zone",
    ].includes(strategy.strategy_type)
  ) {
    return 225;
  }
  return LOOKBACK_BY_HORIZON[strategy.horizon] ?? 90;
}

type BacktestRunHistoryItem = {
  runId: number;
  strategyName: string;
  timeframe: string;
  lookbackDays: number;
  symbols: string[];
  result: BacktestResult;
  ranAt: string;
};

export function BacktestWorkbench({
  strategies,
}: {
  strategies: StrategyDefinition[];
}) {
  const [strategyId, setStrategyId] = useState<number>(strategies[0]?.id ?? 0);
  const [lookbackDays, setLookbackDays] = useState<number>(180);
  const [timeframe, setTimeframe] = useState<string>("1d");
  const [symbolsInput, setSymbolsInput] = useState<string>(DEFAULT_SYMBOLS);
  const [result, setResult] = useState<BacktestResult | null>(null);
  const [selectedTradeIndex, setSelectedTradeIndex] = useState<number>(0);
  const [recentRuns, setRecentRuns] = useState<BacktestRunHistoryItem[]>([]);
  const [strategyDetail, setStrategyDetail] = useState<StrategyDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isPending, startTransition] = useTransition();

  const selectedStrategy = useMemo(
    () => strategies.find((strategy) => strategy.id === strategyId) ?? strategies[0] ?? null,
    [strategies, strategyId],
  );

  const parsedSymbols = useMemo(
    () =>
      Array.from(
        new Set(
          symbolsInput
            .split(/[\s,]+/)
            .map((symbol) => symbol.trim().toUpperCase())
            .filter(Boolean),
        ),
      ),
    [symbolsInput],
  );
  const minimumLookback = useMemo(
    () => minimumRecommendedLookback(selectedStrategy),
    [selectedStrategy],
  );
  const lookbackTooShort = lookbackDays < minimumLookback;

  useEffect(() => {
    let cancelled = false;
    if (!selectedStrategy) {
      setStrategyDetail(null);
      return;
    }

    setDetailLoading(true);
    api
      .getStrategyDetail(String(selectedStrategy.id))
      .then((detail) => {
        if (!cancelled) {
          setStrategyDetail(detail);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setStrategyDetail(null);
        }
      })
      .finally(() => {
        if (!cancelled) {
          setDetailLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [selectedStrategy]);

  useEffect(() => {
    if (!selectedStrategy) {
      return;
    }
    setLookbackDays((current) => {
      const recommended = LOOKBACK_BY_HORIZON[selectedStrategy.horizon] ?? 90;
      return current === 30 || current === 90 || current === 180 ? recommended : current;
    });
  }, [selectedStrategy]);

  async function runBacktest() {
    if (!selectedStrategy || parsedSymbols.length === 0) {
      setError("Choose a strategy and provide at least one ticker.");
      return;
    }

    setError(null);
    startTransition(async () => {
      try {
        const response = await api.runBacktest({
          strategy_id: selectedStrategy.id,
          symbol_list: parsedSymbols,
          lookback_days: Math.max(1, Math.min(730, lookbackDays)),
          timeframe,
        });
        setResult(response);
        setSelectedTradeIndex(0);
        setRecentRuns((current) =>
          [
            {
              runId: response.run_id,
              strategyName: selectedStrategy.name,
              timeframe,
              lookbackDays: Math.max(1, Math.min(730, lookbackDays)),
              symbols: parsedSymbols,
              result: response,
              ranAt: new Date().toISOString(),
            },
            ...current.filter((item) => item.runId !== response.run_id),
          ].slice(0, 6),
        );
      } catch (runError) {
        setResult(null);
        setError(runError instanceof Error ? runError.message : "Backtest run failed.");
      }
    });
  }

  return (
    <div className="space-y-4">
      <SectionHeader
        eyebrow="Backtest"
        title="Deterministic replay"
        description="Run an on-demand historical replay for any strategy. Choose the strategy, timeframe, symbols, and lookback, then launch the backtest manually."
      />

      <div className="grid gap-3 xl:grid-cols-[1.05fr_1.35fr]">
        <Panel title="Configuration">
          <div className="grid gap-3">
            <Field label="Strategy">
              <select
                value={strategyId}
                onChange={(event) => setStrategyId(Number(event.target.value))}
                className="w-full rounded-card border border-line bg-surface px-3 py-2 text-sm text-white outline-none transition focus:border-accent/40"
              >
                {strategies.map((strategy) => (
                  <option key={strategy.id} value={strategy.id}>
                    {strategy.name} · {strategy.horizon}
                  </option>
                ))}
              </select>
            </Field>

            <div className="grid gap-3 md:grid-cols-2">
              <Field label="Timeframe">
                <select
                  value={timeframe}
                  onChange={(event) => setTimeframe(event.target.value)}
                  className="w-full rounded-card border border-line bg-surface px-3 py-2 text-sm text-white outline-none transition focus:border-accent/40"
                >
                  <option value="1d">1d</option>
                  <option value="1w">1w</option>
                </select>
              </Field>

              <Field label="Lookback days">
                <input
                  type="number"
                  min={7}
                  max={730}
                  step={1}
                  value={lookbackDays}
                  onChange={(event) => setLookbackDays(Number(event.target.value))}
                  className="w-full rounded-card border border-line bg-surface px-3 py-2 text-sm text-white outline-none transition focus:border-accent/40"
                />
              </Field>
            </div>

            <Field label="Ticker universe">
              <textarea
                value={symbolsInput}
                onChange={(event) => setSymbolsInput(event.target.value)}
                rows={4}
                className="w-full rounded-card border border-line bg-surface px-3 py-2 text-sm text-white outline-none transition focus:border-accent/40"
                placeholder="AAPL, MSFT, NVDA"
              />
            </Field>

            <div className="rounded-card border border-line bg-surface px-3 py-3 text-xs text-muted">
              <div>
                <span className="text-white">Selected:</span> {selectedStrategy?.name ?? "None"}
              </div>
              <div className="mt-1">
                <span className="text-white">Reliability:</span> {selectedStrategy?.reliability_grade?.replaceAll("_", " ") ?? "unknown"}
              </div>
              <div className="mt-1">
                <span className="text-white">Scope:</span> {parsedSymbols.length} ticker{parsedSymbols.length === 1 ? "" : "s"}
              </div>
              <div className="mt-1">
                <span className="text-white">Mode:</span> no-lookahead replay using the API backtest engine
              </div>
              <div className="mt-1">
                <span className="text-white">Recommended lookback:</span> {LOOKBACK_BY_HORIZON[selectedStrategy?.horizon ?? "medium"] ?? 90} days
              </div>
              <div className="mt-1">
                <span className="text-white">Minimum practical lookback:</span> {minimumLookback} bars
              </div>
            </div>

            {lookbackTooShort ? (
              <div className="rounded-card border border-warning/20 bg-warning/5 px-3 py-3 text-sm text-warning">
                {selectedStrategy?.name ?? "This strategy"} usually needs at least {minimumLookback} bars of usable history before the backtest can evaluate it reliably. Your current lookback is likely too short to produce valid samples.
              </div>
            ) : null}

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={runBacktest}
                disabled={isPending || !selectedStrategy || parsedSymbols.length === 0}
                className="rounded-card bg-accent px-4 py-2 text-sm font-semibold text-black transition hover:bg-accent/90 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {isPending ? "Running backtest..." : "Run backtest"}
              </button>
              <button
                type="button"
                onClick={() => {
                  setSymbolsInput(DEFAULT_SYMBOLS);
                  setLookbackDays(LOOKBACK_BY_HORIZON[selectedStrategy?.horizon ?? "medium"] ?? 90);
                  setTimeframe("1d");
                  setError(null);
                }}
                className="rounded-card border border-line bg-surface px-4 py-2 text-sm text-white transition hover:border-accent/25"
              >
                Reset defaults
              </button>
            </div>

            {error ? (
              <div className="rounded-card border border-danger/25 bg-danger/5 px-3 py-2 text-sm text-danger">
                {error}
              </div>
            ) : null}

            <div className="rounded-card border border-line bg-surface p-3">
              <div className="mb-2 text-2xs font-medium uppercase tracking-wide text-muted">
                Selected strategy context
              </div>
              {detailLoading ? (
                <p className="text-sm text-muted">Loading strategy detail...</p>
              ) : strategyDetail ? (
                <div className="space-y-3">
                  <p className="text-sm text-slate-300">{strategyDetail.description}</p>
                  <div className="grid gap-2 md:grid-cols-2">
                    <Stat label="Reliability" value={strategyDetail.reliability_grade.replaceAll("_", " ")} />
                    <Stat label="Backtest engine" value={strategyDetail.backtest_engine.replaceAll("_", " ")} />
                    <Stat label="Samples" value={String(strategyDetail.sample_size)} />
                    <Stat label="Win rate" value={`${strategyDetail.win_rate}%`} />
                  </div>
                  <div className="rounded-card border border-line bg-ink-light px-3 py-2 text-xs text-muted">
                    <span className="text-white">Current guidance:</span> {strategyDetail.current_guidance}
                  </div>
                  {strategyDetail.latest_backtest ? (
                    <div className="rounded-card border border-line bg-ink-light px-3 py-3">
                      <div className="mb-2 text-2xs font-medium uppercase tracking-wide text-muted">
                        Latest stored backtest
                      </div>
                      <div className="grid gap-2 md:grid-cols-2">
                        <Stat label="Signals" value={String(strategyDetail.latest_backtest.total_signals)} />
                        <Stat label="Win rate" value={`${strategyDetail.latest_backtest.win_rate}%`} />
                        <Stat label="Expectancy" value={String(strategyDetail.latest_backtest.expectancy)} />
                        <Stat label="Early failures" value={`${strategyDetail.latest_backtest.early_failure_rate}%`} />
                      </div>
                    </div>
                  ) : null}
                </div>
              ) : (
                <p className="text-sm text-muted">Strategy detail is unavailable right now.</p>
              )}
            </div>
          </div>
        </Panel>

        <Panel title="Results">
          {result ? (
            <div className="space-y-4">
              <div className="grid gap-2 md:grid-cols-3">
                <Stat label="Signals" value={String(result.total_signals)} />
                <Stat label="Profitable" value={`${result.profitable_trade_rate ?? result.win_rate}%`} />
                <Stat label="Full target win" value={`${result.full_target_win_rate ?? result.win_rate}%`} />
                <Stat label="Expectancy" value={`${result.expectancy}%`} />
                <Stat label="Avg gain" value={`${result.average_gain}%`} />
                <Stat label="Avg loss" value={`${result.average_loss}%`} />
                <Stat label="Run ID" value={String(result.run_id)} />
              </div>

              <div className="rounded-card border border-line bg-surface px-3 py-2 text-sm text-muted">
                <span className="text-white">Run scope:</span>{" "}
                {result.diagnostics?.requested_lookback_days ?? lookbackDays} day lookback ·{" "}
                {result.diagnostics?.timeframe ?? timeframe} · {parsedSymbols.join(", ")}
              </div>

              {typeof result.partial_profit_rate === "number" ? (
                <div className="rounded-card border border-line bg-surface px-3 py-2 text-sm text-muted">
                  <span className="text-white">Partial-profit exits:</span> {result.partial_profit_rate}%
                </div>
              ) : null}

              <div className="rounded-card border border-line bg-surface p-3">
                <div className="mb-2 text-2xs font-medium uppercase tracking-wide text-muted">
                  Confidence buckets
                </div>
                <div className="space-y-1.5">
                  {result.confidence_bucket_accuracy.map((bucket) => (
                    <div key={bucket.bucket} className="flex items-center gap-3">
                      <span className="w-16 font-mono text-xs text-white tabular-nums">{bucket.bucket}</span>
                      <div className="relative h-1.5 flex-1 overflow-hidden rounded-full bg-ink">
                        <div
                          className="absolute inset-y-0 left-0 rounded-full bg-accent/60"
                          style={{ width: `${Math.max(0, Math.min(bucket.accuracy, 100))}%` }}
                        />
                      </div>
                      <span className="w-20 text-right text-2xs text-muted">
                        {bucket.accuracy}% · {bucket.samples}
                      </span>
                    </div>
                  ))}
                </div>
              </div>

              {result.total_signals === 0 ? (
                <div className="space-y-3">
                  <div className="rounded-card border border-line bg-surface px-3 py-3 text-sm text-muted">
                    This run completed successfully, but no qualifying signals were found for the selected strategy and universe over this lookback window.
                  </div>
                  {result.diagnostics ? (
                    <div className="rounded-card border border-warning/20 bg-warning/5 p-3">
                      <div className="mb-2 text-2xs font-medium uppercase tracking-wide text-warning">
                        Why zero signals?
                      </div>
                      <div className="grid gap-2 md:grid-cols-2">
                        <Stat label="Requested symbols" value={String(result.diagnostics.requested_symbols)} />
                        <Stat label="Enough history" value={String(result.diagnostics.symbols_with_sufficient_history)} />
                        <Stat label="Warmup needed" value={String(result.diagnostics.required_warmup_bars)} />
                        <Stat label="Bars evaluated" value={String(result.diagnostics.evaluation_windows)} />
                      </div>
                      {result.diagnostics.symbols_skipped_for_history.length ? (
                        <div className="mt-3 rounded-card border border-line bg-ink-light px-3 py-2 text-xs text-slate-300">
                          <span className="text-white">Skipped for history:</span> {result.diagnostics.symbols_skipped_for_history.join(", ")}
                        </div>
                      ) : null}
                      {result.diagnostics.top_rejections.length ? (
                        <div className="mt-3 space-y-1.5">
                          <div className="text-2xs font-medium uppercase tracking-wide text-muted">
                            Top rejection reasons
                          </div>
                          {result.diagnostics.top_rejections.map((item) => (
                            <div key={`${item.reason}-${item.count}`} className="rounded-card border border-line bg-ink-light px-3 py-2 text-sm text-slate-300">
                              <span className="text-white">{item.count}</span> window(s): {item.reason}
                            </div>
                          ))}
                        </div>
                      ) : null}
                    </div>
                  ) : null}
                </div>
              ) : null}

              {result.diagnostics?.playbit_raw_bullish_turns !== undefined &&
              result.diagnostics?.playbit_raw_bullish_turns !== null ? (
                <div className="rounded-card border border-line bg-surface p-3">
                  <div className="mb-2 text-2xs font-medium uppercase tracking-wide text-muted">
                    PlayBit raw vs filtered
                  </div>
                  <div className="grid gap-2 md:grid-cols-4">
                    <Stat
                      label="Raw bullish turns"
                      value={String(result.diagnostics.playbit_raw_bullish_turns)}
                    />
                    <Stat
                      label="Bullish state bars"
                      value={String(result.diagnostics.playbit_bullish_state_windows ?? 0)}
                    />
                    <Stat
                      label="Bullish hold bars"
                      value={String(result.diagnostics.playbit_bullish_hold_windows ?? 0)}
                    />
                    <Stat
                      label="Filtered signals"
                      value={String(result.diagnostics.playbit_filtered_actionable_signals ?? result.total_signals)}
                    />
                  </div>

                  <div className="mt-3 rounded-card border border-line bg-ink-light px-3 py-2 text-sm text-slate-300">
                    Raw bullish turns are the indicator's own neutral/bearish → bullish state changes. Filtered signals are the smaller subset that also passed the trade-plan rules.
                  </div>

                  {result.diagnostics.playbit_filtered_turn_rejections?.length ? (
                    <div className="mt-3 space-y-1.5">
                      <div className="text-2xs font-medium uppercase tracking-wide text-muted">
                        Why raw turns were filtered out
                      </div>
                      {result.diagnostics.playbit_filtered_turn_rejections.map((item) => (
                        <div
                          key={`${item.reason}-${item.count}`}
                          className="rounded-card border border-line bg-ink-light px-3 py-2 text-sm text-slate-300"
                        >
                          <span className="text-white">{item.count}</span> raw turn(s): {item.reason}
                        </div>
                      ))}
                    </div>
                  ) : null}
                </div>
              ) : null}

              {result.notes.length ? (
                <div className="rounded-card border border-warning/20 bg-warning/5 p-3">
                  <div className="mb-2 text-2xs font-medium uppercase tracking-wide text-warning">
                    Notes
                  </div>
                  <div className="space-y-1 text-sm text-slate-300">
                    {result.notes.map((note, index) => (
                      <p key={`${index}-${note}`}>{note}</p>
                    ))}
                  </div>
                </div>
              ) : null}

              {recentRuns.length ? (
                <div className="rounded-card border border-line bg-surface p-3">
                  <div className="mb-2 text-2xs font-medium uppercase tracking-wide text-muted">
                    Recent runs
                  </div>
                  <div className="space-y-2">
                    {recentRuns.map((run) => (
                      <div key={run.runId} className="rounded-card border border-line bg-ink-light px-3 py-2">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="text-sm font-medium text-white">{run.strategyName}</div>
                          <div className="text-2xs text-muted">Run #{run.runId}</div>
                        </div>
                        <div className="mt-1 text-xs text-slate-400">
                          {run.timeframe} · {run.lookbackDays}d · {run.symbols.join(", ")}
                        </div>
                        <div className="mt-2 grid gap-2 md:grid-cols-4">
                          <Stat label="Signals" value={String(run.result.total_signals)} />
                          <Stat label="Profitable" value={`${run.result.profitable_trade_rate ?? run.result.win_rate}%`} />
                          <Stat label="Expectancy" value={String(run.result.expectancy)} />
                          <Stat label="When" value={new Date(run.ranAt).toLocaleString()} />
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              ) : null}

              {result.trades.length ? (
                <div className="space-y-3 rounded-card border border-line bg-surface p-3">
                  <div className="text-2xs font-medium uppercase tracking-wide text-muted">
                    Trade replay
                  </div>
                  <div className="grid gap-3 xl:grid-cols-[320px_minmax(0,1fr)]">
                    <div className="max-h-[720px] space-y-2 overflow-y-auto pr-1">
                      {result.trades.map((trade, index) => {
                        const selected = index === selectedTradeIndex;
                        return (
                          <button
                            key={`${trade.symbol}-${trade.trigger_time}-${index}`}
                            type="button"
                            onClick={() => setSelectedTradeIndex(index)}
                            className={`w-full rounded-card border px-3 py-3 text-left transition ${
                              selected
                                ? "border-accent/35 bg-accent/10"
                                : "border-line bg-ink-light hover:border-accent/20"
                            }`}
                          >
                            <div className="flex items-center justify-between gap-2">
                              <div className="text-sm font-medium text-white">{trade.symbol}</div>
                              <div className={`text-xs font-medium ${trade.realized_pnl_pct != null && trade.realized_pnl_pct >= 0 ? "text-success" : "text-danger"}`}>
                                {formatPercent(trade.realized_pnl_pct)}
                              </div>
                            </div>
                            <div className="mt-1 text-2xs text-muted">
                              {trade.trigger_time ? <LocalTimeText iso={trade.trigger_time} /> : "Unknown trigger"}
                            </div>
                            <div className="mt-2 flex flex-wrap gap-1.5 text-[11px]">
                              <MiniPill>{prettyTradeText(trade.signal_mode ?? trade.trade_state)}</MiniPill>
                              <MiniPill>{prettyTradeText(trade.exit_reason)}</MiniPill>
                              {trade.playbit_state ? <MiniPill>PlayBit {trade.playbit_state}</MiniPill> : null}
                            </div>
                            <div className="mt-2 grid grid-cols-2 gap-2 text-2xs text-slate-300">
                              <span>Entry {trade.entry.toFixed(2)}</span>
                              <span>Stop {trade.stop.toFixed(2)}</span>
                              <span>T1 {trade.target1.toFixed(2)}</span>
                              <span>Held {trade.held_bars ?? 0} bars</span>
                            </div>
                          </button>
                        );
                      })}
                    </div>

                    {result.trades[selectedTradeIndex] ? (
                      <TradeReplayDetail trade={result.trades[selectedTradeIndex]} timeframe={result.diagnostics?.timeframe ?? timeframe} />
                    ) : null}
                  </div>
                </div>
              ) : null}
            </div>
          ) : (
            <div className="rounded-card border border-dashed border-line bg-surface px-4 py-8 text-sm text-muted">
              <p className="text-white">No backtest has been run from this page yet.</p>
              <p className="mt-2">
                Pick a strategy, set the universe and lookback, then use <span className="text-white">Run backtest</span>.
              </p>
            </div>
          )}
        </Panel>
      </div>
    </div>
  );
}

function TradeReplayDetail({
  trade,
  timeframe,
}: {
  trade: BacktestResult["trades"][number];
  timeframe: string;
}) {
  return (
    <div className="space-y-3">
      <div className="rounded-card border border-line bg-ink-light p-3">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="text-sm font-medium text-white">
              {trade.symbol} · {trade.setup_type ? prettyTradeText(trade.setup_type) : "Backtest trade"}
            </div>
            <div className="mt-1 text-xs text-muted">
              Trigger: {trade.trigger_time ? <LocalTimeText iso={trade.trigger_time} /> : "Unknown"}
              {" · "}
              Exit: {trade.exit_time ? <LocalTimeText iso={trade.exit_time} /> : "Open"}
            </div>
          </div>
          <div className={`text-right text-sm font-medium ${trade.realized_pnl_pct != null && trade.realized_pnl_pct >= 0 ? "text-success" : "text-danger"}`}>
            {formatPercent(trade.realized_pnl_pct)}
          </div>
        </div>

        <div className="mt-3 grid gap-2 md:grid-cols-4">
          <Stat label="Entry" value={trade.entry.toFixed(2)} />
          <Stat label="Stop" value={trade.stop.toFixed(2)} />
          <Stat label="Target 1" value={trade.target1.toFixed(2)} />
          <Stat label="Exit" value={trade.exit_price != null ? trade.exit_price.toFixed(2) : "-"} />
        </div>

        <div className="mt-3 flex flex-wrap gap-1.5 text-[11px] text-slate-300">
          <MiniPill>{prettyTradeText(trade.trade_state)}</MiniPill>
          <MiniPill>{prettyTradeText(trade.suggested_action)}</MiniPill>
          {trade.entry_quality ? <MiniPill>{prettyTradeText(trade.entry_quality)}</MiniPill> : null}
          {trade.target1_type ? <MiniPill>T1 {prettyTradeText(trade.target1_type)}</MiniPill> : null}
          {trade.playbit_state ? <MiniPill>PlayBit {trade.playbit_state}</MiniPill> : null}
        </div>

        {trade.setup_gate_failures.length ? (
          <div className="mt-3 rounded-card border border-warning/20 bg-warning/5 px-3 py-2 text-xs text-warning">
            <span className="text-white">Watchlist / filter notes:</span> {trade.setup_gate_failures.join("; ")}
          </div>
        ) : null}
      </div>

      <SignalDetailChart
        data={trade.chart_series}
        entry={trade.entry}
        stop={trade.stop}
        target={trade.target1}
        indicatorLines={trade.indicator_lines}
        thresholdOverlays={trade.threshold_overlays}
        entryZoneLow={trade.entry_zone_low}
        entryZoneHigh={trade.entry_zone_high}
        timeframe={timeframe}
        signalTime={trade.trigger_time ?? trade.chart_series[0]?.time ?? new Date().toISOString()}
        exitTime={trade.exit_time}
      />
    </div>
  );
}

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-card border border-line bg-ink-light p-4">
      <div className="mb-3 text-2xs font-medium uppercase tracking-wide text-muted">{title}</div>
      {children}
    </section>
  );
}

function MiniPill({ children }: { children: ReactNode }) {
  return <span className="rounded-full border border-white/10 bg-white/5 px-2 py-1">{children}</span>;
}

function prettyTradeText(value: string) {
  return value.replaceAll("_", " ");
}

function formatPercent(value: number | null) {
  if (value == null) return "-";
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}%`;
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block">
      <div className="mb-1.5 text-2xs font-medium uppercase tracking-wide text-muted">{label}</div>
      {children}
    </label>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-card border border-line bg-surface px-3 py-2">
      <div className="text-2xs text-muted">{label}</div>
      <div className="mt-0.5 text-sm font-semibold text-white">{value}</div>
    </div>
  );
}
