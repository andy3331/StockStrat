"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  ChevronRight,
  Eye,
  EyeOff,
  LoaderCircle,
  Search,
} from "lucide-react";

import { LocalTimeText } from "@/components/local-time-text";
import { SignalDetailChart } from "@/components/signal-detail-chart";
import { ScoreBreakdown } from "@/components/score-breakdown";
import { Badge } from "@/components/ui/badge";
import { api } from "@/lib/api";
import { Horizon, RankedSignal, SignalDetail, StrategyDefinition } from "@/lib/types";
import { confidenceTone } from "@/lib/utils";

type SectionMeta = {
  horizon: Horizon;
  title: string;
  description: string;
};

type FilterPreset = "all" | "actionable" | "confirmed" | "high_conviction";
type InspectorTab = "overview" | "chart" | "risk" | "history";
type SortKey = "symbol" | "latest" | "entry" | "target" | "risk_reward" | "confidence";

export function DashboardWorkbench({
  sections,
  signalsByHorizon,
  strategies,
  initialHorizon,
  initialDetail,
}: {
  sections: SectionMeta[];
  signalsByHorizon: Record<Horizon, RankedSignal[]>;
  strategies: StrategyDefinition[];
  initialHorizon: Horizon;
  initialDetail: SignalDetail | null;
}) {
  const router = useRouter();
  const [activeHorizon, setActiveHorizon] = useState<Horizon>(initialHorizon);
  const [selectedSignal, setSelectedSignal] = useState<SignalDetail | null>(initialDetail);
  const [loadingId, setLoadingId] = useState<number | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [watching, setWatching] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>("overview");
  const [filterPreset, setFilterPreset] = useState<FilterPreset>("all");
  const [query, setQuery] = useState("");
  const [selectedStrategiesByHorizon, setSelectedStrategiesByHorizon] = useState<Record<Horizon, number[]>>({
    short: enabledStrategyIds(strategies, "short"),
    medium: enabledStrategyIds(strategies, "medium"),
    long: enabledStrategyIds(strategies, "long"),
  });
  const [sortConfig, setSortConfig] = useState<{
    key: SortKey;
    direction: "asc" | "desc";
  }>({
    key: "confidence",
    direction: "desc",
  });
  const tableRegionRef = useRef<HTMLDivElement | null>(null);

  // Sync active horizon + selected signal to URL search params so browser
  // back/forward restores exact workbench state.
  const syncUrl = useCallback((horizon: Horizon, signalId: number | null) => {
    const params = new URLSearchParams();
    params.set("horizon", horizon);
    if (signalId != null) params.set("signal", String(signalId));
    router.replace(`/?${params.toString()}`, { scroll: false });
  }, [router]);

  const rawRows = signalsByHorizon[activeHorizon] ?? [];
  const normalizedQuery = query.trim().toLowerCase();
  const availableStrategies = useMemo(
    () => strategies.filter((strategy) => strategy.horizon === activeHorizon && strategy.enabled),
    [strategies, activeHorizon],
  );
  const selectedStrategyIds = selectedStrategiesByHorizon[activeHorizon] ?? [];

  const rows = useMemo(() => {
    const filtered = rawRows.filter((signal) => {
      const matchesStrategy =
        selectedStrategyIds.length === 0 || selectedStrategyIds.includes(signal.strategy_id);
      const matchesPreset =
        filterPreset === "all"
          ? true
          : filterPreset === "actionable"
            ? signal.action_state === "actionable"
            : filterPreset === "confirmed"
              ? signal.signal_active
              : signal.confidence >= 75;

      const matchesQuery =
        normalizedQuery.length === 0
          ? true
          : [signal.symbol, signal.strategy, signal.reasoning[0] ?? ""]
              .join(" ")
              .toLowerCase()
              .includes(normalizedQuery);

      return matchesStrategy && matchesPreset && matchesQuery;
    });

    return filtered.sort((a, b) => compareSignals(a, b, sortConfig.key, sortConfig.direction));
  }, [rawRows, selectedStrategyIds, filterPreset, normalizedQuery, sortConfig]);

  const selectedSignalId = selectedSignal?.id ?? rows[0]?.id ?? null;
  const selectedRow = useMemo(
    () => rows.find((row) => row.id === selectedSignalId) ?? rows[0] ?? null,
    [rows, selectedSignalId],
  );

  useEffect(() => {
    if (!rows.length) {
      setSelectedSignal(null);
      return;
    }
    if (selectedSignal && rows.some((row) => row.id === selectedSignal.id)) {
      return;
    }
    void selectSignal(rows[0].id);
  }, [rows]);

  const actionableCount = rawRows.filter((signal) => signal.action_state === "actionable").length;

  const selectSignal = async (signalId: number) => {
    if (selectedSignal?.id === signalId) return;
    setLoadingId(signalId);
    setMessage(null);
    setInspectorTab("overview");
    try {
      const detail = await api.getSignalDetail(String(signalId));
      setSelectedSignal(detail);
      syncUrl(activeHorizon, signalId);
    } catch {
      setMessage("Failed to load signal.");
    } finally {
      setLoadingId(null);
    }
  };

  const switchHorizon = async (horizon: Horizon) => {
    setActiveHorizon(horizon);
    setMessage(null);
    setInspectorTab("overview");
    const nextRows = signalsByHorizon[horizon] ?? [];
    if (!nextRows.length) { setSelectedSignal(null); syncUrl(horizon, null); return; }
    if (selectedSignal && nextRows.some((row) => row.id === selectedSignal.id)) {
      syncUrl(horizon, selectedSignal.id);
      return;
    }
    const nextId = nextRows[0].id;
    setLoadingId(nextId);
    try {
      const detail = await api.getSignalDetail(String(nextId));
      setSelectedSignal(detail);
      syncUrl(horizon, nextId);
    } catch { setMessage("Failed to load signal."); }
    finally { setLoadingId(null); }
  };

  const refreshSelectedSignal = async () => {
    if (!selectedSignal) return;
    setRefreshing(true);
    try {
      const refreshed = await api.refreshSignal(String(selectedSignal.id));
      setSelectedSignal(refreshed);
      setMessage("Refreshed.");
    } catch { setMessage("Refresh failed."); }
    finally { setRefreshing(false); }
  };

  const toggleWatchSelectedSignal = async () => {
    if (!selectedSignal) return;
    setWatching(true);
    try {
      if (selectedSignal.watched) {
        await api.unwatchSignal(String(selectedSignal.id));
        setSelectedSignal((current) => current ? { ...current, watched: false, watched_at: null } : current);
        setMessage("Removed from watchlist.");
      } else {
        const result = await api.watchSignal(String(selectedSignal.id));
        setSelectedSignal((current) => current ? { ...current, watched: true, watched_at: result.watched_at } : current);
        setMessage("Added to watchlist.");
      }
      router.refresh();
    } catch {
      setMessage("Watchlist update failed.");
    } finally {
      setWatching(false);
    }
  };

  useEffect(() => {
    const target = tableRegionRef.current;
    if (!target) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (!rows.length) return;
      const currentIndex = rows.findIndex((row) => row.id === selectedSignalId);
      if (event.key === "ArrowDown") {
        event.preventDefault();
        void selectSignal(rows[currentIndex < rows.length - 1 ? currentIndex + 1 : 0].id);
      }
      if (event.key === "ArrowUp") {
        event.preventDefault();
        void selectSignal(rows[currentIndex > 0 ? currentIndex - 1 : rows.length - 1].id);
      }
    };
    target.addEventListener("keydown", handleKeyDown);
    return () => target.removeEventListener("keydown", handleKeyDown);
  }, [rows, selectedSignalId]);

  const updateSort = (key: SortKey) => {
    setSortConfig((current) =>
      current.key === key
        ? { key, direction: current.direction === "asc" ? "desc" : "asc" }
        : { key, direction: key === "symbol" ? "asc" : "desc" },
    );
  };

  const toggleStrategySelection = (strategyId: number) => {
    setSelectedStrategiesByHorizon((current) => {
      const existing = current[activeHorizon] ?? [];
      const next = existing.includes(strategyId)
        ? existing.filter((id) => id !== strategyId)
        : [...existing, strategyId];
      return { ...current, [activeHorizon]: next };
    });
  };

  const resetStrategySelection = () => {
    setSelectedStrategiesByHorizon((current) => ({
      ...current,
      [activeHorizon]: enabledStrategyIds(strategies, activeHorizon),
    }));
  };

  return (
    <section className="overflow-hidden rounded-card border border-line bg-ink-light">
      <div className="grid gap-0 xl:grid-cols-[minmax(0,1.5fr)_400px]">
        {/* Left: Table */}
        <div className="border-r border-line">
          {/* Toolbar */}
          <div className="flex flex-col gap-2 border-b border-line px-3 py-2.5 lg:flex-row lg:items-center lg:justify-between">
            <div className="flex items-center gap-2">
              {/* Horizon tabs */}
              <div className="flex rounded-card bg-surface p-0.5">
                {sections.map((section) => {
                  const active = section.horizon === activeHorizon;
                  return (
                    <button
                      key={section.horizon}
                      type="button"
                      onClick={() => switchHorizon(section.horizon)}
                      className={`rounded px-3 py-1.5 text-xs font-medium transition ${
                        active ? "bg-accent/12 text-accent shadow-sm" : "text-muted hover:text-white"
                      }`}
                    >
                      {section.title}
                    </button>
                  );
                })}
              </div>

              {/* Filters */}
              <div className="hidden items-center gap-1 lg:flex">
                {[
                  { key: "all", label: "All" },
                  { key: "actionable", label: "Actionable" },
                  { key: "confirmed", label: "Active" },
                  { key: "high_conviction", label: "75+" },
                ].map((preset) => (
                  <button
                    key={preset.key}
                    type="button"
                    onClick={() => setFilterPreset(preset.key as FilterPreset)}
                    className={`rounded px-2 py-1 text-2xs font-medium transition ${
                      filterPreset === preset.key
                        ? "bg-panel text-white"
                        : "text-muted hover:text-slate-300"
                    }`}
                  >
                    {preset.label}
                  </button>
                ))}
              </div>

              {/* Quick stats */}
              <span className="hidden text-2xs text-muted lg:inline">
                {rows.length} shown · {actionableCount} ideal
              </span>
            </div>

            {/* Search */}
            <label className="flex items-center gap-2 rounded-card border border-line bg-surface px-2.5 py-1.5">
              <Search className="h-3.5 w-3.5 text-muted" />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Filter..."
                className="w-[140px] bg-transparent text-xs text-white outline-none placeholder:text-muted"
              />
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2">
            <span className="text-2xs uppercase tracking-[0.18em] text-muted">Strategies</span>
            <button
              type="button"
              onClick={resetStrategySelection}
              className="rounded px-2 py-1 text-2xs text-accent transition hover:bg-panel-hover"
            >
              All active
            </button>
            {availableStrategies.map((strategy) => {
              const selected = selectedStrategyIds.includes(strategy.id);
              return (
                <button
                  key={strategy.id}
                  type="button"
                  onClick={() => toggleStrategySelection(strategy.id)}
                  className={`rounded-card border px-2 py-1 text-2xs transition ${
                    selected
                      ? "border-accent/30 bg-accent/10 text-accent"
                      : "border-line bg-surface text-muted hover:text-white"
                  }`}
                >
                  <span>{strategy.name}</span>
                  {strategy.user_defined ? (
                    <span className="ml-1 text-[10px] uppercase tracking-wide text-warning">user</span>
                  ) : null}
                </button>
              );
            })}
          </div>

          {/* Data table */}
          <div ref={tableRegionRef} tabIndex={0} className="max-h-[700px] overflow-y-auto outline-none">
            <table className="data-table w-full">
              <thead className="sticky top-0 z-[2] bg-ink-light">
                <tr>
                  <SortableHeader label="Symbol" sortKey="symbol" current={sortConfig} onSort={updateSort} className="w-[140px]" />
                  <th className="px-3 py-2 text-left text-xs font-medium text-muted">Strategy</th>
                  <SortableHeader label="Price" sortKey="latest" current={sortConfig} onSort={updateSort} />
                  <SortableHeader label="Entry" sortKey="entry" current={sortConfig} onSort={updateSort} />
                  <SortableHeader label="R:R" sortKey="risk_reward" current={sortConfig} onSort={updateSort} />
                  <SortableHeader label="Score" sortKey="confidence" current={sortConfig} onSort={updateSort} />
                </tr>
              </thead>

              <tbody>
                {rows.length ? (
                  rows.map((signal) => {
                    const selected = selectedRow?.id === signal.id;
                    const rowLoading = loadingId === signal.id;

                    return (
                      <tr
                        key={signal.id}
                        onClick={() => selectSignal(signal.id)}
                        className={`cursor-pointer transition ${
                          selected
                            ? "bg-accent/8 border-l-2 border-l-accent"
                            : "hover:bg-panel-hover"
                        }`}
                      >
                        <td className="px-3 py-2.5">
                          <div className="flex items-center gap-2">
                            <span className="font-mono text-sm font-semibold text-white">{signal.symbol}</span>
                            {rowLoading ? <LoaderCircle className="h-3 w-3 animate-spin text-accent" /> : null}
                          </div>
                          <div className="mt-0.5 text-2xs text-muted">
                            {signal.timeframe ?? ""} · {signal.source_bar_time ? (
                              <LocalTimeText
                                iso={signal.source_bar_time}
                                options={{ hour: "2-digit", minute: "2-digit" }}
                              />
                            ) : ""}
                          </div>
                        </td>

                        <td className="px-3 py-2.5">
                          <div className="flex items-center gap-1.5">
                            <span className="text-sm text-slate-300">{signal.strategy}</span>
                            {signal.strategy_tags.includes("user_defined") ? (
                              <span className="rounded bg-warning/10 px-1.5 py-0.5 text-[10px] uppercase tracking-wide text-warning">
                                user defined
                              </span>
                            ) : null}
                            {signal.action_state === "actionable" ? (
                              <span className="inline-block h-1.5 w-1.5 rounded-full bg-success" title="Actionable" />
                            ) : null}
                            {signal.is_stale ? (
                              <span className="inline-block h-1.5 w-1.5 rounded-full bg-danger" title="Stale" />
                            ) : null}
                          </div>
                          <div className="mt-1 flex flex-wrap items-center gap-1.5 text-2xs">
                            <span className={decisionTone(signal.strategy_decision.confidence_label)}>
                              {prettyDecisionLabel(signal.strategy_decision.confidence_label)}
                            </span>
                            <span className="text-muted">
                              {prettyDecisionLabel(signal.strategy_decision.trade_state)}
                            </span>
                            <span className="text-muted">
                              {prettyDecisionLabel(signal.strategy_decision.suggested_action)}
                            </span>
                          </div>
                        </td>

                        <td className="px-3 py-2.5 font-mono text-sm text-slate-300 tabular-nums">
                          {signal.latest_market_price?.toFixed(2) ?? "—"}
                        </td>

                        <td className="px-3 py-2.5 font-mono text-sm text-accent tabular-nums">
                          {signal.entry.toFixed(2)}
                        </td>

                        <td className="px-3 py-2.5 font-mono text-sm text-white tabular-nums">
                          {signal.risk_reward.toFixed(1)}
                        </td>

                        <td className="px-3 py-2.5">
                          <div className="flex items-center gap-1.5">
                            <span className={`font-mono text-sm font-semibold tabular-nums ${confidenceTone(signal.confidence)}`}>
                              {signal.confidence.toFixed(0)}
                            </span>
                            {signal.is_calibrated ? (
                              <span className="text-2xs text-success/60">&#x2713;</span>
                            ) : null}
                          </div>
                        </td>
                      </tr>
                    );
                  })
                ) : (
                  <tr>
                    <td colSpan={6} className="px-4 py-10 text-center text-sm text-muted">
                      No setups for this horizon. Run a scan to populate.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>

        {/* Right: Inspector */}
        <aside className="relative min-h-[700px] bg-panel/50">
          {loadingId !== null ? (
            <div className="absolute inset-x-0 top-0 z-10 h-0.5 overflow-hidden bg-line">
              <div className="h-full w-1/3 animate-[loading-bar_1.2s_ease-in-out_infinite] bg-accent" />
            </div>
          ) : null}

          {selectedSignal ? (
            <div className="space-y-3 p-4 animate-fade-in">
              {/* Header */}
              <div className="flex items-start justify-between">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-xl font-bold text-white">{selectedSignal.symbol}</span>
                    <Badge className="border-line bg-surface text-muted text-2xs">{selectedSignal.strategy}</Badge>
                    {selectedSignal.strategy_tags.includes("user_defined") ? (
                      <Badge className="border-warning/20 bg-warning/10 text-warning text-2xs">User defined</Badge>
                    ) : null}
                  </div>
                  <div className="mt-1 text-2xs text-muted">
                    <LocalTimeText iso={selectedSignal.signal_time} /> ·{" "}
                    <span className={selectedSignal.data_source === "alpaca" ? "text-success" : "text-warning"}>
                      {selectedSignal.data_source}
                    </span>
                  </div>
                </div>

                <div className="text-right">
                  <div className={`font-mono text-2xl font-bold tabular-nums ${confidenceTone(selectedSignal.confidence)}`}>
                    {selectedSignal.confidence.toFixed(0)}
                  </div>
                  <div className="mt-0.5 flex items-center justify-end gap-1">
                    {selectedSignal.is_calibrated ? (
                      <span className="text-2xs text-success">calibrated</span>
                    ) : (
                      <span className="text-2xs text-muted">raw</span>
                    )}
                    {selectedSignal.raw_score != null && selectedSignal.is_calibrated ? (
                      <span className="text-2xs text-muted">({selectedSignal.raw_score.toFixed(0)})</span>
                    ) : null}
                  </div>
                </div>
              </div>

              {/* Quick metrics row */}
              <div className="grid grid-cols-4 gap-2">
                <MetricCell label="Entry" value={selectedSignal.entry.toFixed(2)} className="text-accent" />
                <MetricCell label="Stop" value={selectedSignal.stop.toFixed(2)} className="text-danger" />
                <MetricCell label="Target" value={selectedSignal.target1.toFixed(2)} className="text-success" />
                <MetricCell label="R:R" value={`${selectedSignal.risk_reward.toFixed(1)}:1`} className="text-white" />
              </div>

              {/* Secondary metrics */}
              <div className="grid grid-cols-3 gap-2">
                <MetricCell label="Regime" value={selectedSignal.regime_score != null ? String(selectedSignal.regime_score.toFixed(0)) : "—"} className="text-white" />
                <MetricCell label="Size" value={selectedSignal.suggested_position_size_pct != null ? `${selectedSignal.suggested_position_size_pct.toFixed(1)}%` : "—"} className="text-white" />
                <MetricCell label="Hold" value={selectedSignal.max_hold_bars != null ? `${selectedSignal.max_hold_bars}b` : "—"} className="text-white" />
              </div>

              {/* Status badges */}
              <div className="flex flex-wrap gap-1.5">
                <StatusPill label={prettyManagementState(selectedSignal.management_state)} tone={managementTone(selectedSignal.management_state)} />
                <StatusPill
                  label={
                    selectedSignal.action_state === "actionable"
                      ? "Actionable"
                      : selectedSignal.action_state === "watchlist"
                        ? "Watchlist"
                        : "Extended"
                  }
                  tone={
                    selectedSignal.action_state === "actionable"
                      ? "success"
                      : selectedSignal.action_state === "watchlist"
                        ? "neutral"
                        : "warning"
                  }
                />
                <StatusPill
                  label={confirmationLabel(selectedSignal.confirmation_state)}
                  tone={selectedSignal.confirmation_state === "increasing" ? "success" : selectedSignal.confirmation_state === "decreasing" ? "warning" : "neutral"}
                />
                {selectedSignal.is_stale ? <StatusPill label="Stale" tone="danger" /> : null}
              </div>

              {/* Inspector tabs */}
              <div className="flex gap-1 rounded-card bg-surface p-0.5">
                {(["overview", "chart", "risk", "history"] as InspectorTab[]).map((tab) => (
                  <button
                    key={tab}
                    type="button"
                    onClick={() => setInspectorTab(tab)}
                    className={`flex-1 rounded px-2 py-1.5 text-xs font-medium capitalize transition ${
                      inspectorTab === tab ? "bg-accent/12 text-accent" : "text-muted hover:text-white"
                    }`}
                  >
                    {tab}
                  </button>
                ))}
              </div>

              {/* Tab content */}
              {inspectorTab === "overview" ? (
                <div className="space-y-3 animate-fade-in">
                  {/* Trade plan */}
                  <div className={`rounded-card border p-3 ${selectedSignal.trade_plan.is_too_late ? "border-warning/20 bg-warning/5" : "border-success/20 bg-success/5"}`}>
                    <p className="text-xs font-medium text-white">{selectedSignal.trade_plan.summary}</p>
                    <p className="mt-1.5 text-2xs text-muted">
                      {selectedSignal.trade_plan.reference_label}: {selectedSignal.trade_plan.reference_value.toFixed(2)}
                    </p>
                  </div>

                  <div className={`rounded-card border p-3 ${managementPanelTone(selectedSignal.management_state)}`}>
                    <p className="text-xs font-medium text-white">{selectedSignal.management_summary}</p>
                    <p className="mt-1.5 text-2xs text-muted">
                      Recommended action: {prettyAction(selectedSignal.recommended_action)}
                    </p>
                    {selectedSignal.management_trigger ? (
                      <div className="mt-2 rounded bg-ink-light px-2.5 py-2">
                        <p className="text-2xs font-medium uppercase tracking-wide text-muted">Rule fired</p>
                        <p className="mt-1 text-xs font-medium text-white">{selectedSignal.management_trigger.title}</p>
                        <p className="mt-1 text-2xs text-slate-300">{selectedSignal.management_trigger.detail}</p>
                      </div>
                    ) : null}
                  </div>

                  <div className="rounded-card border border-line bg-surface p-3">
                    <p className="metric-label mb-2">Normalized decision</p>
                    <div className="grid grid-cols-2 gap-2">
                      <MetricCell
                        label="Trade state"
                        value={prettyDecisionLabel(selectedSignal.strategy_decision.trade_state)}
                        className="text-white"
                      />
                      <MetricCell
                        label="Suggested action"
                        value={prettyDecisionLabel(selectedSignal.strategy_decision.suggested_action)}
                        className="text-white"
                      />
                      <MetricCell
                        label="Entry quality"
                        value={prettyDecisionLabel(selectedSignal.strategy_decision.entry_quality ?? "unknown")}
                        className="text-white"
                      />
                      <MetricCell
                        label="Decision score"
                        value={`${selectedSignal.strategy_decision.confidence_score.toFixed(0)} (${prettyDecisionLabel(selectedSignal.strategy_decision.confidence_label)})`}
                        className={confidenceTone(selectedSignal.strategy_decision.confidence_score)}
                      />
                    </div>
                    <div className="mt-2 grid grid-cols-2 gap-2">
                      <MetricCell
                        label="Setup quality"
                        value={selectedSignal.strategy_decision.setup_quality_score.toFixed(0)}
                        className="text-white"
                      />
                      <MetricCell
                        label="Trade quality"
                        value={selectedSignal.strategy_decision.trade_quality_score.toFixed(0)}
                        className="text-white"
                      />
                    </div>
                    <p className="mt-2 text-2xs text-muted">
                      {selectedSignal.strategy_decision.explanation.summary}
                    </p>
                    {selectedSignal.strategy_decision.confidence_caps.length ? (
                      <div className="mt-2 space-y-1">
                        {selectedSignal.strategy_decision.confidence_caps.map((cap) => (
                          <p key={`${cap.cap}-${cap.reason}`} className="flex gap-1.5 text-2xs text-warning">
                            <span>&#x2022;</span>
                            <span>Cap {cap.cap}: {cap.reason}</span>
                          </p>
                        ))}
                      </div>
                    ) : null}
                  </div>

                  {/* Score breakdown */}
                  <div className="rounded-card border border-line bg-surface p-3">
                    <p className="metric-label mb-2">Score breakdown</p>
                    <ScoreBreakdown breakdown={selectedSignal.score_breakdown} />
                  </div>

                  {/* Setup notes */}
                  <div className="rounded-card border border-line bg-surface p-3">
                    <p className="metric-label mb-2">Setup reasoning</p>
                    <div className="space-y-1 text-xs text-slate-300">
                      {selectedSignal.reasoning.slice(0, 4).map((line) => (
                        <p key={line} className="flex gap-1.5">
                          <span className="text-muted">&#x2022;</span>
                          <span>{line}</span>
                        </p>
                      ))}
                    </div>
                  </div>
                </div>
              ) : null}

              {inspectorTab === "chart" ? (
                <div className="space-y-3 animate-fade-in">
                  <div className="rounded-card border border-line bg-surface p-3">
                    <SignalDetailChart
                      data={selectedSignal.chart_series}
                      entry={selectedSignal.entry}
                      stop={selectedSignal.stop}
                      target={selectedSignal.target1}
                      indicatorLines={selectedSignal.chart_overlays.indicator_lines}
                      thresholdOverlays={selectedSignal.chart_overlays.threshold_overlays}
                      entryZoneLow={selectedSignal.chart_overlays.entry_zone_low}
                      entryZoneHigh={selectedSignal.chart_overlays.entry_zone_high}
                      timeframe={selectedSignal.timeframe}
                      signalTime={selectedSignal.signal_time}
                      exitTime={selectedSignal.outcome_details?.exit_time ?? null}
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    {selectedSignal.indicator_summary.map((item) => (
                      <MetricCell key={item.label} label={item.label} value={item.value.toFixed(2)} className="text-white" />
                    ))}
                  </div>
                </div>
              ) : null}

              {inspectorTab === "risk" ? (
                <div className="space-y-3 animate-fade-in">
                  <div className="grid grid-cols-2 gap-2">
                    <MetricCell label="Risk/share" value={selectedSignal.trade_plan.risk_per_share.toFixed(2)} className="text-danger" />
                    <MetricCell label="Reward/share" value={selectedSignal.trade_plan.reward_per_share.toFixed(2)} className="text-success" />
                    <MetricCell label="Remain risk" value={selectedSignal.trade_plan.remaining_risk_per_share.toFixed(2)} className="text-danger" />
                    <MetricCell label="Remain reward" value={selectedSignal.trade_plan.remaining_reward_per_share.toFixed(2)} className="text-success" />
                  </div>

                  {selectedSignal.suggested_position_size_pct != null ? (
                    <div className="rounded-card border border-accent/15 bg-accent/5 p-3">
                      <p className="metric-label">Position sizing (1% risk)</p>
                      <p className="mt-1.5 font-mono text-lg font-bold text-accent">{selectedSignal.suggested_position_size_pct.toFixed(1)}%</p>
                      <p className="mt-1 text-2xs text-muted">of account · capped at 10%</p>
                    </div>
                  ) : null}

                  <div className="rounded-card border border-line bg-surface p-3">
                    <p className="metric-label mb-2">Invalidation</p>
                    <div className="space-y-1 text-xs text-slate-300">
                      {selectedSignal.invalidation_conditions.map((item) => (
                        <p key={item} className="flex gap-1.5">
                          <span className="text-danger">&#x2022;</span>
                          <span>{item}</span>
                        </p>
                      ))}
                    </div>
                  </div>

                  <div className="rounded-card border border-line bg-surface p-3">
                    <p className="metric-label mb-2">Target semantics</p>
                    <div className="space-y-2">
                      {selectedSignal.strategy_decision.targets.map((target, index) => (
                        <div key={`${target.price}-${target.type}-${index}`} className="rounded bg-ink-light px-3 py-2 text-xs text-slate-300">
                          <div className="flex items-center justify-between gap-3">
                            <span className="font-medium text-white">
                              T{index + 1} {target.price.toFixed(2)}
                            </span>
                            <span className="text-muted">
                              {prettyDecisionLabel(target.type)}
                              {target.r_multiple != null ? ` · ${target.r_multiple.toFixed(2)}R` : ""}
                            </span>
                          </div>
                          <p className="mt-1 text-2xs text-muted">{target.reason}</p>
                        </div>
                      ))}
                    </div>
                  </div>

                  <div className="rounded-card border border-line bg-surface p-3">
                    <p className="metric-label mb-2">Guidance</p>
                    <div className="space-y-1 text-xs text-slate-300">
                      {selectedSignal.management_guidance.map((item) => (
                        <p key={item} className="flex gap-1.5">
                          <span className="text-muted">&#x2022;</span>
                          <span>{item}</span>
                        </p>
                      ))}
                    </div>
                  </div>
                </div>
              ) : null}

              {inspectorTab === "history" ? (
                <div className="space-y-3 animate-fade-in">
                  <div className="grid grid-cols-3 gap-2">
                    <MetricCell label="Sample" value={String(selectedSignal.backtest_summary.sampleSize)} className="text-white" />
                    <MetricCell label="Win rate" value={`${selectedSignal.backtest_summary.winRate}%`} className="text-white" />
                    <MetricCell label="Expectancy" value={selectedSignal.backtest_summary.expectancy.toFixed(2)} className="text-white" />
                  </div>

                  <div className="rounded-card border border-line bg-surface p-3">
                    <p className="metric-label mb-2">Similar past signals</p>
                    <div className="space-y-1.5">
                      {selectedSignal.similar_historical_signals.map((item) => (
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
                  </div>
                </div>
              ) : null}

              {/* Actions footer */}
              <div className="flex items-center gap-2 pt-1">
                <button
                  type="button"
                  onClick={refreshSelectedSignal}
                  disabled={refreshing}
                  className="rounded-card bg-surface px-3 py-1.5 text-xs font-medium text-muted transition hover:bg-panel-hover hover:text-white disabled:opacity-50"
                >
                  {refreshing ? "Refreshing..." : "Refresh"}
                </button>
                <button
                  type="button"
                  onClick={toggleWatchSelectedSignal}
                  disabled={watching}
                  className="inline-flex items-center gap-1 rounded-card bg-surface px-3 py-1.5 text-xs font-medium text-muted transition hover:bg-panel-hover hover:text-white disabled:opacity-50"
                >
                  {selectedSignal.watched ? <EyeOff className="h-3 w-3" /> : <Eye className="h-3 w-3" />}
                  {selectedSignal.watched ? "Unwatch" : "Watch"}
                </button>
                <Link
                  href={`/signals/${selectedSignal.id}`}
                  className="flex items-center gap-1 rounded-card bg-surface px-3 py-1.5 text-xs font-medium text-muted transition hover:bg-panel-hover hover:text-white"
                >
                  Full detail <ChevronRight className="h-3 w-3" />
                </Link>
                {message ? <span className="text-2xs text-muted">{message}</span> : null}
              </div>
            </div>
          ) : (
            <div className="flex h-full items-center justify-center px-6 text-center text-xs text-muted">
              Select a signal to inspect.
            </div>
          )}
        </aside>
      </div>
    </section>
  );
}

/* ─── Sub-components ──────────────────────────────────────────────────── */

function SortableHeader({
  label,
  sortKey,
  current,
  onSort,
  className,
}: {
  label: string;
  sortKey: SortKey;
  current: { key: SortKey; direction: "asc" | "desc" };
  onSort: (key: SortKey) => void;
  className?: string;
}) {
  const active = current.key === sortKey;
  return (
    <th className={`px-3 py-2 text-left text-xs font-medium text-muted ${className ?? ""}`}>
      <button
        type="button"
        onClick={() => onSort(sortKey)}
        className={`inline-flex items-center gap-1 ${active ? "text-white" : "hover:text-slate-300"}`}
      >
        <span>{label}</span>
        {active ? (
          current.direction === "asc" ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />
        ) : (
          <ArrowUpDown className="h-3 w-3 opacity-40" />
        )}
      </button>
    </th>
  );
}

function MetricCell({ label, value, className }: { label: string; value: string; className?: string }) {
  return (
    <div className="rounded-card border border-line bg-surface px-2.5 py-2">
      <div className="metric-label">{label}</div>
      <div className={`mt-0.5 font-mono text-sm font-semibold tabular-nums ${className ?? "text-white"}`}>{value}</div>
    </div>
  );
}

function StatusPill({ label, tone }: { label: string; tone: "success" | "warning" | "danger" | "neutral" }) {
  const styles = {
    success: "border-success/20 bg-success/8 text-success",
    warning: "border-warning/20 bg-warning/8 text-warning",
    danger: "border-danger/20 bg-danger/8 text-danger",
    neutral: "border-line bg-surface text-muted",
  };
  return (
    <span className={`rounded-pill border px-2 py-0.5 text-2xs font-medium ${styles[tone]}`}>
      {label}
    </span>
  );
}

function compareSignals(a: RankedSignal, b: RankedSignal, key: SortKey, direction: "asc" | "desc") {
  const factor = direction === "asc" ? 1 : -1;
  const valueA =
    key === "symbol" ? a.symbol
    : key === "latest" ? a.latest_market_price ?? -Infinity
    : key === "entry" ? a.entry
    : key === "target" ? a.target1
    : key === "risk_reward" ? a.risk_reward
    : a.confidence;
  const valueB =
    key === "symbol" ? b.symbol
    : key === "latest" ? b.latest_market_price ?? -Infinity
    : key === "entry" ? b.entry
    : key === "target" ? b.target1
    : key === "risk_reward" ? b.risk_reward
    : b.confidence;

  if (typeof valueA === "string" && typeof valueB === "string") {
    return valueA.localeCompare(valueB) * factor;
  }
  return ((Number(valueA) ?? 0) - (Number(valueB) ?? 0)) * factor;
}

function confirmationLabel(value: string) {
  if (value === "increasing") return "Strengthening";
  if (value === "decreasing") return "Weakening";
  if (value === "failed") return "Failed";
  return "Steady";
}

function managementTone(state: string): "success" | "warning" | "danger" | "neutral" {
  if (state === "healthy" || state === "closed_win" || state === "closed_gain") return "success";
  if (state === "at_risk" || state === "extended" || state === "stale") return "warning";
  if (state === "invalidated" || state === "closed_loss") return "danger";
  return "neutral";
}

function managementPanelTone(state: string) {
  if (state === "healthy" || state === "closed_win" || state === "closed_gain") return "border-success/20 bg-success/5";
  if (state === "at_risk" || state === "extended" || state === "stale") return "border-warning/20 bg-warning/5";
  if (state === "invalidated" || state === "closed_loss") return "border-danger/20 bg-danger/5";
  return "border-line bg-surface";
}

function prettyManagementState(state: string) {
  return state.replaceAll("_", " ");
}

function prettyAction(value: string) {
  if (value === "tighten_stop") return "Tighten stop";
  return value.replaceAll("_", " ");
}

function prettyDecisionLabel(value: string) {
  return value.replaceAll("_", " ");
}

function decisionTone(label: string) {
  if (label === "elite") return "rounded bg-success/10 px-1.5 py-0.5 text-success";
  if (label === "strong") return "rounded bg-accent/10 px-1.5 py-0.5 text-accent";
  if (label === "acceptable") return "rounded bg-warning/10 px-1.5 py-0.5 text-warning";
  if (label === "weak" || label === "avoid") return "rounded bg-danger/10 px-1.5 py-0.5 text-danger";
  return "rounded bg-surface px-1.5 py-0.5 text-muted";
}

function enabledStrategyIds(strategies: StrategyDefinition[], horizon: Horizon) {
  return strategies
    .filter((strategy) => strategy.horizon === horizon && strategy.enabled)
    .map((strategy) => strategy.id);
}
