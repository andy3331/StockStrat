"use client";

import type { ReactNode } from "react";
import { useState } from "react";
import { Eye, EyeOff } from "lucide-react";

import { LocalTimeText } from "@/components/local-time-text";
import { SignalDetailChart } from "@/components/signal-detail-chart";
import { ScoreBreakdown } from "@/components/score-breakdown";
import { api } from "@/lib/api";
import { SignalDetail } from "@/lib/types";
import { confidenceTone } from "@/lib/utils";

export function SignalDetailView({ initialSignal }: { initialSignal: SignalDetail }) {
  const [signal, setSignal] = useState(initialSignal);
  const [refreshing, setRefreshing] = useState(false);
  const [watching, setWatching] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const playbitState =
    typeof signal.feature_snapshot?.playbit_state === "string"
      ? signal.feature_snapshot.playbit_state
      : null;

  const handleRefresh = async () => {
    setRefreshing(true);
    try {
      const refreshed = await api.refreshSignal(String(signal.id));
      setSignal(refreshed);
      setMessage(
        refreshed.confirmation_state === "increasing"
          ? `Strengthening (+${(refreshed.confidence_delta ?? 0).toFixed(1)})`
          : refreshed.confirmation_state === "decreasing"
            ? `Weakening (${(refreshed.confidence_delta ?? 0).toFixed(1)})`
            : "Steady"
      );
    } catch {
      setMessage("Refresh failed.");
    } finally {
      setRefreshing(false);
    }
  };

  const handleWatchToggle = async () => {
    setWatching(true);
    try {
      if (signal.watched) {
        await api.unwatchSignal(String(signal.id));
        setSignal((current) => ({ ...current, watched: false, watched_at: null }));
        setMessage("Removed from watchlist.");
      } else {
        const result = await api.watchSignal(String(signal.id));
        setSignal((current) => ({ ...current, watched: true, watched_at: result.watched_at }));
        setMessage("Added to watchlist.");
      }
    } catch {
      setMessage("Watchlist update failed.");
    } finally {
      setWatching(false);
    }
  };

  return (
    <div className="grid gap-3 xl:grid-cols-[minmax(0,1.3fr)_380px]">
      {/* Main column */}
      <div className="space-y-3">
        {/* Summary header */}
        <div className="rounded-card border border-line bg-ink-light p-4">
          <div className="flex items-start justify-between gap-4">
            <div>
              <div className="flex items-center gap-2">
                <span className="font-mono text-2xl font-bold text-white">{signal.symbol}</span>
                <span className="rounded bg-surface px-1.5 py-0.5 text-2xs text-muted">{signal.strategy}</span>
                <span className={`rounded px-1.5 py-0.5 text-2xs ${signal.data_source === "alpaca" ? "bg-success/10 text-success" : "bg-warning/10 text-warning"}`}>
                  {signal.data_source}
                </span>
              </div>
              <div className="mt-1 text-xs text-muted"><LocalTimeText iso={signal.signal_time} /></div>

              <div className="mt-3 flex flex-wrap gap-1.5">
                <Pill tone={signal.hard_invalidation ? "danger" : signal.signal_active ? signal.trade_plan.is_too_late ? "warning" : "success" : "warning"}>
                  {signal.hard_invalidation
                    ? "Invalidated"
                    : signal.action_state === "watchlist"
                      ? "Watchlist"
                      : signal.signal_active
                        ? signal.trade_plan.is_too_late
                          ? "Extended"
                          : "Actionable"
                        : "Not a fresh entry"}
                </Pill>
                <Pill tone={signal.confirmation_state === "increasing" ? "success" : signal.confirmation_state === "decreasing" ? "warning" : "neutral"}>
                  {signal.confirmation_state === "increasing" ? "Strengthening" : signal.confirmation_state === "decreasing" ? "Weakening" : "Steady"}
                </Pill>
                {signal.is_stale ? <Pill tone="danger">Stale</Pill> : null}
                <Pill tone={managementTone(signal.management_state)}>
                  {signal.management_state.replaceAll("_", " ")}
                </Pill>
                <Pill tone={decisionTone(signal.strategy_decision.confidence_label)}>
                  {prettyDecision(signal.strategy_decision.confidence_label)}
                </Pill>
                <Pill tone={decisionTone(signal.strategy_decision.trade_state)}>
                  {prettyDecision(signal.strategy_decision.trade_state)}
                </Pill>
                {playbitState ? (
                  <Pill tone={playbitTone(playbitState)}>
                    PlayBit {playbitState}
                  </Pill>
                ) : null}
              </div>
            </div>

            <div className="text-right">
              <div className={`font-mono text-3xl font-bold tabular-nums ${confidenceTone(signal.confidence)}`}>
                {signal.confidence.toFixed(0)}
              </div>
              <div className="mt-0.5 text-2xs text-muted">
                {signal.is_calibrated ? "calibrated" : "raw"}
                {signal.raw_score != null && signal.is_calibrated ? ` (${signal.raw_score.toFixed(0)})` : ""}
              </div>
              <div className="mt-3">
                <button
                  type="button"
                  onClick={handleWatchToggle}
                  disabled={watching}
                  className="inline-flex items-center gap-1 rounded-card bg-surface px-3 py-1.5 text-xs font-medium text-muted transition hover:bg-panel-hover hover:text-white disabled:opacity-50"
                >
                  {signal.watched ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                  {signal.watched ? "Unwatch" : "Watch"}
                </button>
              </div>
            </div>
          </div>

          <div className="mt-4 grid grid-cols-4 gap-2">
            <Metric label="Entry" value={signal.entry.toFixed(2)} className="text-accent" />
            <Metric label="Stop" value={signal.stop.toFixed(2)} className="text-danger" />
            <Metric label="Target" value={signal.target1.toFixed(2)} className="text-success" />
            <Metric label="R:R" value={`${signal.risk_reward.toFixed(1)}:1`} className="text-white" />
          </div>
        </div>

        {/* Trade plan */}
        <div className={`rounded-card border p-4 ${signal.outcome_details || !signal.signal_active || signal.hard_invalidation ? "border-line bg-surface" : signal.trade_plan.is_too_late ? "border-warning/15 bg-warning/5" : "border-success/15 bg-success/5"}`}>
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-2xs font-medium uppercase tracking-wide text-muted">
                {signal.outcome_details || !signal.signal_active || signal.hard_invalidation ? "Original setup plan" : "Trade plan"}
              </p>
              <p className="mt-1 text-sm font-medium text-white">{signal.trade_plan.summary}</p>
              <p className="mt-1 text-xs text-muted">
                {signal.trade_plan.reference_label}: {signal.trade_plan.reference_value.toFixed(2)} | Remaining {signal.trade_plan.remaining_reward_to_risk.toFixed(1)}:1
              </p>
            </div>
            <button
              type="button"
              onClick={handleRefresh}
              disabled={refreshing}
              className="shrink-0 rounded-card bg-surface px-3 py-1.5 text-xs font-medium text-muted hover:text-white transition disabled:opacity-50"
            >
              {refreshing ? "..." : "Refresh"}
            </button>
          </div>
          {message ? <p className="mt-2 text-2xs text-muted">{message}</p> : null}
        </div>

        {signal.outcome_details ? (
          <div className={`rounded-card border p-4 ${resolutionTone(signal.outcome_details.realized_pnl_pct)}`}>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <p className="text-2xs font-medium uppercase tracking-wide text-muted">Close event</p>
                <p className="mt-1 text-sm font-medium text-white">{signal.outcome_details.exit_summary}</p>
                <p className="mt-1 text-xs text-slate-300">{signal.outcome_details.close_trigger}</p>
              </div>
              <div className="text-right text-xs text-muted">
                <div>{signal.outcome_details.exit_reason_label ?? signal.outcome_details.outcome_label}</div>
                {signal.outcome_details.exit_time ? (
                  <div className="mt-1">
                    <LocalTimeText iso={signal.outcome_details.exit_time} />
                  </div>
                ) : null}
              </div>
            </div>
            <div className="mt-3 grid grid-cols-2 gap-2 lg:grid-cols-5">
              <Metric
                label="Result"
                value={formatPercent(signal.outcome_details.realized_pnl_pct)}
                className={resultClass(signal.outcome_details.realized_pnl_pct)}
              />
              <Metric
                label="Exit price"
                value={signal.outcome_details.exit_price != null ? signal.outcome_details.exit_price.toFixed(2) : "-"}
                className="text-white"
              />
              <Metric
                label="Held"
                value={formatHeldBars(signal.outcome_details.held_bars, signal.timeframe)}
                className="text-white"
              />
              <Metric
                label="Best path"
                value={formatPercent(signal.outcome_details.max_gain_pct)}
                className="text-success"
              />
              <Metric
                label="Worst path"
                value={formatPercent(signal.outcome_details.max_loss_pct)}
                className="text-danger"
              />
            </div>
            {signal.outcome_details.was_partial ? (
              <p className="mt-2 text-2xs text-muted">
                Partial logic was used here: target 1 was tagged before the final exit, so the realized result is blended.
              </p>
            ) : null}
          </div>
        ) : null}

        <div className={`rounded-card border p-4 ${managementPanelTone(signal.management_state)}`}>
          <div className="flex items-center justify-between gap-3">
            <div>
              <p className="text-2xs font-medium uppercase tracking-wide text-muted">Live management</p>
              <p className="mt-1 text-sm font-medium text-white">{signal.management_summary}</p>
              <p className="mt-1 text-xs text-muted">
                Recommended action: <span className="text-white">{prettyAction(signal.recommended_action)}</span>
              </p>
            </div>
            {signal.watched_at ? (
              <span className="text-2xs text-muted">Watching since <LocalTimeText iso={signal.watched_at} /></span>
            ) : null}
          </div>
          {signal.management_trigger ? (
            <div className="mt-3 rounded-card border border-line bg-surface px-3 py-2">
              <p className="text-2xs font-medium uppercase tracking-wide text-muted">Rule fired</p>
              <p className="mt-1 text-sm font-medium text-white">{signal.management_trigger.title}</p>
              <p className="mt-1 text-xs text-slate-300">{signal.management_trigger.detail}</p>
            </div>
          ) : null}
          {signal.invalidation_evidence.length > 0 ? (
            <div className="mt-3 space-y-1.5">
              <p className="text-2xs font-medium uppercase tracking-wide text-muted">Invalidation evidence</p>
              {signal.invalidation_evidence.map((item) => (
                <p key={item} className="flex gap-1.5 text-xs text-slate-300">
                  <span className="text-danger">&#x2022;</span><span>{item}</span>
                </p>
              ))}
            </div>
          ) : null}
          {signal.trigger_failures.length > 0 ? (
            <div className="mt-3 space-y-1.5">
              <p className="text-2xs font-medium uppercase tracking-wide text-muted">Why it is no longer a fresh entry</p>
              {signal.trigger_failures.map((item) => (
                <p key={item} className="flex gap-1.5 text-xs text-slate-300">
                  <span className="text-warning">&#x2022;</span><span>{item}</span>
                </p>
              ))}
            </div>
          ) : null}
        </div>

        <Panel title="Normalized decision">
          <div className="grid grid-cols-2 gap-2">
            <Metric label="Trade state" value={prettyDecision(signal.strategy_decision.trade_state)} className="text-white" />
            <Metric label="Action" value={prettyDecision(signal.strategy_decision.suggested_action)} className="text-white" />
            <Metric label="Entry quality" value={prettyDecision(signal.strategy_decision.entry_quality ?? "unknown")} className="text-white" />
            <Metric
              label="Decision score"
              value={`${signal.strategy_decision.confidence_score.toFixed(0)}`}
              className={confidenceTone(signal.strategy_decision.confidence_score)}
            />
            <Metric label="Setup quality" value={signal.strategy_decision.setup_quality_score.toFixed(0)} className="text-white" />
            <Metric label="Trade quality" value={signal.strategy_decision.trade_quality_score.toFixed(0)} className="text-white" />
          </div>
          <p className="pt-2 text-xs text-slate-300">{signal.strategy_decision.explanation.summary}</p>
          <div className="space-y-1 pt-2">
            {signal.strategy_decision.explanation.why_actionable_or_not.map((item) => (
              <p key={item} className="flex gap-1.5 text-xs text-slate-300">
                <span className="text-muted">&#x2022;</span><span>{item}</span>
              </p>
            ))}
          </div>
          {signal.strategy_decision.confidence_caps.length ? (
            <div className="space-y-1 pt-2">
              <p className="text-2xs font-medium uppercase tracking-wide text-muted">Confidence caps</p>
              {signal.strategy_decision.confidence_caps.map((cap) => (
                <p key={`${cap.cap}-${cap.reason}`} className="flex gap-1.5 text-xs text-warning">
                  <span>&#x2022;</span><span>Cap {cap.cap}: {cap.reason}</span>
                </p>
              ))}
            </div>
          ) : null}
        </Panel>

        {/* Chart */}
        <div className="rounded-card border border-line bg-ink-light p-4">
          <p className="text-2xs font-medium text-muted mb-3">Chart context</p>
          <SignalDetailChart
            data={signal.chart_series}
            entry={signal.entry}
            stop={signal.stop}
            target={signal.target1}
            indicatorLines={signal.chart_overlays.indicator_lines}
            thresholdOverlays={signal.chart_overlays.threshold_overlays}
            entryZoneLow={signal.chart_overlays.entry_zone_low}
            entryZoneHigh={signal.chart_overlays.entry_zone_high}
            timeframe={signal.timeframe}
            signalTime={signal.signal_time}
            exitTime={signal.outcome_details?.exit_time ?? null}
          />
        </div>

        {/* Reasoning + Invalidation */}
        <div className="grid gap-3 lg:grid-cols-2">
          <Panel title="Why this triggered">
            {signal.reasoning.map((r) => (
              <p key={r} className="flex gap-1.5 text-xs text-slate-300">
                <span className="text-muted">&#x2022;</span><span>{r}</span>
              </p>
            ))}
          </Panel>
          <Panel title="Invalidation">
            {signal.invalidation_conditions.map((item) => (
              <p key={item} className="flex gap-1.5 text-xs text-slate-300">
                <span className="text-danger">&#x2022;</span><span>{item}</span>
              </p>
            ))}
          </Panel>
        </div>
      </div>

      {/* Right sidebar */}
      <div className="space-y-3">
        <Panel title="Guidance">
          {[...signal.management_guidance].map((item) => (
            <p key={item} className="flex gap-1.5 text-xs text-slate-300">
              <span className="text-muted">&#x2022;</span><span>{item}</span>
            </p>
          ))}
        </Panel>

        <Panel title="Target semantics">
          {signal.strategy_decision.targets.map((target, index) => (
            <div key={`${target.price}-${target.type}-${index}`} className="rounded-card border border-line bg-surface px-3 py-2">
              <div className="flex items-center justify-between gap-3">
                <div className="text-sm font-medium text-white">
                  T{index + 1} {target.price.toFixed(2)}
                </div>
                <div className="text-2xs text-muted">
                  {prettyDecision(target.type)}
                  {target.r_multiple != null ? ` · ${target.r_multiple.toFixed(2)}R` : ""}
                </div>
              </div>
              <p className="mt-1 text-xs text-slate-300">{target.reason}</p>
            </div>
          ))}
        </Panel>

        {signal.suggested_position_size_pct != null ? (
          <div className="rounded-card border border-accent/15 bg-accent/5 p-3">
            <p className="text-2xs font-medium text-muted">Position sizing (1% risk)</p>
            <p className="mt-1 font-mono text-lg font-bold text-accent">{signal.suggested_position_size_pct.toFixed(1)}%</p>
            <p className="mt-0.5 text-2xs text-muted">of account · capped 10%</p>
          </div>
        ) : null}

        <Panel title="Indicators">
          <div className="grid grid-cols-2 gap-2">
            {signal.indicator_summary.map((item) => (
              <Metric key={item.label} label={item.label} value={item.value.toFixed(2)} className="text-white" />
            ))}
          </div>
        </Panel>

        <Panel title="Score breakdown">
          <ScoreBreakdown breakdown={signal.score_breakdown} />
        </Panel>

        <Panel title="Backtest">
          <div className="grid grid-cols-3 gap-2">
            <Metric label="Sample" value={String(signal.backtest_summary.sampleSize)} className="text-white" />
            <Metric label="Win %" value={`${signal.backtest_summary.winRate}%`} className="text-white" />
            <Metric label="E[R]" value={signal.backtest_summary.expectancy.toFixed(2)} className="text-white" />
          </div>
        </Panel>

        <Panel title="Similar signals">
          <div className="space-y-1.5">
            {signal.similar_historical_signals.map((item) => (
              <div
                key={`${item.date}-${item.outcome}`}
                className="flex items-center justify-between rounded bg-ink-light px-3 py-2 text-xs"
              >
                <span className="text-muted">{item.date}</span>
                <span className="font-mono text-white">{item.confidence.toFixed(0)}</span>
                <span className={item.outcome === "target_hit" ? "text-success" : "text-danger"}>
                  {item.outcome.replace("_", " ")}
                </span>
              </div>
            ))}
          </div>
        </Panel>
      </div>
    </div>
  );
}

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="rounded-card border border-line bg-ink-light p-3">
      <p className="text-2xs font-medium text-muted mb-2">{title}</p>
      <div className="space-y-1">{children}</div>
    </div>
  );
}

