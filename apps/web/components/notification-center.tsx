"use client";

import Link from "next/link";
import { Bell, BellRing, ExternalLink, LoaderCircle, RefreshCw, Settings2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { LocalTimeText } from "@/components/local-time-text";
import { api } from "@/lib/api";
import { RankedSignal } from "@/lib/types";

const POLL_MS = 60_000;
const STORAGE_BROWSER_KEY = "stockstrat.browser-alerts";
const STORAGE_IN_APP_KEY = "stockstrat.in-app-alerts";

type FeedItem = Pick<RankedSignal, "id" | "symbol" | "strategy" | "signal_time" | "confidence" | "horizon" | "scan_batch_id">;

export function NotificationCenter() {
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(true);
  const [browserEnabled, setBrowserEnabled] = useState(false);
  const [inAppEnabled, setInAppEnabled] = useState(true);
  const [permission, setPermission] = useState<NotificationPermission>("default");
  const [feed, setFeed] = useState<FeedItem[]>([]);
  const [unread, setUnread] = useState(0);
  const knownIdsRef = useRef<Set<string>>(new Set());
  const initializedRef = useRef(false);

  useEffect(() => {
    setBrowserEnabled(window.localStorage.getItem(STORAGE_BROWSER_KEY) === "true");
    const storedInApp = window.localStorage.getItem(STORAGE_IN_APP_KEY);
    setInAppEnabled(storedInApp === null ? true : storedInApp === "true");
    if ("Notification" in window) {
      setPermission(Notification.permission);
    }
  }, []);

  useEffect(() => {
    window.localStorage.setItem(STORAGE_BROWSER_KEY, String(browserEnabled));
  }, [browserEnabled]);

  useEffect(() => {
    window.localStorage.setItem(STORAGE_IN_APP_KEY, String(inAppEnabled));
  }, [inAppEnabled]);

  useEffect(() => {
    let cancelled = false;

    async function pollSignals() {
      try {
        if (!cancelled) setLoading(true);
        const [shortSignals, mediumSignals, longSignals] = await Promise.all([
          api.getTopSignals("short"),
          api.getTopSignals("medium"),
          api.getTopSignals("long"),
        ]);
        const signals = [...shortSignals, ...mediumSignals, ...longSignals]
          .sort((left, right) => new Date(right.signal_time).getTime() - new Date(left.signal_time).getTime())
          .slice(0, 30);
        if (cancelled) return;

        const freshSignals = signals.filter((signal) => !knownIdsRef.current.has(signalKey(signal)));
        signals.forEach((signal) => knownIdsRef.current.add(signalKey(signal)));

        if (!initializedRef.current) {
          initializedRef.current = true;
          setLoading(false);
          return;
        }

        if (freshSignals.length > 0) {
          const additions = freshSignals.map((signal) => ({
            id: signal.id,
            symbol: signal.symbol,
            strategy: signal.strategy,
            signal_time: signal.signal_time,
            confidence: signal.confidence,
            horizon: signal.horizon,
            scan_batch_id: signal.scan_batch_id,
          }));

          if (inAppEnabled) {
            setFeed((current) => [...additions, ...current].slice(0, 10));
            setUnread((current) => current + additions.length);
          }

          if (browserEnabled && permission === "granted" && "Notification" in window) {
            additions.forEach((item) => {
              const notification = new Notification(`New ${item.horizon} signal: ${item.symbol}`, {
                body: `${item.strategy} scored ${item.confidence.toFixed(0)} at ${new Intl.DateTimeFormat(undefined, {
                  month: "short",
                  day: "numeric",
                  hour: "numeric",
                  minute: "2-digit",
                }).format(new Date(item.signal_time))}.`,
              });
              notification.onclick = () => {
                window.focus();
                window.location.href = `/signals/${item.id}`;
              };
            });
          }
        }
      } catch {
        // Keep the last known feed if polling fails.
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    void pollSignals();
    const intervalId = window.setInterval(() => {
      void pollSignals();
    }, POLL_MS);

    return () => {
      cancelled = true;
      window.clearInterval(intervalId);
    };
  }, [browserEnabled, inAppEnabled, permission]);

  async function requestPermission() {
    if (!("Notification" in window)) return;
    const nextPermission = await Notification.requestPermission();
    setPermission(nextPermission);
    if (nextPermission === "granted") {
      setBrowserEnabled(true);
    }
  }

  function handleOpenToggle() {
    setOpen((current) => {
      const next = !current;
      if (next) setUnread(0);
      return next;
    });
  }

  return (
    <div className="fixed right-3 top-3 z-50 sm:right-4 sm:top-4">
      <div className="relative">
        <button
          type="button"
          onClick={handleOpenToggle}
          className="inline-flex items-center gap-2 rounded-card border border-line bg-ink-light px-3 py-2 text-sm text-white shadow-lg transition hover:border-accent/25 hover:bg-panel-hover"
        >
          {unread > 0 ? <BellRing className="h-4 w-4 text-accent" /> : <Bell className="h-4 w-4 text-muted" />}
          <span>Alerts</span>
          {unread > 0 ? (
            <span className="rounded-full bg-accent px-1.5 py-0.5 text-2xs font-semibold text-ink">{unread}</span>
          ) : null}
        </button>

        {open ? (
          <div className="absolute right-0 mt-2 w-[360px] max-w-[calc(100vw-24px)] rounded-card border border-line bg-ink-light p-4 shadow-2xl">
            <div className="flex items-start justify-between gap-3">
              <div>
                <div className="flex items-center gap-2 text-xs uppercase tracking-[0.22em] text-accent">
                  <Settings2 className="h-3.5 w-3.5" />
                  <span>Signal alerts</span>
                </div>
               <p className="mt-2 text-sm text-slate-300">
                  Newly surfaced screener signals are checked every minute from the same latest-batch horizon feeds shown on the dashboard.
                </p>
              </div>
              {loading ? <LoaderCircle className="mt-0.5 h-4 w-4 animate-spin text-muted" /> : <RefreshCw className="mt-0.5 h-4 w-4 text-muted" />}
            </div>

            <div className="mt-4 space-y-2">
              <ToggleRow
                label="In-app feed"
                description="Show newly triggered signals in this tray."
                enabled={inAppEnabled}
                onToggle={() => setInAppEnabled((current) => !current)}
              />
              <ToggleRow
                label="Browser popups"
                description={
                  permission === "granted"
                    ? "Desktop notifications are enabled for this browser."
                    : permission === "denied"
                      ? "Browser notifications are blocked for this site."
                      : "Ask this browser for permission before showing popups."
                }
                enabled={browserEnabled && permission === "granted"}
                onToggle={() => {
                  if (permission === "granted") {
                    setBrowserEnabled((current) => !current);
                    return;
                  }
                  void requestPermission();
                }}
                actionLabel={permission !== "granted" ? "Allow" : undefined}
              />
            </div>

            <div className="mt-4 rounded-card border border-line bg-surface px-3 py-2 text-xs text-muted">
              Short scans run every 5 minutes from 10:05 AM to 3:55 PM ET on weekdays. Medium and long scans run after the close, and outcome tracking refreshes every 5 minutes.
            </div>

            <div className="mt-4">
              <div className="mb-2 flex items-center justify-between">
                <div className="text-sm font-medium text-white">Recent triggers</div>
                <Link href="/strategy-lab" className="inline-flex items-center gap-1 text-xs text-accent">
                  <span>View schedule</span>
                  <ExternalLink className="h-3 w-3" />
                </Link>
              </div>

              <div className="max-h-[320px] space-y-2 overflow-y-auto pr-1">
                {feed.length === 0 ? (
                  <div className="rounded-card border border-line bg-surface px-3 py-3 text-sm text-muted">
                    No newly detected signals yet in this browser session.
                  </div>
                ) : (
                  feed.map((item) => (
                    <Link
                      key={`${item.id}-${item.signal_time}`}
                      href={`/signals/${item.id}`}
                      className="block rounded-card border border-line bg-surface px-3 py-3 transition hover:border-accent/25 hover:bg-panel-hover"
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div>
                          <div className="flex items-center gap-2">
                            <span className="font-mono text-sm font-semibold text-white">{item.symbol}</span>
                            <span className="rounded bg-ink px-1.5 py-0.5 text-2xs text-accent">{item.horizon}</span>
                          </div>
                          <div className="mt-1 text-xs text-slate-300">{item.strategy}</div>
                        </div>
                        <div className="text-right">
                          <div className="font-mono text-sm text-white">{item.confidence.toFixed(0)}</div>
                          <div className="text-2xs text-muted">score</div>
                        </div>
                      </div>
                      <div className="mt-2 text-2xs text-muted">
                        <LocalTimeText
                          iso={item.signal_time}
                          options={{ month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }}
                          titleOptions={{ month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit" }}
                        />
                      </div>
                    </Link>
                  ))
                )}
              </div>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}

function signalKey(signal: Pick<RankedSignal, "id" | "scan_batch_id" | "signal_time">) {
  return `${signal.id}:${signal.scan_batch_id ?? signal.signal_time}`;
}

function ToggleRow({
  label,
  description,
  enabled,
  onToggle,
  actionLabel,
}: {
  label: string;
  description: string;
  enabled: boolean;
  onToggle: () => void;
  actionLabel?: string;
}) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-card border border-line bg-surface px-3 py-3">
      <div className="min-w-0">
        <div className="text-sm font-medium text-white">{label}</div>
        <div className="mt-0.5 text-xs text-muted">{description}</div>
      </div>
      <button
        type="button"
        onClick={onToggle}
        className={`shrink-0 rounded-card border px-3 py-1.5 text-xs font-medium transition ${
          enabled
            ? "border-success/20 bg-success/10 text-success"
            : "border-line bg-ink text-slate-300 hover:text-white"
        }`}
      >
        {actionLabel ?? (enabled ? "On" : "Off")}
      </button>
    </div>
  );
}
