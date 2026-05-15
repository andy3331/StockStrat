"use client";

import Link from "next/link";
import { useState } from "react";
import { ArrowLeft, ChevronRight, FlaskConical, Gauge, ShieldAlert, SlidersHorizontal } from "lucide-react";

import { LocalTimeText } from "@/components/local-time-text";
import { StrategyToggleButton } from "@/components/strategy-toggle-button";
import { StrategyDetail } from "@/lib/types";

export function StrategyDetailPanel({ initialStrategy }: { initialStrategy: StrategyDetail }) {
  const [strategy, setStrategy] = useState(initialStrategy);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <Link
          href="/strategy-lab"
          className="inline-flex items-center gap-1.5 rounded-card px-2.5 py-1.5 text-sm text-muted transition-colors hover:bg-panel-hover hover:text-white"
        >
          <ArrowLeft className="h-4 w-4" />
          <span>Back</span>
        </Link>
        <div className="h-4 w-px bg-line" />
        <span className="text-2xs font-medium uppercase tracking-wider text-accent">{strategy.horizon}</span>
        <span className="rounded bg-surface px-2 py-0.5 text-2xs text-slate-400">{strategy.strategy_type.replaceAll("_", " ")}</span>
        {strategy.user_defined ? (
          <span className="rounded bg-warning/10 px-2 py-0.5 text-2xs uppercase tracking-wide text-warning">User defined</span>
        ) : null}
        <span className={`rounded px-2 py-0.5 text-2xs uppercase tracking-wide ${strategy.management_coverage === "normalized" ? "bg-success/10 text-success" : "bg-warning/10 text-warning"}`}>
          {strategy.management_coverage === "normalized" ? "Normalized management" : "Legacy management"}
        </span>
        <span className={`rounded px-2 py-0.5 text-2xs uppercase tracking-wide ${reliabilityTone(strategy.reliability_grade)}`}>
          {prettyDecision(strategy.reliability_grade)}
        </span>
      </div>

      <section className="rounded-card border border-line bg-ink-light p-4">
        <div className="flex flex-col gap-4 xl:flex-row xl:items-start xl:justify-between">
          <div className="max-w-3xl">
            <h1 className="text-2xl font-semibold text-white">{strategy.name}</h1>
            <p className="mt-2 text-sm leading-relaxed text-muted">{strategy.description}</p>
            <p className="mt-3 text-sm text-slate-300">{strategy.current_guidance}</p>
          </div>

          <StrategyToggleButton
            strategyId={strategy.id}
            initialEnabled={strategy.enabled}
            onChange={(enabled, guidance) => setStrategy((current) => ({ ...current, enabled, current_guidance: guidance }))}
          />
        </div>

        <div className="mt-4 grid gap-3 md:grid-cols-2 xl:grid-cols-4">
          <MetricCard label="Signals tracked" value={String(strategy.signals_count)} />
          <MetricCard label="Resolved samples" value={String(strategy.sample_size)} />
          <MetricCard label="Win rate" value={`${strategy.win_rate}%`} tone={strategy.win_rate >= 50 ? "positive" : "neutral"} />
          <MetricCard label="Average result spread" value={`${signed(strategy.avg_gain)} / ${strategy.avg_loss.toFixed(2)}%`} />
          <MetricCard label="Management" value={prettyDecision(strategy.management_coverage)} tone={strategy.management_coverage === "normalized" ? "positive" : "neutral"} />
          <MetricCard label="Reliability" value={prettyDecision(strategy.reliability_grade)} tone={reliabilityMetricTone(strategy.reliability_grade)} />
          <MetricCard label="Backtest model" value={prettyDecision(strategy.backtest_engine)} />
        </div>
      </section>

      <section className="grid gap-3 xl:grid-cols-[1.1fr_0.9fr]">
        <div className="rounded-card border border-line bg-ink-light p-4">
          <div className="flex items-center gap-2 text-xs uppercase tracking-[0.22em] text-accent">
            <SlidersHorizontal className="h-3.5 w-3.5" />
            <span>Setup rules</span>
          </div>
          <div className="mt-4 grid gap-4 lg:grid-cols-2">
            <DefinitionList title="Parameters" entries={strategy.parameters_json} />
            <WeightList title="Scoring weights" entries={strategy.weights_json} />
          </div>
        </div>

        <div className="space-y-3">
          <div className="rounded-card border border-line bg-ink-light p-4">
            <div className="flex items-center gap-2 text-xs uppercase tracking-[0.22em] text-accent">
              <Gauge className="h-3.5 w-3.5" />
              <span>Calibration</span>
            </div>
            {strategy.calibration ? (
              <div className="mt-4 space-y-3">
                <div className="grid gap-2 sm:grid-cols-2">
                  <MetricCard label="Model cohort" value={`v${strategy.calibration.weights_version}`} />
                  <MetricCard label="Calibration samples" value={String(strategy.calibration.sample_size)} />
                  <MetricCard label="Brier score" value={strategy.calibration.brier_score?.toFixed(3) ?? "-"} />
                  <MetricCard label="Status" value={strategy.calibration.is_valid ? "Valid" : "Not ready"} tone={strategy.calibration.is_valid ? "positive" : "neutral"} />
                </div>
                <div className="rounded-card border border-line bg-surface px-3 py-2 text-xs text-slate-300">
                  Fitted{" "}
                  {strategy.calibration.fitted_at ? (
                    <LocalTimeText iso={strategy.calibration.fitted_at} />
                  ) : (
                    <span className="text-muted">not available yet</span>
                  )}
                </div>
              </div>
            ) : (
              <div className="mt-4 rounded-card border border-line bg-surface px-3 py-3 text-sm text-muted">
                Calibration data is not available yet for this strategy cohort.
              </div>
            )}
          </div>

          <div className="rounded-card border border-line bg-ink-light p-4">
            <div className="flex items-center gap-2 text-xs uppercase tracking-[0.22em] text-accent">
              <Gauge className="h-3.5 w-3.5" />
              <span>Latest backtest</span>
            </div>
            {strategy.latest_backtest ? (
              <div className="mt-4 space-y-3">
                <div className="grid gap-2 sm:grid-cols-2">
                  <MetricCard label="Engine" value={prettyDecision(strategy.latest_backtest.engine)} tone={strategy.latest_backtest.engine === "decision_aware" ? "positive" : "neutral"} />
                  <MetricCard label="Signals" value={String(strategy.latest_backtest.total_signals)} />
                  <MetricCard label="Win rate" value={`${strategy.latest_backtest.win_rate.toFixed(2)}%`} tone={strategy.latest_backtest.win_rate >= 50 ? "positive" : "neutral"} />
                  <MetricCard label="Expectancy" value={strategy.latest_backtest.expectancy.toFixed(2)} tone={strategy.latest_backtest.expectancy >= 0 ? "positive" : "neutral"} />
                  <MetricCard label="Mgmt exits" value={`${strategy.latest_backtest.management_exit_rate.toFixed(2)}%`} tone="neutral" />
                  <MetricCard label="Hard mgmt exits" value={`${strategy.latest_backtest.hard_management_exit_rate.toFixed(2)}%`} tone="neutral" />
                  <MetricCard label="Soft mgmt exits" value={`${strategy.latest_backtest.soft_management_exit_rate.toFixed(2)}%`} tone="neutral" />
                  <MetricCard label="Early failures" value={`${strategy.latest_backtest.early_failure_rate.toFixed(2)}%`} tone={strategy.latest_backtest.early_failure_rate <= 35 ? "positive" : "neutral"} />
                  <MetricCard label="Capped setups" value={`${strategy.latest_backtest.capped_rate.toFixed(2)}%`} tone="neutral" />
                  <MetricCard label="WF test win rate" value={`${strategy.latest_backtest.mean_test_win_rate.toFixed(2)}%`} tone={strategy.latest_backtest.mean_test_win_rate >= 50 ? "positive" : "neutral"} />
                  <MetricCard label="WF test expectancy" value={strategy.latest_backtest.mean_test_expectancy.toFixed(2)} tone={strategy.latest_backtest.mean_test_expectancy > 0 ? "positive" : "neutral"} />
                </div>
                <div className="rounded-card border border-line bg-surface px-3 py-2 text-xs text-slate-300">
                  Run{" "}
                  {strategy.latest_backtest.run_time ? (
                    <LocalTimeText iso={strategy.latest_backtest.run_time} />
                  ) : (
                    <span className="text-muted">time unavailable</span>
                  )}
                </div>
              </div>
            ) : (
              <div className="mt-4 rounded-card border border-line bg-surface px-3 py-3 text-sm text-muted">
                No persisted backtest run has been recorded for this strategy yet.
              </div>
            )}
          </div>

          <div
            className={`rounded-card border p-4 ${
              strategy.below_threshold
                ? "border-danger/20 bg-danger/5"
                : "border-accent/15 bg-accent/5"
            }`}
          >
            <div className={`flex items-center gap-2 text-xs uppercase tracking-[0.22em] ${strategy.below_threshold ? "text-danger" : "text-accent"}`}>
              <ShieldAlert className="h-3.5 w-3.5" />
              <span>Guardrail state</span>
            </div>
            <p className={`mt-2 text-sm ${strategy.below_threshold ? "text-danger" : "text-slate-200"}`}>
              {strategy.below_threshold ? "This strategy is below the current floor." : "This strategy is currently within its guardrails."}
            </p>
            <p className="mt-1 text-xs text-muted">{strategy.current_guidance}</p>
            <p className="mt-2 text-xs text-slate-400">{strategy.reliability_reason}</p>
          </div>
        </div>
      </section>

      <section className="rounded-card border border-line bg-ink-light p-4">
        <div className="flex items-center gap-2 text-xs uppercase tracking-[0.22em] text-accent">
          <FlaskConical className="h-3.5 w-3.5" />
          <span>Recent samples</span>
        </div>
        <p className="mt-2 text-sm text-muted">
          These are recent alerts generated by this strategy. Open any sample to inspect the trade plan, live management state, and final outcome details.
        </p>

        <div className="mt-4 overflow-x-auto">
          <table className="data-table w-full">
            <thead>
              <tr>
                <th className="px-3 py-2 text-left text-xs font-medium text-muted">Symbol</th>
                <th className="px-3 py-2 text-left text-xs font-medium text-muted">Signal time</th>
                <th className="px-3 py-2 text-left text-xs font-medium text-muted">Score</th>
                <th className="px-3 py-2 text-left text-xs font-medium text-muted">Status</th>
                <th className="px-3 py-2 text-left text-xs font-medium text-muted">Management</th>
                <th className="px-3 py-2 text-left text-xs font-medium text-muted">Open</th>
              </tr>
            </thead>
            <tbody>
              {strategy.recent_samples.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-3 py-6 text-center text-sm text-muted">
                    No samples have been recorded for this strategy yet.
                  </td>
                </tr>
              ) : (
                strategy.recent_samples.map((sample) => (
                  <tr key={sample.id} className="border-b border-line transition hover:bg-panel-hover">
                    <td className="px-3 py-2">
                      <Link href={`/signals/${sample.id}`} className="font-mono text-sm font-semibold text-white hover:text-accent">
                        {sample.symbol}
                      </Link>
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-xs text-muted">
                      <LocalTimeText iso={sample.signal_time} />
                    </td>
                    <td className="px-3 py-2 font-mono text-sm text-white tabular-nums">{sample.confidence.toFixed(0)}</td>
                    <td className="px-3 py-2">
                      <span className={`inline-block rounded px-1.5 py-0.5 text-2xs font-medium ${statusTone(sample.status)}`}>
                        {sample.status.replaceAll("_", " ")}
                      </span>
                      <div className="mt-1 flex flex-wrap gap-1">
                        <span className={`inline-block rounded px-1.5 py-0.5 text-[10px] font-medium ${decisionTone(sample.strategy_decision.confidence_label)}`}>
                          {prettyDecision(sample.strategy_decision.confidence_label)}
                        </span>
                        <span className="inline-block rounded border border-line bg-surface px-1.5 py-0.5 text-[10px] text-muted">
                          {prettyDecision(sample.strategy_decision.trade_state)}
                        </span>
                      </div>
                    </td>
                    <td className="px-3 py-2 text-xs text-slate-300">
                      <div className="font-medium text-white">{sample.management_summary}</div>
                      <div className="mt-0.5 text-muted">
                        {prettyDecision(sample.strategy_decision.suggested_action)}
                        {sample.strategy_decision.entry_quality ? ` · ${prettyDecision(sample.strategy_decision.entry_quality)}` : ""}
                      </div>
                    </td>
                    <td className="px-3 py-2">
                      <Link href={`/signals/${sample.id}`} className="inline-flex items-center gap-1 text-sm text-accent">
                        <span>Detail</span>
                        <ChevronRight className="h-4 w-4" />
                      </Link>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

function DefinitionList({
  title,
  entries,
}: {
  title: string;
  entries: Record<string, unknown>;
}) {
  return (
    <div className="rounded-card border border-line bg-surface p-3">
      <div className="text-sm font-medium text-white">{title}</div>
      <div className="mt-3 space-y-2">
        {Object.entries(entries).map(([key, value]) => (
          <div key={key} className="flex items-start justify-between gap-3 border-b border-line/60 pb-2 text-xs last:border-b-0 last:pb-0">
            <span className="text-muted capitalize">{key.replaceAll("_", " ")}</span>
            <span className="max-w-[55%] text-right font-mono text-slate-200">{formatValue(value)}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function WeightList({
  title,
  entries,
}: {
  title: string;
  entries: Record<string, number>;
}) {
  const maxWeight = Math.max(...Object.values(entries), 1);

  return (
    <div className="rounded-card border border-line bg-surface p-3">
      <div className="text-sm font-medium text-white">{title}</div>
      <div className="mt-3 space-y-2">
        {Object.entries(entries)
          .sort((a, b) => b[1] - a[1])
          .map(([key, value]) => (
            <div key={key}>
              <div className="mb-1 flex items-center justify-between text-xs">
                <span className="capitalize text-muted">{key.replaceAll("_", " ")}</span>
                <span className="font-mono text-white">{value}</span>
              </div>
              <div className="h-1.5 overflow-hidden rounded-full bg-ink">
                <div className="h-full rounded-full bg-accent/70" style={{ width: `${(value / maxWeight) * 100}%` }} />
              </div>
            </div>
          ))}
      </div>
    </div>
  );
}

function MetricCard({
  label,
  value,
  tone = "default",
}: {
  label: string;
  value: string;
  tone?: "default" | "positive" | "neutral";
}) {
  const toneClass =
    tone === "positive"
      ? "text-success"
      : tone === "neutral"
        ? "text-slate-200"
        : "text-white";

  return (
    <div className="rounded-card border border-line bg-surface px-3 py-2">
      <div className="text-2xs text-muted">{label}</div>
      <div className={`mt-0.5 font-mono text-sm font-semibold tabular-nums ${toneClass}`}>{value}</div>
    </div>
  );
}

function formatValue(value: unknown) {
  if (Array.isArray(value)) return value.join(", ");
  if (typeof value === "boolean") return value ? "true" : "false";
  if (typeof value === "number") return Number.isInteger(value) ? String(value) : value.toFixed(2);
  if (value === null || value === undefined) return "-";
  return String(value);
}

function signed(value: number) {
  return value > 0 ? `+${value.toFixed(2)}%` : `${value.toFixed(2)}%`;
}

function statusTone(status: string) {
  if (status === "open") return "border border-accent/20 bg-accent/10 text-accent";
  if (status === "target_hit") return "border border-success/20 bg-success/10 text-success";
  if (status === "stopped") return "border border-danger/20 bg-danger/10 text-danger";
  if (status === "invalidated") return "border border-warning/20 bg-warning/10 text-warning";
  return "border border-line bg-surface text-muted";
}

function prettyDecision(value: string) {
  return value.replaceAll("_", " ");
}

function decisionTone(label: string) {
  if (label === "elite") return "border border-success/20 bg-success/10 text-success";
  if (label === "strong") return "border border-accent/20 bg-accent/10 text-accent";
  if (label === "acceptable") return "border border-warning/20 bg-warning/10 text-warning";
  if (label === "weak" || label === "avoid") return "border border-danger/20 bg-danger/10 text-danger";
  return "border border-line bg-surface text-muted";
}

function reliabilityTone(label: string) {
  if (label === "live_paper_validated") return "bg-success/15 text-success";
  if (label === "walk_forward_validated") return "bg-success/10 text-success";
  if (label === "backtested") return "bg-accent/10 text-accent";
  if (label === "logic_validated") return "bg-warning/10 text-warning";
  return "bg-warning/10 text-warning";
}

function reliabilityMetricTone(label: string): "default" | "positive" | "neutral" {
  if (label === "live_paper_validated" || label === "walk_forward_validated") return "positive";
  if (label === "backtested" || label === "logic_validated") return "neutral";
  return "default";
}
