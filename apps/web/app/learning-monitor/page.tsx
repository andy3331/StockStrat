import { SectionHeader } from "@/components/section-header";
import { api } from "@/lib/api";

export default async function LearningMonitorPage() {
  const records = await api.getLearningMonitor();

  return (
    <div className="space-y-4">
      <SectionHeader
        eyebrow="Learning"
        title="Calibration and weight health"
        description="Monitor how confidence maps to outcomes and what weight changes are being proposed."
      />

      <div className="space-y-3">
        {records.map((record) => (
          <section
            key={record.strategy_id}
            className="rounded-card border border-line bg-ink-light p-4"
          >
            <div className="flex items-start justify-between">
              <div>
                <h3 className="text-sm font-semibold text-white">{record.strategy_name}</h3>
                <p className="mt-1 text-xs text-muted">{record.reason}</p>
              </div>
              <span className="text-2xs text-muted">
                {record.sample_size} eval / {record.signals_count} tracked
              </span>
            </div>

            <div className="mt-3 grid grid-cols-4 gap-2">
              <MetricTile label="Win rate" value={`${record.win_rate}%`} />
              <MetricTile label="Avg gain" value={`${record.avg_gain}%`} />
              <MetricTile label="Avg loss" value={`${record.avg_loss}%`} />
              <MetricTile label="Samples" value={String(record.sample_size)} />
            </div>

            <div
              className={`mt-3 rounded-card border px-3 py-2.5 text-xs ${
                record.below_threshold
                  ? "border-danger/20 bg-danger/5 text-danger"
                  : "border-success/20 bg-success/5 text-success"
              }`}
            >
              {record.meaningful_sample
                ? record.below_threshold
                  ? "Below 55% floor with meaningful samples. Review before trusting."
                  : "Above 55% floor. Strategy performing within guardrails."
                : "Not enough evaluated samples to treat win rate as stable."}
            </div>

            <div className="mt-3 grid gap-3 xl:grid-cols-2">
              <WeightPanel title="Current weights" value={record.current_weights} highlight={false} />
              <WeightPanel title="Proposed changes" value={record.proposed_weight_changes} highlight={true} />
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}

function MetricTile({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-card border border-line bg-panel px-3 py-2">
      <div className="text-2xs text-muted">{label}</div>
      <div className="mt-0.5 font-mono text-sm font-semibold text-white tabular-nums">{value}</div>
    </div>
  );
}

function WeightPanel({
  title,
  value,
  highlight,
}: {
  title: string;
  value: Record<string, number>;
  highlight: boolean;
}) {
  return (
    <div className={`rounded-card border p-3 ${highlight ? "border-accent/15 bg-accent/5" : "border-line bg-surface"}`}>
      <div className={`text-2xs font-medium uppercase tracking-wide ${highlight ? "text-accent" : "text-muted"}`}>
        {title}
      </div>
      <div className="mt-2 space-y-1">
        {Object.entries(value).map(([key, val]) => (
          <div key={key} className="flex items-center justify-between text-xs">
            <span className="text-muted capitalize">{key.replaceAll("_", " ")}</span>
            <span className={`font-mono tabular-nums ${highlight && val !== 0 ? (val > 0 ? "text-success" : "text-danger") : "text-white"}`}>
              {highlight && val > 0 ? "+" : ""}{val}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
