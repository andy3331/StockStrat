"use client";

import Link from "next/link";
import { FormEvent, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { LoaderCircle, Search } from "lucide-react";

import { LocalTimeText } from "@/components/local-time-text";
import { TickerAnalysisChart } from "@/components/ticker-analysis-chart";
import { api } from "@/lib/api";
import { TickerAnalysis } from "@/lib/types";

const TIMEFRAMES = [
  { value: "5m", label: "5m" },
  { value: "15m", label: "15m" },
  { value: "1d", label: "1d" },
  { value: "1w", label: "1w" },
] as const;

export function TickerResearchWorkbench({
  initialTicker,
  initialTimeframe,
  initialAnalysis,
}: {
  initialTicker: string;
  initialTimeframe: "5m" | "15m" | "1d" | "1w";
  initialAnalysis: TickerAnalysis | null;
}) {
  const router = useRouter();
  const [tickerInput, setTickerInput] = useState(initialTicker);
  const [activeTicker, setActiveTicker] = useState(initialTicker);
  const [timeframe, setTimeframe] = useState<"5m" | "15m" | "1d" | "1w">(initialTimeframe);
  const [analysis, setAnalysis] = useState<TickerAnalysis | null>(initialAnalysis);
  const [selectedIndicators, setSelectedIndicators] = useState<string[]>(
    initialAnalysis?.selected_indicators ?? ["playbit_ema"],
  );
  const [selectedSignalId, setSelectedSignalId] = useState<number | null>(
    initialAnalysis?.active_signals[0]?.id ?? null,
  );
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const availableIndicators = analysis?.available_indicators ?? [
    { key: "playbit_ema", label: "PlayBit EMA", selected: true },
    { key: "ema_20", label: "20 EMA", selected: false },
    { key: "ema_50", label: "50 EMA", selected: false },
    { key: "ema_200", label: "200 EMA", selected: false },
    { key: "sma_50", label: "50 SMA", selected: false },
    { key: "sma_200", label: "200 SMA", selected: false },
    { key: "vwap", label: "VWAP", selected: false },
  ];

  const indicatorParam = useMemo(() => selectedIndicators.join(","), [selectedIndicators]);

  useEffect(() => {
    if (!activeTicker) return;
    let cancelled = false;

    async function load() {
      setLoading(true);
      setError(null);
      try {
        const next = await api.getTickerAnalysis(activeTicker, timeframe, selectedIndicators);
        if (cancelled) return;
        setAnalysis(next);
        setSelectedSignalId((current) => {
          if (current && next.active_signals.some((signal) => signal.id === current)) {
            return current;
          }
          return next.active_signals[0]?.id ?? null;
        });
      } catch (err) {
        if (cancelled) return;
        setAnalysis(null);
        setError(err instanceof Error ? err.message : "Failed to load ticker.");
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    void load();
    router.replace(
      `/ticker?ticker=${encodeURIComponent(activeTicker)}&timeframe=${timeframe}&indicators=${encodeURIComponent(indicatorParam)}`,
      { scroll: false },
    );

    return () => {
      cancelled = true;
    };
  }, [activeTicker, timeframe, indicatorParam, router, selectedIndicators]);

  const submitSearch = (event: FormEvent) => {
    event.preventDefault();
    const cleaned = tickerInput.trim().toUpperCase();
    if (!cleaned) return;
    setActiveTicker(cleaned);
    setTickerInput(cleaned);
  };

  const toggleIndicator = (key: string) => {
    setSelectedIndicators((current) => {
      if (current.includes(key)) {
        if (current.length === 1) return current;
        return current.filter((item) => item !== key);
      }
      return [...current, key];
    });
  };

  const projectedSignal =
    analysis?.active_signals.find((signal) => signal.id === selectedSignalId) ??
    analysis?.active_signals[0] ??
    null;

  return (
    <div className="space-y-4">
      <div className="rounded-card border border-line bg-ink-light p-4">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <p className="text-xs uppercase tracking-[0.22em] text-accent">Ticker research</p>
            <h1 className="mt-2 text-2xl font-semibold text-white">
              Inspect any symbol with chart overlays and active signals
            </h1>
            <p className="mt-2 max-w-3xl text-sm text-slate-300">
              Search an exact ticker, switch timeframes, and layer indicators like PlayBit EMA
              directly onto the chart. Any currently active strategy signals on that ticker will
              appear alongside the chart and link into the normal signal detail flow.
            </p>
          </div>
        </div>

        <form onSubmit={submitSearch} className="mt-4 flex flex-col gap-3 xl:flex-row xl:items-center">
          <label className="flex min-w-[240px] flex-1 items-center gap-2 rounded-card border border-line bg-surface px-3 py-2">
            <Search className="h-4 w-4 text-muted" />
            <input
              value={tickerInput}
              onChange={(event) => setTickerInput(event.target.value.toUpperCase())}
              placeholder="Search ticker, for example AAPL"
              className="w-full bg-transparent text-sm text-white outline-none placeholder:text-muted"
            />
          </label>

          <div className="flex gap-2">
            {TIMEFRAMES.map((item) => (
              <button
                key={item.value}
                type="button"
                onClick={() => setTimeframe(item.value)}
                className={`rounded-card px-3 py-2 text-xs font-medium transition ${
                  timeframe === item.value
                    ? "bg-accent text-ink"
                    : "border border-line bg-surface text-muted hover:text-white"
                }`}
              >
                {item.label}
              </button>
            ))}
          </div>

          <button
            type="submit"
            className="rounded-card bg-accent px-4 py-2 text-sm font-semibold text-ink transition hover:bg-accent/90"
          >
            Search ticker
          </button>
        </form>

        <div className="mt-4 flex flex-wrap gap-2">
          {availableIndicators.map((indicator) => {
            const selected = selectedIndicators.includes(indicator.key);
            return (
              <button
                key={indicator.key}
                type="button"
                onClick={() => toggleIndicator(indicator.key)}
                className={`rounded-card border px-3 py-1.5 text-xs transition ${
                  selected
                    ? "border-accent/30 bg-accent/10 text-accent"
                    : "border-line bg-surface text-muted hover:text-white"
                }`}
              >
                {indicator.label}
              </button>
            );
          })}
        </div>
      </div>

      {loading ? (
        <div className="rounded-card border border-line bg-ink-light p-10 text-center text-sm text-muted">
          <span className="inline-flex items-center gap-2">
            <LoaderCircle className="h-4 w-4 animate-spin" />
            Loading ticker analysis...
          </span>
        </div>
      ) : null}

      {error ? (
        <div className="rounded-card border border-danger/20 bg-danger/5 px-4 py-3 text-sm text-danger">
          {error}
        </div>
      ) : null}

      {analysis ? (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1.5fr)_380px]">
          <div className="space-y-4">
            <section className="rounded-card border border-line bg-ink-light p-4">
              <div className="mb-4">
                <div className="flex items-center gap-2">
                  <span className="font-mono text-2xl font-bold text-white">{analysis.ticker}</span>
                  <span
                    className={`rounded-pill px-2 py-0.5 text-2xs font-medium ${stateTone(
                      analysis.state_summary.playbit_state,
                    )}`}
                  >
                    {analysis.state_summary.playbit_state
                      ? analysis.state_summary.playbit_state
                      : "state unavailable"}
                  </span>
                </div>
                <div className="mt-2 flex flex-wrap gap-2 text-xs text-muted">
                  <span>Provider: {analysis.provider}</span>
                  {analysis.as_of ? (
                    <span>
                      As of{" "}
                      <LocalTimeText
                        iso={analysis.as_of}
                        options={{ month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }}
                        titleOptions={{
                          month: "short",
                          day: "numeric",
                          year: "numeric",
                          hour: "numeric",
                          minute: "2-digit",
                          second: "2-digit",
                        }}
                      />
                    </span>
                  ) : null}
                </div>
              </div>

              {analysis.warnings.length ? (
                <div className="mb-4 rounded-card border border-warning/20 bg-warning/5 px-3 py-2.5 text-xs text-warning">
                  {analysis.warnings.map((warning) => (
                    <p key={warning}>{warning}</p>
                  ))}
                </div>
              ) : null}

              <TickerAnalysisChart
                data={analysis.chart_series}
                indicatorLines={analysis.indicator_lines}
                timeframe={analysis.timeframe}
                currentState={analysis.state_summary.playbit_state}
                projectedSignal={
                  projectedSignal
                    ? {
                        id: projectedSignal.id,
                        strategy: projectedSignal.strategy,
                        signal_time: projectedSignal.signal_time,
                        entry: projectedSignal.entry,
                        stop: projectedSignal.stop,
                        target1: projectedSignal.target1,
                        target2: projectedSignal.target2,
                        entry_zone_low: projectedSignal.entry_zone_low,
                        entry_zone_high: projectedSignal.entry_zone_high,
                      }
                    : null
                }
              />
            </section>
          </div>

          <div className="space-y-4">
            <section className="rounded-card border border-line bg-ink-light p-4">
              <p className="text-xs uppercase tracking-[0.22em] text-accent">PlayBit snapshot</p>
              <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-1">
                <MetricCard
                  label="Latest price"
                  value={analysis.latest_price != null ? analysis.latest_price.toFixed(2) : "-"}
                  tone="text-white"
                  note="Most recent price in the loaded timeframe."
                />
                <MetricCard
                  label={stateDurationLabel(analysis.timeframe)}
                  value={
                    analysis.state_summary.bars_in_current_state != null
                      ? String(analysis.state_summary.bars_in_current_state)
                      : "-"
                  }
                  tone="text-white"
                  note="How many consecutive candles have stayed in the current PlayBit state."
                />
                <MetricCard
                  label="Above channel top %"
                  value={
                    analysis.state_summary.distance_above_top_percent != null
                      ? `${analysis.state_summary.distance_above_top_percent.toFixed(2)}%`
                      : "-"
                  }
                  tone="text-white"
                  note="How far price is above the upper PlayBit EMA line. Larger numbers mean more extension."
                />
                <MetricCard
                  label="Channel thickness %"
                  value={
                    analysis.state_summary.channel_width_percent != null
                      ? `${analysis.state_summary.channel_width_percent.toFixed(2)}%`
                      : "-"
                  }
                  tone="text-white"
                  note="The gap between the PlayBit top and bottom EMA lines. Wider channels imply more trend separation."
                />
              </div>
              <p className="mt-3 text-xs text-slate-400">
                PlayBit states are simple: bullish means price is above the upper channel, neutral
                means price is inside the channel, and bearish means price is below the lower channel.
              </p>
              {analysis.state_summary.last_state_change_time ? (
                <p className="mt-3 text-xs text-muted">
                  Last PlayBit state change:{" "}
                  <LocalTimeText
                    iso={analysis.state_summary.last_state_change_time}
                    options={{ month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }}
                  />
                </p>
              ) : null}
            </section>

            <section className="rounded-card border border-line bg-ink-light p-4">
              <p className="text-xs uppercase tracking-[0.22em] text-accent">Indicator snapshot</p>
              <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-1">
                {analysis.indicator_summary.map((item) => (
                  <MetricCard
                    key={item.label}
                    label={item.label}
                    value={item.value.toFixed(2)}
                    tone="text-white"
                  />
                ))}
              </div>
            </section>

            <section className="rounded-card border border-line bg-ink-light p-4">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <p className="text-xs uppercase tracking-[0.22em] text-accent">Active signals</p>
                  <p className="mt-1 text-sm text-slate-300">
                    {analysis.active_signals.length
                      ? `Current strategy signals already active on ${analysis.ticker}.`
                      : `No active stored strategy signals currently exist on ${analysis.ticker}.`}
                  </p>
                </div>
                <span className="rounded-pill bg-surface px-2.5 py-1 text-xs text-white">
                  {analysis.active_signals.length}
                </span>
              </div>

              <div className="mt-4 space-y-3">
                {analysis.active_signals.length ? (
                  analysis.active_signals.map((signal) => (
                    <div
                      key={signal.id}
                      className={`rounded-card border bg-surface px-3 py-3 transition ${
                        projectedSignal?.id === signal.id
                          ? "border-accent/35 bg-accent/8"
                          : "border-line hover:border-accent/25 hover:bg-panel-hover"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div>
                          <div className="text-sm font-medium text-white">{signal.strategy}</div>
                          <div className="mt-1 flex flex-wrap gap-2 text-2xs text-muted">
                            <span>{signal.horizon}</span>
                            <span>{signal.strategy_decision.trade_state.replaceAll("_", " ")}</span>
                            <span>{signal.strategy_decision.suggested_action.replaceAll("_", " ")}</span>
                          </div>
                          <div className="mt-2 text-2xs text-muted">
                            Added{" "}
                            <LocalTimeText
                              iso={signal.signal_time}
                              options={{ month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }}
                              titleOptions={{
                                month: "short",
                                day: "numeric",
                                year: "numeric",
                                hour: "numeric",
                                minute: "2-digit",
                                second: "2-digit",
                              }}
                            />
                          </div>
                        </div>
                        <div className="text-right">
                          <div className="font-mono text-sm text-white">{signal.confidence.toFixed(0)}</div>
                          <div className="text-2xs text-muted">score</div>
                        </div>
                      </div>
                      <div className="mt-2 grid grid-cols-3 gap-2 text-xs">
                        <div>
                          <div className="text-muted">Entry</div>
                          <div className="font-mono text-white">{signal.entry.toFixed(2)}</div>
                        </div>
                        <div>
                          <div className="text-muted">Stop</div>
                          <div className="font-mono text-white">{signal.stop.toFixed(2)}</div>
                        </div>
                        <div>
                          <div className="text-muted">Target</div>
                          <div className="font-mono text-white">{signal.target1.toFixed(2)}</div>
                        </div>
                      </div>
                      <div className="mt-3 flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => setSelectedSignalId(signal.id)}
                          className={`rounded-card px-3 py-1.5 text-xs font-medium transition ${
                            projectedSignal?.id === signal.id
                              ? "bg-accent text-ink"
                              : "border border-line bg-ink text-slate-300 hover:text-white"
                          }`}
                        >
                          {projectedSignal?.id === signal.id ? "Projected on chart" : "Project on chart"}
                        </button>
                        <Link
                          href={`/signals/${signal.id}`}
                          className="rounded-card border border-line bg-ink px-3 py-1.5 text-xs text-slate-300 transition hover:text-white"
                        >
                          Open detail
                        </Link>
                      </div>
                    </div>
                  ))
                ) : (
                  <div className="rounded-card border border-line bg-surface px-3 py-3 text-sm text-muted">
                    Search and charting still work even when this symbol has no currently active stored signals.
                  </div>
                )}
              </div>
            </section>
          </div>
        </div>
      ) : null}
    </div>
  );
}

function MetricCard({
  label,
  value,
  tone,
  note,
}: {
  label: string;
  value: string;
  tone: string;
  note?: string;
}) {
  return (
    <div className="rounded-card border border-line bg-surface px-3 py-2.5">
      <div className="text-2xs uppercase tracking-wide text-muted">{label}</div>
      <div className={`mt-1 font-mono text-sm font-semibold ${tone}`}>{value}</div>
      {note ? <div className="mt-1 text-[11px] leading-relaxed text-slate-500">{note}</div> : null}
    </div>
  );
}

function stateDurationLabel(timeframe: TickerAnalysis["timeframe"]) {
  if (timeframe === "1d") return "Days in current state";
  if (timeframe === "1w") return "Weeks in current state";
  return "Bars in current state";
}

function stateTone(state: string | null) {
  if (state === "bullish") return "bg-success/10 text-success";
  if (state === "neutral") return "bg-slate-500/20 text-slate-300";
  if (state === "bearish") return "bg-danger/10 text-danger";
  return "bg-surface text-muted";
}
