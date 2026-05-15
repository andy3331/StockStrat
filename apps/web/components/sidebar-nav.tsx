"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { FormEvent, useState } from "react";
import {
  Crosshair,
  FlaskConical,
  GraduationCap,
  BarChart3,
  Globe,
  Search,
} from "lucide-react";
import type { ReactNode } from "react";

const nav: { href: string; label: string; icon: ReactNode }[] = [
  { href: "/", label: "Screener", icon: <Crosshair className="h-3.5 w-3.5" /> },
  { href: "/ticker", label: "Ticker", icon: <Search className="h-3.5 w-3.5" /> },
  { href: "/backtest", label: "Backtest", icon: <FlaskConical className="h-3.5 w-3.5" /> },
  { href: "/strategy-lab", label: "Strategies", icon: <BarChart3 className="h-3.5 w-3.5" /> },
  { href: "/learning-monitor", label: "Learning", icon: <GraduationCap className="h-3.5 w-3.5" /> },
  { href: "/universe", label: "Universe", icon: <Globe className="h-3.5 w-3.5" /> },
];

export function SidebarNav() {
  const pathname = usePathname();
  const router = useRouter();
  const [tickerInput, setTickerInput] = useState("");

  const submitTicker = (event: FormEvent) => {
    event.preventDefault();
    const cleaned = tickerInput.trim().toUpperCase();
    if (!cleaned) return;
    router.push(`/ticker?ticker=${encodeURIComponent(cleaned)}`);
    setTickerInput(cleaned);
  };

  return (
    <nav className="flex-1 space-y-0.5 px-2 py-3">
      <form onSubmit={submitTicker} className="mb-3 px-1">
        <label className="flex items-center gap-2 rounded-card border border-line bg-surface px-3 py-2">
          <Search className="h-3.5 w-3.5 text-muted" />
          <input
            value={tickerInput}
            onChange={(event) => setTickerInput(event.target.value.toUpperCase())}
            placeholder="Jump to ticker"
            className="w-full bg-transparent text-xs text-white outline-none placeholder:text-muted"
          />
        </label>
      </form>
      {nav.map((item) => {
        const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
        return (
          <Link
            key={item.href}
            href={item.href as any}
            className={`group flex items-center gap-2.5 rounded-card px-3 py-2 text-sm transition-colors ${
              active
                ? "bg-accent/10 text-white"
                : "text-slate-400 hover:bg-panel-hover hover:text-white"
            }`}
          >
            <span
              className={`flex h-5 w-5 items-center justify-center rounded transition-colors ${
                active
                  ? "bg-accent/15 text-accent"
                  : "bg-surface text-muted group-hover:bg-accent/15 group-hover:text-accent"
              }`}
            >
              {item.icon}
            </span>
            <span>{item.label}</span>
          </Link>
        );
      })}
    </nav>
  );
}
