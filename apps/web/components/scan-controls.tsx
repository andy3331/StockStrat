"use client";

import { useEffect, useRef, useState, useTransition } from "react";
import { useRouter } from "next/navigation";
import { LoaderCircle, Radar } from "lucide-react";

import { LocalTimeText } from "@/components/local-time-text";
import { ScanRunStatus } from "@/lib/types";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";
const SCAN_STATE_KEY = "stockstrat:scan-state";

const options = [
  { value: "short", label: "Short" },
  { value: "medium", label: "Swing" },
  { value: "long", label: "Position" },
  { value: "all", label: "All" },
];

type ScanState = {
  status: "idle" | "running" | "success" | "error";
  startedAt: number | null;
};

type ScheduledScanMap = {
  short: ScanRunStatus | null;
  medium: ScanRunStatus | null;
  long: ScanRunStatus | null;
};

function loadScanState(): ScanState {
  if (typeof window === "undefined") return { status: "idle", startedAt: null };
  try {
    const raw = localStorage.getItem(SCAN_STATE_KEY);
    if (!raw) return { status: "idle", startedAt: null };
    const parsed = JSON.parse(raw) as ScanState;
    if (parsed.status === "running" && parsed.startedAt) {
      const age = Date.now() - parsed.startedAt;
      if (age > 5 * 60 * 1000) return { status: "idle", startedAt: null };
    }
    if ((parsed.status === "success" || parsed.status === "error") && parsed.startedAt) {
      const age = Date.now() - parsed.startedAt;
      if (age > 10_000) return { status: "idle", startedAt: null };
    }
    return parsed;
  } catch {
    return { status: "idle", startedAt: null };
  }
}

function saveScanState(state: ScanState) {
  try {
    localStorage.setItem(SCAN_STATE_KEY, JSON.stringify(state));
  } catch {}
}

