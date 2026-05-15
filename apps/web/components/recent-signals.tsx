"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ChevronLeft, ChevronRight } from "lucide-react";

import { LocalTimeText } from "@/components/local-time-text";
import { RecentSignalItem } from "@/lib/types";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";
const PAGE_SIZE = 25;

type StatusFilter = "all" | "resolved" | "open";

const filterOptions: { value: StatusFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "resolved", label: "Resolved" },
  { value: "open", label: "Pending" },
];

export function RecentSignals({ items: initialItems }: { items: RecentSignalItem[] }) {
  const router = useRouter();
  const [items, setItems] = useState(initialItems);
  const [filter, setFilter] = useState<StatusFilter>("all");
  const [page, setPage] = useState(0);
  const [loading, setLoading] = useState(false);
  const [hasMore, setHasMore] = useState(initialItems.length >= PAGE_SIZE);

  const fetchPage = useCallback(async (pageNum: number, statusFilter: StatusFilter) => {
    setLoading(true);
    try {
      const params = new URLSearchParams({
        limit: String(PAGE_SIZE),
        offset: String(pageNum * PAGE_SIZE),
      });
      if (statusFilter !== "all") params.set("status_filter", statusFilter);
      const res = await fetch(`${API_BASE_URL}/signals/recent?${params}`);
      if (!res.ok) throw new Error("Failed to fetch");
      const data: RecentSignalItem[] = await res.json();
      setItems(data);
      setHasMore(data.length >= PAGE_SIZE);
    } catch {
      // Keep existing items on error.
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (page === 0 && filter === "all") return;
    fetchPage(page, filter);
  }, [page, filter, fetchPage]);

  const handleFilterChange = (nextFilter: StatusFilter) => {
    setFilter(nextFilter);
    setPage(0);
    if (nextFilter === "all" && page === 0) {
      fetchPage(0, nextFilter);
    }
  };

  const wins = items.filter((item) => (item.realized_pnl_pct ?? 0) > 0).length;
  const losses = items.filter((item) => (item.realized_pnl_pct ?? 0) < 0).length;
  const pending = items.filter((item) => item.outcome_label === "Pending").length;

  return (
    <section className="overflow-hidden rounded-card border border-line bg-ink-light">
      <div className="flex items-center justify-between border-b border-line px-4 py-2.5">
        <div className="flex items-center gap-3">
          <h3 className="text-sm font-medium text-white">Outcome tape</h3>
          <span className="text-2xs text-muted">
            {wins > 0 && <span className="text-success">{wins}W</span>}
            {wins > 0 && losses > 0 && " / "}
            {losses > 0 && <span className="text-danger">{losses}L</span>}
            {(wins > 0 || losses > 0) && pending > 0 && " / "}
            {pending > 0 && <span>{pending} pending</span>}
          </span>
        </div>

        <div className="flex items-center gap-2">
          <div className="flex gap-0.5 rounded bg-ink px-0.5 py-0.5">
            {filterOptions.map((opt) => (
              <button
                key={opt.value}
                type="button"
                onClick={() => handleFilterChange(opt.value)}
                className={`rounded px-2 py-0.5 text-2xs font-medium transition ${
                  filter === opt.value
                    ? "bg-accent/12 text-accent"
                    : "text-muted hover:text-white"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <div className="ml-2 flex items-center gap-1">
            <button
              type="button"
              onClick={() => setPage((currentPage) => Math.max(0, currentPage - 1))}
              disabled={page === 0 || loading}
              className="rounded p-0.5 text-muted hover:text-white disabled:cursor-not-allowed disabled:opacity-30"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
            </button>
            <span className="min-w-[3ch] text-center text-2xs tabular-nums text-muted">
              {page + 1}
            </span>
            <button
              type="button"
              onClick={() => setPage((currentPage) => currentPage + 1)}
              disabled={!hasMore || loading}
              className="rounded p-0.5 text-muted hover:text-white disabled:cursor-not-allowed disabled:opacity-30"
            >
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className={`data-table w-full ${loading ? "opacity-50" : ""}`}>
          <thead className="bg-ink-light">
            <tr>
              <th className="px-3 py-2 text-left text-xs font-medium text-muted">Symbol</th>
              <th className="px-3 py-2 text-left text-xs font-medium text-muted">Strategy</th>
              <th className="px-3 py-2 text-left text-xs font-medium text-muted">Time</th>
              <th className="px-3 py-2 text-left text-xs font-medium text-muted">Score</th>
              <th className="px-3 py-2 text-left text-xs font-medium text-muted">Outcome</th>
              <th className="px-3 py-2 text-left text-xs font-medium text-muted">Result</th>
            </tr>
          </thead>
          <tbody>
            {items.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-3 py-6 text-center text-sm text-muted">
                  No signals found
                </td>
              </tr>
            ) : (
              items.map((item) => (
                <tr
                  key={item.id}
                  className="cursor-pointer border-b border-line transition hover:bg-panel-hover"
                  onClick={() => router.push(`/signals/${item.id}`)}
                >
                  <td className="px-3 py-2">
                    <Link
                      href={`/signals/${item.id}`}
                      className="font-mono text-sm font-semibold text-white hover:text-accent"
                      onClick={(event) => event.stopPropagation()}
                    >
                      {item.symbol}
                    </Link>
                  </td>
                  <td className="px-3 py-2">
                    <span className="text-sm text-slate-300">{item.strategy}</span>
                    <span className="ml-1.5 text-2xs text-muted">{item.horizon}</span>
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 text-xs text-muted">
                    <LocalTimeText iso={item.signal_time} options={{ month: "short", day: "numeric" }} />
                    {" "}
                    <LocalTimeText
                      iso={item.signal_time}
                      options={{ hour: "numeric", minute: "2-digit" }}
                      className="text-muted/60"
                    />
                  </td>
                  <td className="px-3 py-2 font-mono text-sm tabular-nums text-white">
                    {item.confidence.toFixed(0)}
                  </td>
                  <td className="px-3 py-2">
                    <span className={`inline-block rounded px-1.5 py-0.5 text-2xs font-medium ${outcomeTone(item.outcome_label)}`}>
                      {item.outcome_label}
                    </span>
                  </td>
                  <td className={`px-3 py-2 font-mono text-xs tabular-nums ${resultTone(item.realized_pnl_pct)}`}>
                    {formatResult(item.realized_pnl_pct)}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function outcomeTone(value: string) {
  if (value === "Successful") return "border border-success/20 bg-success/10 text-success";
  if (value === "Stopped out") return "border border-danger/20 bg-danger/10 text-danger";
  if (value === "Expired gain") return "border border-success/20 bg-success/10 text-success";
  if (value === "Expired loss") return "border border-danger/20 bg-danger/10 text-danger";
  if (value === "Expired flat" || value === "Expired") return "border border-line bg-surface text-muted";
  return "border border-line bg-surface text-white";
}

function resultTone(value: number | null) {
  if (value === null) return "text-muted";
  if (value > 0) return "text-success";
  if (value < 0) return "text-danger";
  return "text-muted";
}

function formatResult(value: number | null) {
  if (value === null) return "-";
  if (value > 0) return `+${value}%`;
  if (value < 0) return `${value}%`;
  return "0.0%";
}
