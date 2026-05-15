import Link from "next/link";
import { ChevronRight } from "lucide-react";

import { LocalTimeText } from "@/components/local-time-text";
import { Badge } from "@/components/ui/badge";
import { RankedSignal } from "@/lib/types";
import { confidenceTone } from "@/lib/utils";

export function SignalCard({ signal }: { signal: RankedSignal }) {
  return (
    <Link
      href={`/signals/${signal.id}`}
      className="group block border-b border-white/5 px-5 py-4 transition hover:bg-white/[0.03]"
    >
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.25fr)_minmax(420px,0.95fr)]">
        <div className="min-w-0">
          <div className="flex items-start justify-between gap-4">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <div className="text-2xl font-semibold tracking-tight text-white">{signal.symbol}</div>
                <Badge className="tracking-[0.12em]">{signal.strategy}</Badge>
                <Badge className={signal.data_source === "alpaca" ? "border-success/20 bg-success/10 text-success" : "border-warning/20 bg-warning/10 text-warning"}>
                  {signal.data_source}
                </Badge>
                {signal.is_stale ? <Badge className="border-danger/20 bg-danger/10 text-danger">stale</Badge> : null}
                <Badge className={actionabilityTone(signal.action_state)}>{actionabilityLabel(signal.action_state)}</Badge>
              </div>

              <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-500">
                <LocalTimeText iso={signal.signal_time} />
                <span>{signal.timeframe ?? "n/a"} bar</span>
                {signal.source_bar_time ? <LocalTimeText iso={signal.source_bar_time} /> : <span>unknown source bar</span>}
              </div>
            </div>

            <div className="shrink-0 text-right">
              <div className={`text-4xl font-semibold ${confidenceTone(signal.confidence)}`}>{signal.confidence.toFixed(0)}</div>
              <div className="text-[11px] uppercase tracking-[0.26em] text-slate-500">confidence</div>
            </div>
          </div>

          <div className="mt-4 grid gap-3 text-sm sm:grid-cols-2 xl:grid-cols-4">
            <InlineMetric label="Entry" value={signal.entry.toFixed(2)} tone="entry" />
            <InlineMetric label="Stop" value={signal.stop.toFixed(2)} tone="stop" />
            <InlineMetric label="Target 1" value={signal.target1.toFixed(2)} tone="target" />
            <InlineMetric label="R/R" value={signal.risk_reward.toFixed(2)} tone="default" />
          </div>

          <div className="mt-4 rounded-2xl border border-white/5 bg-white/[0.03] px-4 py-3">
            <div className="text-sm font-medium text-white">{actionabilitySummary(signal)}</div>
            <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-400">
              {signal.latest_market_price ? <span>Latest {signal.latest_market_price.toFixed(2)}</span> : null}
              {typeof signal.price_gap_pct === "number" ? <span>Gap {signal.price_gap_pct.toFixed(2)}%</span> : null}
              {typeof signal.data_age_minutes === "number" ? <span>Age {signal.data_age_minutes}m</span> : null}
              {typeof signal.entry_zone_low === "number" && typeof signal.entry_zone_high === "number" ? (
                <span>
                  Zone {signal.entry_zone_low.toFixed(2)}-{signal.entry_zone_high.toFixed(2)}
                </span>
              ) : null}
            </div>
            <div className="mt-3 flex flex-wrap gap-1.5 text-[11px]">
              <span className={decisionBadge(signal.strategy_decision.confidence_label)}>
                {prettyDecision(signal.strategy_decision.confidence_label)}
              </span>
              <span className="rounded border border-white/10 bg-white/[0.02] px-2 py-1 text-slate-300">
                {prettyDecision(signal.strategy_decision.trade_state)}
              </span>
              <span className="rounded border border-white/10 bg-white/[0.02] px-2 py-1 text-slate-300">
                {prettyDecision(signal.strategy_decision.suggested_action)}
              </span>
              {signal.strategy_decision.entry_quality ? (
                <span className="rounded border border-white/10 bg-white/[0.02] px-2 py-1 text-slate-300">
                  {prettyDecision(signal.strategy_decision.entry_quality)}
                </span>
              ) : null}
            </div>
          </div>
        </div>

        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_220px]">
          <div className="space-y-3">
            <SignalSlice title="Why it matters" lines={signal.reasoning.slice(0, 2)} />
            <div className="rounded-2xl border border-warning/20 bg-warning/10 px-4 py-3 text-xs text-warning">
              {signal.warnings[0]}
            </div>
          </div>

          <div className="rounded-2xl border border-white/5 bg-white/[0.03] px-4 py-3">
            <div className="text-[11px] uppercase tracking-[0.26em] text-slate-500">Score Mix</div>
            <div className="mt-3 space-y-2">
              {topScoreItems(signal.score_breakdown).map(([key, value]) => (
                <ScoreLine key={key} label={prettyLabel(key)} value={value} />
              ))}
            </div>

            <div className="mt-4 inline-flex items-center gap-2 text-sm text-accent">
              <span>Open detail</span>
              <ChevronRight className="h-4 w-4 transition group-hover:translate-x-0.5" />
            </div>
          </div>
        </div>
      </div>
    </Link>
  );
}