function Metric({ label, value, className }: { label: string; value: string; className?: string }) {
  return (
    <div className="rounded-card border border-line bg-surface px-2.5 py-2">
      <div className="text-2xs text-muted">{label}</div>
      <div className={`mt-0.5 font-mono text-sm font-semibold tabular-nums ${className ?? "text-white"}`}>{value}</div>
    </div>
  );
}

function Pill({ tone, children }: { tone: "success" | "warning" | "danger" | "neutral"; children: ReactNode }) {
  const styles = {
    success: "border-success/20 bg-success/8 text-success",
    warning: "border-warning/20 bg-warning/8 text-warning",
    danger: "border-danger/20 bg-danger/8 text-danger",
    neutral: "border-line bg-surface text-muted",
  };
  return (
    <span className={`rounded-full border px-2 py-0.5 text-2xs font-medium ${styles[tone]}`}>
      {children}
    </span>
  );
}

function managementTone(state: string): "success" | "warning" | "danger" | "neutral" {
  if (state === "healthy" || state === "closed_win" || state === "closed_gain") return "success";
  if (state === "at_risk" || state === "extended" || state === "stale") return "warning";
  if (state === "invalidated" || state === "closed_loss") return "danger";
  return "neutral";
}

function managementPanelTone(state: string) {
  if (state === "healthy" || state === "closed_win" || state === "closed_gain") return "border-success/15 bg-success/5";
  if (state === "at_risk" || state === "extended" || state === "stale") return "border-warning/15 bg-warning/5";
  if (state === "invalidated" || state === "closed_loss") return "border-danger/15 bg-danger/5";
  return "border-line bg-surface";
}