export function ScanControls({
  provider,
  feed,
  endpoint,
  lastScanAt,
  lastManualScan,
  lastScheduledScan,
  lastScheduledScanByHorizon,
}: {
  provider: string;
  feed: string;
  endpoint: string;
  lastScanAt?: string | null;
  lastManualScan?: ScanRunStatus | null;
  lastScheduledScan?: ScanRunStatus | null;
  lastScheduledScanByHorizon?: ScheduledScanMap | null;
}) {
  const router = useRouter();
  const [horizon, setHorizon] = useState("all");
  const [status, setStatus] = useState<ScanState["status"]>("idle");
  const [isPending, startTransition] = useTransition();
  const [elapsed, setElapsed] = useState(0);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    const saved = loadScanState();
    if (saved.status === "running" && saved.startedAt) {
      setStatus("running");
      setElapsed(Math.floor((Date.now() - saved.startedAt) / 1000));
    } else {
      setStatus(saved.status);
    }
  }, []);

  useEffect(() => {
    if (status === "running") {
      timerRef.current = setInterval(() => setElapsed((e) => e + 1), 1000);
    } else if (timerRef.current) {
      clearInterval(timerRef.current);
    }
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, [status]);

  useEffect(() => {
    if (status === "running") {
      return;
    }
    if (status === "success" || status === "error") {
      saveScanState({ status, startedAt: Date.now() });
      const timer = setTimeout(() => {
        setStatus("idle");
        saveScanState({ status: "idle", startedAt: null });
      }, status === "success" ? 4000 : 5000);
      return () => clearTimeout(timer);
    }
    saveScanState({ status: "idle", startedAt: null });
  }, [status]);

  const handleScan = async () => {
    const now = Date.now();
    setStatus("running");
    setElapsed(0);
    saveScanState({ status: "running", startedAt: now });

    const controller = new AbortController();
    abortRef.current = controller;
    const timeout = setTimeout(() => controller.abort(), 5 * 60 * 1000);

    try {
      const response = await fetch(`${API_BASE_URL}/scanner/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          horizon: horizon === "all" ? null : horizon,
          replace_existing: true,
        }),
        signal: controller.signal,
      });

      clearTimeout(timeout);
      if (!response.ok) throw new Error("Scan failed");

      setStatus("success");
      startTransition(() => {
        router.refresh();
      });
    } catch {
      clearTimeout(timeout);
      setStatus("error");
    }
  };

  const hasAnyAuto =
    Boolean(lastScheduledScanByHorizon?.short?.completed_at) ||
    Boolean(lastScheduledScanByHorizon?.medium?.completed_at) ||
    Boolean(lastScheduledScanByHorizon?.long?.completed_at) ||
    Boolean(lastScheduledScan?.completed_at);

  return (
    <div className="flex flex-col gap-2 rounded-card border border-line bg-ink-light px-3 py-3 sm:flex-row sm:items-center sm:gap-3 sm:py-2">
      <div className="flex items-center gap-2">
        <div className="inline-flex h-7 w-7 items-center justify-center rounded-card border border-accent/20 bg-accent/10 text-accent">
          <Radar className="h-3.5 w-3.5" />
        </div>
        <div>
          <p className="text-xs font-semibold text-white">Manual scan</p>
          <p className="text-2xs text-muted">
            Run an on-demand scan now. Automatic scheduled scans still continue in the background.
          </p>
        </div>
      </div>

      <div className="hidden h-8 w-px bg-line lg:block" />

      <div className="hidden items-center gap-1.5 sm:flex">
        <span className={`inline-block h-1.5 w-1.5 rounded-full ${provider === "alpaca" ? "bg-success" : "bg-warning"}`} />
        <span className="text-2xs text-muted">{provider}</span>
        <span className="text-2xs text-line-strong">|</span>
        <span className="text-2xs text-muted">{feed}</span>
      </div>

      <div className="h-4 w-px bg-line hidden sm:block" />

      <div className="hidden min-w-[280px] sm:block">
        {lastScheduledScanByHorizon?.short?.completed_at ? (
          <p className="text-2xs text-muted">
            Auto short: <span className="text-slate-300"><LastScanAge iso={lastScheduledScanByHorizon.short.completed_at} /></span>
            <span className="text-muted/70"> · {lastScheduledScanByHorizon.short.signals_created} signal{lastScheduledScanByHorizon.short.signals_created === 1 ? "" : "s"}</span>
          </p>
        ) : lastScheduledScan?.completed_at ? (
          <p className="text-2xs text-muted">
            Auto: <span className="text-slate-300"><LastScanAge iso={lastScheduledScan.completed_at} /></span>
            <span className="text-muted/70"> · {prettyHorizon(lastScheduledScan.horizon)} · {lastScheduledScan.signals_created} signal{lastScheduledScan.signals_created === 1 ? "" : "s"}</span>
          </p>
        ) : null}
        {lastScheduledScanByHorizon?.medium?.completed_at ? (
          <p className="mt-0.5 text-2xs text-muted">
            Auto swing: <span className="text-slate-300"><LastScanAge iso={lastScheduledScanByHorizon.medium.completed_at} /></span>
            <span className="text-muted/70"> · {lastScheduledScanByHorizon.medium.signals_created} signal{lastScheduledScanByHorizon.medium.signals_created === 1 ? "" : "s"}</span>
          </p>
        ) : null}
        {lastScheduledScanByHorizon?.long?.completed_at ? (
          <p className="mt-0.5 text-2xs text-muted">
            Auto position: <span className="text-slate-300"><LastScanAge iso={lastScheduledScanByHorizon.long.completed_at} /></span>
            <span className="text-muted/70"> · {lastScheduledScanByHorizon.long.signals_created} signal{lastScheduledScanByHorizon.long.signals_created === 1 ? "" : "s"}</span>
          </p>
        ) : null}
        {lastManualScan?.completed_at ? (
          <p className="mt-0.5 text-2xs text-muted">
            Manual: <span className="text-slate-300"><LastScanAge iso={lastManualScan.completed_at} /></span>
            <span className="text-muted/70"> · {prettyHorizon(lastManualScan.horizon)} · {lastManualScan.signals_created} signal{lastManualScan.signals_created === 1 ? "" : "s"}</span>
          </p>
        ) : null}
        {!hasAnyAuto && !lastManualScan?.completed_at ? (
          <span className="text-2xs text-muted/50">No completed scans yet</span>
        ) : null}
        {lastScanAt ? (
          <LocalTimeText
            iso={lastScanAt}
            options={{ month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }}
            fallback=""
            className="sr-only"
            titleOptions={{ month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit" }}
          />
        ) : null}
      </div>

      <div className="h-4 w-px bg-line hidden sm:block" />

      <div className="flex gap-1">
        {options.map((option) => {
          const active = horizon === option.value;
          return (
            <button
              key={option.value}
              type="button"
              onClick={() => setHorizon(option.value)}
              className={`rounded px-2.5 py-1 text-xs font-medium transition ${
                active ? "bg-accent/12 text-accent" : "text-muted hover:bg-panel-hover hover:text-white"
              }`}
            >
              {option.label}
            </button>
          );
        })}
      </div>

      <div className="flex-1" />

      <button
        type="button"
        onClick={handleScan}
        disabled={isPending || status === "running"}
        className={`inline-flex min-w-[148px] items-center justify-center gap-1.5 rounded-card px-3 py-2 text-xs font-semibold transition disabled:opacity-50 ${
          status === "success"
            ? "bg-success/12 text-success"
            : status === "error"
              ? "bg-danger/12 text-danger"
              : "bg-accent text-ink hover:bg-accent/90"
        }`}
      >
        {status === "running" ? <LoaderCircle className="h-3 w-3 animate-spin" /> : null}
        <span>
          {status === "running"
            ? `Scanning... ${elapsed}s`
            : status === "success"
              ? "Scan complete"
              : status === "error"
                ? "Scan failed"
                : `Run ${options.find((option) => option.value === horizon)?.label ?? "All"} scan`}
        </span>
      </button>
    </div>
  );
}

function LastScanAge({ iso }: { iso: string }) {
  const [now, setNow] = useState<number | null>(null);

  useEffect(() => {
    const update = () => setNow(Date.now());
    update();
    const id = setInterval(update, 30_000);
    return () => clearInterval(id);
  }, []);

  if (now === null) {
    return <span suppressHydrationWarning>recently</span>;
  }

  const diff = now - new Date(iso).getTime();
  const mins = Math.floor(diff / 60_000);
  const hours = Math.floor(mins / 60);

  let label: string;
  if (mins < 1) label = "just now";
  else if (mins < 60) label = `${mins}m ago`;
  else if (hours < 24) label = `${hours}h ${mins % 60}m ago`;
  else label = `${Math.floor(hours / 24)}d ago`;

  return <span>{label}</span>;
}

function prettyHorizon(value: string) {
  if (value === "short") return "Short";
  if (value === "medium") return "Swing";
  if (value === "long") return "Position";
  return "All";
}