function SignalSlice({ title, lines }: { title: string; lines: string[] }) {
  return (
    <div className="rounded-2xl border border-white/5 bg-white/[0.03] px-4 py-3">
      <div className="text-[11px] uppercase tracking-[0.26em] text-slate-500">{title}</div>
      <div className="mt-3 space-y-2 text-sm text-slate-300">
        {lines.map((line) => (
          <p key={line}>- {line}</p>
        ))}
      </div>
    </div>
  );
}

function InlineMetric({
  label,
  value,
  tone,
}: {
  label: string;
  value: string;
  tone: "entry" | "stop" | "target" | "default";
}) {
  const toneClass =
    tone === "entry"
      ? "text-sky-300"
      : tone === "stop"
        ? "text-rose-300"
        : tone === "target"
          ? "text-emerald-300"
          : "text-white";

  return (
    <div className="border-l border-white/10 pl-3">
      <div className="text-[11px] uppercase tracking-[0.26em] text-slate-500">{label}</div>
      <div className={`mt-1 text-xl font-semibold ${toneClass}`}>{value}</div>
    </div>
  );
}

function topScoreItems(breakdown: Record<string, number>) {
  return Object.entries(breakdown)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 4);
}

function ScoreLine({ label, value }: { label: string; value: number }) {
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between text-xs text-slate-400">
        <span>{label}</span>
        <span className="text-white">{value.toFixed(1)}</span>
      </div>
      <div className="h-1.5 rounded-full bg-white/5">
        <div className="h-full rounded-full bg-accent/80" style={{ width: `${Math.min((value / 25) * 100, 100)}%` }} />
      </div>
    </div>
  );
}

function prettyLabel(value: string) {
  return value.replaceAll("_", " ");
}

function actionabilityLabel(state: string) {
  if (state === "watchlist") return "Watchlist";
  if (state === "too_late") return "Extended";
  if (state === "actionable") return "Ideal";
  return "Late";
}

function actionabilityTone(state: string) {
  if (state === "watchlist") return "border-white/10 bg-white/5 text-slate-300";
  if (state === "too_late") return "border-warning/20 bg-warning/10 text-warning";
  if (state === "actionable") return "border-success/20 bg-success/10 text-success";
  return "border-white/10 bg-white/5 text-slate-300";
}

function actionabilitySummary(signal: RankedSignal) {
  if (signal.action_state === "watchlist") {
    return "Setup exists, but it still needs confirmation or cleaner trade geometry before it becomes executable.";
  }
  if (signal.action_state === "too_late") {
    return "Extended beyond the preferred action zone. Wait for reset or skip.";
  }
  if (signal.action_state === "actionable") {
    return "Still inside the preferred action zone with usable remaining reward.";
  }
  return "Nearing the edge of the preferred action zone. Manage entry carefully.";
}

function prettyDecision(value: string) {
  return value.replaceAll("_", " ");
}

function decisionBadge(label: string) {
  if (label === "elite") return "rounded border border-success/20 bg-success/10 px-2 py-1 text-success";
  if (label === "strong") return "rounded border border-accent/20 bg-accent/10 px-2 py-1 text-accent";
  if (label === "acceptable") return "rounded border border-warning/20 bg-warning/10 px-2 py-1 text-warning";
  if (label === "weak" || label === "avoid") return "rounded border border-danger/20 bg-danger/10 px-2 py-1 text-danger";
  return "rounded border border-white/10 bg-white/[0.02] px-2 py-1 text-slate-300";
}