function prettyAction(value: string) {
  if (value === "tighten_stop") return "Tighten stop";
  return value.replaceAll("_", " ");
}

function formatPercent(value: number | null) {
  if (value == null) return "-";
  if (value > 0) return `+${value.toFixed(2)}%`;
  if (value < 0) return `${value.toFixed(2)}%`;
  return "0.00%";
}

function resultClass(value: number | null) {
  if (value == null) return "text-white";
  if (value > 0) return "text-success";
  if (value < 0) return "text-danger";
  return "text-white";
}

function formatHeldBars(value: number | null, timeframe: string | null) {
  if (value == null) return "-";
  if (!timeframe) return `${value} bars`;
  if (value === 1) return `1 ${timeframe} bar`;
  return `${value} ${timeframe} bars`;
}

function resolutionTone(value: number | null) {
  if (value == null) return "border-line bg-surface";
  if (value > 0) return "border-success/15 bg-success/5";
  if (value < 0) return "border-danger/15 bg-danger/5";
  return "border-line bg-surface";
}

function prettyDecision(value: string) {
  return value.replaceAll("_", " ");
}

function decisionTone(value: string): "success" | "warning" | "danger" | "neutral" {
  if (value === "elite" || value === "fresh_trigger" || value === "active_valid") return "success";
  if (value === "strong" || value === "acceptable" || value === "watchlist" || value === "thesis_at_risk" || value === "active_but_not_addable") return "warning";
  if (value === "weak" || value === "avoid" || value === "invalidated" || value === "exit_now") return "danger";
  return "neutral";
}

function playbitTone(value: string): "success" | "warning" | "danger" | "neutral" {
  if (value === "bullish") return "success";
  if (value === "neutral") return "warning";
  if (value === "bearish") return "danger";
  return "neutral";
}
