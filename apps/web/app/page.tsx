import { ActiveWatchlist } from "@/components/active-watchlist";
import { DashboardWorkbench } from "@/components/dashboard-workbench";
import { RecentSignals } from "@/components/recent-signals";
import { ScanControls } from "@/components/scan-controls";
import { api } from "@/lib/api";
import { Horizon } from "@/lib/types";

const sections = [
  {
    horizon: "short" as const,
    title: "Short",
    description: "5m intraday setups",
  },
  {
    horizon: "medium" as const,
    title: "Swing",
    description: "Daily swing trades",
  },
  {
    horizon: "long" as const,
    title: "Position",
    description: "Multi-week holds",
  },
];

export default async function DashboardPage({
  searchParams,
}: {
  searchParams: { horizon?: string; signal?: string };
}) {
  const [
    systemStatus,
    recentSignals,
    watchlist,
    strategies,
    shortSignals,
    mediumSignals,
    longSignals,
  ] = await Promise.all([
    api.getSystemStatus(),
    api.getRecentSignals(),
    api.getWatchlist(),
    api.getStrategies(),
    ...sections.map((section) => api.getTopSignals(section.horizon)),
  ]);

  const signalsByHorizon = {
    short: shortSignals,
    medium: mediumSignals,
    long: longSignals,
  } satisfies Record<Horizon, typeof shortSignals>;

  // Restore horizon from URL param, falling back to first non-empty horizon
  const paramHorizon = searchParams.horizon as Horizon | undefined;
  const initialHorizon =
    (paramHorizon && sections.some((s) => s.horizon === paramHorizon))
      ? paramHorizon
      : sections.find((section) => signalsByHorizon[section.horizon].length)?.horizon ?? "short";

  // Restore selected signal from URL param, or default to first in horizon
  const paramSignalId = searchParams.signal;
  const initialSignal = signalsByHorizon[initialHorizon][0] ?? null;

  // If a specific signal was requested via URL param, fetch its detail
  let initialDetail = null;
  const targetSignalId = paramSignalId ?? (initialSignal ? String(initialSignal.id) : null);
  if (targetSignalId) {
    try {
      initialDetail = await api.getSignalDetail(targetSignalId);
    } catch {
      // Signal may have been deleted; fall back to no selection
    }
  }

  return (
    <div className="space-y-3">
      {/* System warnings */}
      {systemStatus.market_data.warnings.length ? (
        <div className="rounded-card border border-warning/20 bg-warning/5 px-4 py-2.5 text-xs text-warning">
          {systemStatus.market_data.warnings.map((warning) => (
            <p key={warning}>{warning}</p>
          ))}
        </div>
      ) : null}

      {/* Controls strip */}
      <div className="pr-[122px] sm:pr-[138px]">
        <ScanControls
          provider={systemStatus.market_data.provider}
          feed={systemStatus.market_data.feed}
          endpoint={systemStatus.market_data.normalized_base_url.replace("https://", "")}
          lastScanAt={systemStatus.last_scan_at}
          lastManualScan={systemStatus.last_manual_scan}
          lastScheduledScan={systemStatus.last_scheduled_scan}
          lastScheduledScanByHorizon={systemStatus.last_scheduled_scan_by_horizon}
        />
      </div>

      {/* Primary workbench */}
      <DashboardWorkbench
        sections={sections}
        signalsByHorizon={signalsByHorizon}
        strategies={strategies}
        initialHorizon={initialHorizon}
        initialDetail={initialDetail}
      />

      <ActiveWatchlist initialItems={watchlist} />

      {/* Recent outcomes tape */}
      <RecentSignals items={recentSignals} />
    </div>
  );
}
