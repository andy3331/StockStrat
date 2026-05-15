"use client";

import Link from "next/link";
import { useState } from "react";
import { Eye, RefreshCw, X } from "lucide-react";

import { LocalTimeText } from "@/components/local-time-text";
import { api } from "@/lib/api";
import { RankedSignal } from "@/lib/types";

export function ActiveWatchlist({ initialItems }: { initialItems: RankedSignal[] }) {
  const [items, setItems] = useState(initialItems);
  const [refreshing, setRefreshing] = useState(false);
  const [pendingId, setPendingId] = useState<number | null>(null);

  const refreshWatchlist = async () => {
    setRefreshing(true);
    try {
      setItems(await api.getWatchlist());
    } finally {
      setRefreshing(false);
    }
  };

  const remove = async (signalId: number) => {
    setPendingId(signalId);
    try {
      await api.unwatchSignal(String(signalId));
      setItems((current) => current.filter((item) => item.id !== signalId));
    } finally {
      setPendingId(null);
    }
  };

  return (
    <section className="overflow-hidden rounded-card border border-line bg-ink-light">
      <div className="flex items-center justify-between border-b border-line px-4 py-2.5">
        <div className="flex items-center gap-2">
          <Eye className="h-4 w-4 text-accent" />
          <div>
            <h3 className="text-sm font-medium text-white">Active Watchlist</h3>
            <p className="text-2xs text-muted">Pinned trades with strategy-specific monitoring state.</p>
          </div>
        </div>
        <button
          type="button"
          onClick={refreshWatchlist}
          disabled={refreshing}
          className="inline-flex items-center gap-1 rounded-card bg-surface px-2.5 py-1.5 text-xs text-muted transition hover:bg-panel-hover hover:text-white disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {items.length === 0 ? (
        <div className="px-4 py-8 text-sm text-muted">No watched signals yet. Pin a signal to keep monitoring thesis strength and exit guidance.</div>
      ) : (
        <div className="overflow-x-auto">
          <table className="data-table w-full">
            <thead className="bg-ink-light">
              <tr>
                <th className="px-3 py-2 text-left text-xs font-medium text-muted">Symbol</th>
                <th className="px-3 py-2 text-left text-xs font-medium text-muted">State</th>
                <th className="px-3 py-2 text-left text-xs font-medium text-muted">Action</th>
                <th className="px-3 py-2 text-left text-xs font-medium text-muted">Price</th>
                <th className="px-3 py-2 text-left text-xs font-medium text-muted">Updated</th>
                <th className="px-3 py-2 text-left text-xs font-medium text-muted">Manage</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.id}>
                  <td className="px-3 py-2.5">
                    <Link href={`/signals/${item.id}`} className="font-mono text-sm font-semibold text-white hover:text-accent">
                      {item.symbol}
                    </Link>
                    <div className="mt-0.5 text-2xs text-muted">{item.strategy}</div>
                  </td>
                  <td className="px-3 py-2.5">
                    <span className={`inline-block rounded px-1.5 py-0.5 text-2xs font-medium ${stateTone(item.management_state)}`}>
                      {prettyState(item.management_state)}
                    </span>
                  </td>
                  <td className="px-3 py-2.5 text-xs text-slate-300">{prettyAction(item.recommended_action)}</td>
                  <td className="px-3 py-2.5 font-mono text-sm tabular-nums text-white">{item.latest_market_price?.toFixed(2) ?? "-"}</td>
                  <td className="px-3 py-2.5 text-xs text-muted">
                    {item.last_refreshed_at ? <LocalTimeText iso={item.last_refreshed_at} /> : <span>-</span>}
                  </td>
                  <td className="px-3 py-2.5">
                    <div className="flex items-center gap-2">
                      <Link href={`/signals/${item.id}`} className="rounded-card bg-surface px-2 py-1 text-2xs text-muted transition hover:bg-panel-hover hover:text-white">
                        Open
                      </Link>
                      <button
                        type="button"
                        onClick={() => remove(item.id)}
                        disabled={pendingId === item.id}
                        className="inline-flex items-center gap-1 rounded-card bg-surface px-2 py-1 text-2xs text-muted transition hover:bg-panel-hover hover:text-danger disabled:opacity-50"
                      >
                        <X className="h-3 w-3" />
                        Remove
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function prettyState(value: string) {
  return value.replaceAll("_", " ");
}

function prettyAction(value: string) {
  if (value === "tighten_stop") return "Tighten stop";
  return value.replaceAll("_", " ");
}

function stateTone(value: string) {
  if (value === "healthy") return "border border-success/20 bg-success/10 text-success";
  if (value === "at_risk" || value === "extended" || value === "stale") return "border border-warning/20 bg-warning/10 text-warning";
  if (value === "invalidated" || value === "closed_loss") return "border border-danger/20 bg-danger/10 text-danger";
  if (value === "closed_win" || value === "closed_gain") return "border border-success/20 bg-success/10 text-success";
  return "border border-line bg-surface text-muted";
}
