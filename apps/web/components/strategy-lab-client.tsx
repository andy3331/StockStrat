"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { BellRing, ChevronRight, Clock3, Layers3, ShieldCheck } from "lucide-react";

import { SectionHeader } from "@/components/section-header";
import { StrategyToggleButton } from "@/components/strategy-toggle-button";
import { StrategyDefinition, StrategyScheduleResponse } from "@/lib/types";

export function StrategyLabClient({
  initialStrategies,
  schedule,
}: {
  initialStrategies: StrategyDefinition[];
  schedule: StrategyScheduleResponse;
}) {
  const [strategies, setStrategies] = useState(initialStrategies);

  const enabledCount = useMemo(
    () => strategies.filter((strategy) => strategy.enabled).length,
    [strategies],
  );

  function updateStrategyState(id: number, enabled: boolean, guidance: string) {
    setStrategies((current) =>
      current.map((strategy) =>
        strategy.id === id
          ? { ...strategy, enabled, current_guidance: guidance }
          : strategy,
      ),
    );
  }

  return (
    <div className="space-y-4">
      <SectionHeader
        eyebrow="Strategies"
        title="Strategy configuration"
        description="Open each strategy to inspect its playbook, sample alerts, and live performance. Manual enable and disable controls are applied immediately."
      />

      <section className="grid gap-3 xl:grid-cols-[1.45fr_0.9fr]">
        <div className="rounded-card border border-line bg-ink-light p-4">
          <div className="flex items-start justify-between gap-3">
            <div>
              <div className="flex items-center gap-2 text-xs uppercase tracking-[0.22em] text-accent">
                <Clock3 className="h-3.5 w-3.5" />
                <span>Automatic cadence</span>
              </div>
              <h3 className="mt-2 text-base font-semibold text-white">Scans and learning run on a schedule</h3>
              <p className="mt-1 max-w-2xl text-sm text-muted">
                The app scans automatically during the trading day and refreshes outcome tracking every five minutes. These jobs run in <span className="text-white">{schedule.timezone}</span>.
              </p>
            </div>
            <div className="rounded-card border border-line bg-surface px-3 py-2 text-right">
              <div className="text-2xs text-muted">Live strategies</div>
              <div className="mt-1 font-mono text-lg font-semibold text-white">{enabledCount}/{strategies.length}</div>
            </div>
          </div>

          <div className="mt-4 grid gap-2 md:grid-cols-2 xl:grid-cols-3">
            {schedule.items.map((item) => (
              <div key={item.job_id} className="rounded-card border border-line bg-surface px-3 py-3">
                <div className="text-sm font-medium text-white">{item.label}</div>
                <div className="mt-1 text-xs text-accent">{item.cadence}</div>
                <p className="mt-2 text-2xs leading-relaxed text-muted">{item.next_run_hint}</p>
              </div>
            ))}
          </div>
        </div>

        <div className="rounded-card border border-line bg-ink-light p-4">
          <div className="flex items-center gap-2 text-xs uppercase tracking-[0.22em] text-warning">
            <BellRing className="h-3.5 w-3.5" />
            <span>Alerts</span>
          </div>
          <h3 className="mt-2 text-base font-semibold text-white">Browser alerts are available locally</h3>
          <p className="mt-1 text-sm text-muted">
            Use the bell in the top-right corner to allow browser notifications and review newly triggered signals. Alerts are scoped to this browser and poll for fresh open signals every minute.
          </p>
          <div className="mt-4 space-y-2">
            <div className="rounded-card border border-line bg-surface px-3 py-2 text-sm text-slate-300">
              <span className="font-medium text-white">In-app tray:</span> keeps a clean recent-trigger feed inside the app.
            </div>
            <div className="rounded-card border border-line bg-surface px-3 py-2 text-sm text-slate-300">
              <span className="font-medium text-white">Browser popups:</span> optional, only after you grant permission.
            </div>
          </div>
        </div>
      </section>

      <div className="grid gap-3 xl:grid-cols-2">
        {strategies.map((strategy) => (
          <Link
            key={strategy.id}
            href={`/strategy-lab/${strategy.id}`}
            className={`group rounded-card border bg-ink-light p-4 transition hover:border-accent/30 hover:bg-panel-hover ${
              strategy.enabled ? "border-line" : "border-danger/20 opacity-90"
            }`}
          >
            {!strategy.enabled ? (
              <div className="mb-3 rounded border border-danger/20 bg-danger/5 px-3 py-2 text-xs text-danger">
                <span className="font-semibold">Disabled</span>
                <span className="ml-1.5 text-danger/70">{strategy.current_guidance}</span>
              </div>
            ) : null}

            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-sm font-semibold text-white">{strategy.name}</h3>
                  <span className="rounded bg-surface px-1.5 py-0.5 text-2xs text-muted">{strategy.horizon}</span>
                  <span className="rounded bg-surface px-1.5 py-0.5 text-2xs text-slate-400">{prettyLabel(strategy.strategy_type)}</span>
                  {strategy.user_defined ? (
                    <span className="rounded bg-warning/10 px-1.5 py-0.5 text-2xs uppercase tracking-wide text-warning">User defined</span>
                  ) : null}
                  <span className={`rounded px-1.5 py-0.5 text-2xs uppercase tracking-wide ${coverageTone(strategy.management_coverage)}`}>
                    {strategy.management_coverage === "normalized" ? "Normalized management" : "Legacy management"}
                  </span>
                  <span className={`rounded px-1.5 py-0.5 text-2xs uppercase tracking-wide ${reliabilityTone(strategy.reliability_grade)}`}>
                    {prettyLabel(strategy.reliability_grade)}
                  </span>
                </div>
                <p className="mt-1 text-xs text-muted line-clamp-2">{strategy.description}</p>
                <p className="mt-1.5 text-xs text-slate-400">{strategy.current_guidance}</p>
                <p className="mt-1 text-2xs text-slate-500 line-clamp-2">{strategy.reliability_reason}</p>
              </div>

              <div onClick={(event) => event.preventDefault()}>
                <StrategyToggleButton
                  strategyId={strategy.id}
                  initialEnabled={strategy.enabled}
                  onChange={(enabled, guidance) => updateStrategyState(strategy.id, enabled, guidance)}
                />
              </div>
            </div>

            <div className="mt-3 grid grid-cols-2 gap-2">
              <MetricCard label="Win rate" value={`${strategy.win_rate}%`} />
              <MetricCard label="Samples" value={String(strategy.sample_size)} />
              <MetricCard label="Management" value={prettyLabel(strategy.management_coverage)} />
              <MetricCard label="Backtest model" value={prettyLabel(strategy.backtest_engine)} />
            </div>

            <div className="mt-3 rounded-card border border-line bg-surface p-3">
              <div className="mb-2 flex items-center gap-2 text-2xs font-medium text-muted">
                <Layers3 className="h-3 w-3" />
                <span>Weight profile</span>
              </div>
              <div className="space-y-1.5">
                {Object.entries(strategy.weights_json)
                  .sort((a, b) => b[1] - a[1])
                  .slice(0, 5)
                  .map(([key, value]) => {
                    const maxWeight = Math.max(...Object.values(strategy.weights_json), 1);
                    return (
                      <div key={key} className="flex items-center gap-2">
                        <span className="w-24 truncate text-2xs capitalize text-muted">{key.replaceAll("_", " ")}</span>
                        <div className="relative h-1.5 flex-1 overflow-hidden rounded-full bg-ink">
                          <div className="absolute inset-y-0 left-0 rounded-full bg-accent/40" style={{ width: `${(value / maxWeight) * 100}%` }} />
                        </div>
                        <span className="w-6 text-right font-mono text-2xs text-white tabular-nums">{value}</span>
                      </div>
                    );
                  })}
              </div>
            </div>

            <div className="mt-3 flex items-center justify-between gap-3">
              <div
                className={`rounded-card border px-3 py-2 text-2xs ${
                  strategy.below_threshold
                    ? "border-danger/20 bg-danger/5 text-danger"
                    : "border-accent/15 bg-accent/5 text-accent"
                }`}
              >
                <div className="flex items-center gap-1.5">
                  <ShieldCheck className="h-3 w-3" />
                  <span>{strategy.below_threshold ? "Below floor - review calibration" : "Within guardrails"}</span>
                </div>
              </div>

              <div className="inline-flex items-center gap-1 text-sm text-accent">
                <span>Open strategy</span>
                <ChevronRight className="h-4 w-4 transition group-hover:translate-x-0.5" />
              </div>
            </div>
          </Link>
        ))}
      </div>
    </div>
  );
}

function MetricCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-card border border-line bg-surface px-3 py-2">
      <div className="text-2xs text-muted">{label}</div>
      <div className="mt-0.5 font-mono text-sm font-semibold text-white tabular-nums">{value}</div>
    </div>
  );
}

function prettyLabel(value: string) {
  return value.replaceAll("_", " ");
}

function coverageTone(value: string) {
  if (value === "normalized") return "bg-success/10 text-success";
  return "bg-warning/10 text-warning";
}

function reliabilityTone(value: string) {
  if (value === "live_paper_validated") return "bg-success/15 text-success";
  if (value === "walk_forward_validated") return "bg-success/10 text-success";
  if (value === "backtested") return "bg-accent/10 text-accent";
  if (value === "logic_validated") return "bg-warning/10 text-warning";
  return "bg-warning/10 text-warning";
}
