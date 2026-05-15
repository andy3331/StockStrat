import {
  BacktestResult,
  LearningRecord,
  RankedSignal,
  RecentSignalItem,
  SignalDetail,
  StrategyDefinition,
  StrategyDetail,
  StrategyScheduleResponse,
  StrategyToggleResponse,
  SystemStatus,
  TickerAnalysis,
  UniverseExpandResult,
  UniverseStatus,
  WatchSignalResponse,
} from "@/lib/types";

const API_BASE_URL =
  typeof window === "undefined"
    ? (process.env.API_BASE_URL_INTERNAL ?? process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000")
    : (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000");

async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    cache: "no-store"
  });

  if (!response.ok) {
    let detail = "";
    try {
      const payload = await response.json();
      if (typeof payload?.detail === "string") {
        detail = payload.detail;
      } else if (Array.isArray(payload?.detail) && payload.detail.length > 0) {
        const first = payload.detail[0];
        detail = first?.msg ?? JSON.stringify(first);
      } else if (payload) {
        detail = JSON.stringify(payload);
      }
    } catch {
      try {
        detail = await response.text();
      } catch {
        detail = "";
      }
    }

    throw new Error(detail ? `Request failed for ${path}: ${detail}` : `Request failed for ${path}`);
  }

  return response.json();
}

export const api = {
  async getTopSignals(horizon: "short" | "medium" | "long") {
    try {
      return await fetchJson<RankedSignal[]>(`/signals/top?horizon=${horizon}`);
    } catch {
      return [];
    }
  },
  getSignalDetail(signalId: string) {
    return fetchJson<SignalDetail>(`/signals/${signalId}`);
  },
  getTickerAnalysis(
    ticker: string,
    timeframe: "5m" | "15m" | "1d" | "1w" = "1d",
    indicators: string[] = ["playbit_ema"],
  ) {
    const params = new URLSearchParams({ timeframe });
    if (indicators.length) params.set("indicators", indicators.join(","));
    return fetchJson<TickerAnalysis>(`/tickers/${encodeURIComponent(ticker)}/analysis?${params}`);
  },
  getWatchlist() {
    return fetchJson<RankedSignal[]>("/watchlist");
  },
  watchSignal(signalId: string) {
    return fetchJson<WatchSignalResponse>(`/watchlist/${signalId}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    });
  },
  unwatchSignal(signalId: string) {
    return fetchJson<WatchSignalResponse>(`/watchlist/${signalId}`, {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
    });
  },
  getStrategies() {
    return fetchJson<StrategyDefinition[]>("/strategies");
  },
  getStrategyDetail(strategyId: string) {
    return fetchJson<StrategyDetail>(`/strategies/${strategyId}`);
  },
  toggleStrategy(strategyId: number, enabled: boolean) {
    return fetchJson<StrategyToggleResponse>(`/strategies/${strategyId}/toggle?enabled=${enabled}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    });
  },
  getSystemSchedule() {
    return fetchJson<StrategyScheduleResponse>("/system/schedule");
  },
  getLearningMonitor() {
    return fetchJson<LearningRecord[]>("/learning-monitor");
  },
  getRecentSignals(limit = 25, offset = 0, statusFilter?: "open" | "resolved" | "all") {
    const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    if (statusFilter) params.set("status_filter", statusFilter);
    return fetchJson<RecentSignalItem[]>(`/signals/recent?${params}`);
  },
  getSystemStatus() {
    return fetchJson<SystemStatus>("/system/status");
  },
  runBacktest(payload: { strategy_id: number; symbol_list: string[]; lookback_days: number; timeframe: string }) {
    return fetchJson<BacktestResult>("/backtests/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
  },
  refreshSignals(payload?: { horizon?: "short" | "medium" | "long"; replace_existing?: boolean }) {
    return fetchJson<Record<string, unknown>>("/scanner/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        horizon: payload?.horizon ?? null,
        replace_existing: payload?.replace_existing ?? true
      })
    });
  },
  refreshSignal(signalId: string) {
    return fetchJson<SignalDetail>(`/signals/${signalId}/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    });
  },
  getUniverse() {
    return fetchJson<UniverseStatus>("/universe");
  },
  expandUniverse() {
    return fetchJson<UniverseExpandResult>("/universe/expand-sp500", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    });
  },
  toggleSymbol(ticker: string, active: boolean) {
    return fetchJson<{ ticker: string; active: boolean }>(
      `/universe/toggle?ticker=${encodeURIComponent(ticker)}&active=${active}`,
      { method: "POST", headers: { "Content-Type": "application/json" } },
    );
  },
  resetUniverseDefaults() {
    return fetchJson<{ activated: number; deactivated: number; total_active: number }>(
      "/universe/reset-defaults",
      { method: "POST", headers: { "Content-Type": "application/json" } },
    );
  },
};
