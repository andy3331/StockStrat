"use client";

import { useEffect, useState } from "react";
import { Plus, RotateCcw, Search } from "lucide-react";

import { api } from "@/lib/api";
import { UniverseStatus } from "@/lib/types";

export default function UniversePage() {
  const [universe, setUniverse] = useState<UniverseStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [expanding, setExpanding] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [query, setQuery] = useState("");
  const [message, setMessage] = useState<string | null>(null);

  const fetchUniverse = async () => {
    setLoading(true);
    try {
      const data = await api.getUniverse();
      setUniverse(data);
    } catch {
      setMessage("Failed to load universe data.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchUniverse();
  }, []);

  const handleExpand = async () => {
    setExpanding(true);
    setMessage(null);
    try {
      const result = await api.expandUniverse();
      setMessage(`Added ${result.added} new symbols (${result.total} total in S&P 500).`);
      await fetchUniverse();
    } catch {
      setMessage("Failed to expand universe. Check API connectivity.");
    } finally {
      setExpanding(false);
    }
  };

  const handleToggle = async (ticker: string, currentlyActive: boolean) => {
    try {
      await api.toggleSymbol(ticker, !currentlyActive);
      await fetchUniverse();
    } catch {
      setMessage(`Failed to toggle ${ticker}.`);
    }
  };

  const normalizedQuery = query.trim().toLowerCase();
  const sectors = universe?.sectors ?? {};
  const filteredSectors = Object.entries(sectors)
    .map(([sector, symbols]) => ({
      sector,
      symbols: normalizedQuery
        ? symbols.filter((s) => s.ticker.toLowerCase().includes(normalizedQuery))
        : symbols,
    }))
    .filter((s) => s.symbols.length > 0)
    .sort((a, b) => b.symbols.length - a.symbols.length);

  return (
    <div className="space-y-4">
      <div className="mb-1">
        <div className="flex items-center gap-2">
          <span className="text-2xs font-medium uppercase tracking-wider text-accent">Universe</span>
          <span className="h-px flex-1 bg-line" />
        </div>
        <h2 className="mt-2 text-lg font-semibold text-white">Symbol Universe</h2>
        <p className="mt-1 max-w-2xl text-sm text-muted">
          {universe ? `${universe.active} active / ${universe.total} total symbols` : "Loading..."}
        </p>
      </div>

      {/* Controls bar */}
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 rounded-card border border-line bg-surface px-3 py-2">
          <Search className="h-3.5 w-3.5 text-muted" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search ticker..."
            className="w-[160px] bg-transparent text-xs text-white outline-none placeholder:text-muted"
          />
        </label>

        <button
          type="button"
          onClick={handleExpand}
          disabled={expanding}
          className="inline-flex items-center gap-1.5 rounded-card border border-accent/20 bg-accent/10 px-3 py-2 text-xs font-medium text-accent transition hover:bg-accent/20 disabled:opacity-50"
        >
          <Plus className="h-3.5 w-3.5" />
          {expanding ? "Expanding..." : "Expand to S&P 500"}
        </button>

        <button
          type="button"
          onClick={async () => {
            setResetting(true);
            setMessage(null);
            try {
              const result = await api.resetUniverseDefaults();
              setMessage(`Reset to defaults: ${result.total_active} active symbols.`);
              await fetchUniverse();
            } catch {
              setMessage("Failed to reset defaults.");
            } finally {
              setResetting(false);
            }
          }}
          disabled={resetting}
          className="inline-flex items-center gap-1.5 rounded-card border border-line bg-surface px-3 py-2 text-xs font-medium text-muted transition hover:text-white hover:bg-panel-hover disabled:opacity-50"
        >
          <RotateCcw className="h-3.5 w-3.5" />
          {resetting ? "Resetting..." : "Reset to defaults (~100)"}
        </button>
      </div>

      {message ? (
        <div className="rounded-card border border-accent/20 bg-accent/5 px-3 py-2 text-xs text-accent">
          {message}
        </div>
      ) : null}

      {/* Sector grid */}
      {loading ? (
        <div className="py-12 text-center text-sm text-muted">Loading universe...</div>
      ) : (
        <div className="space-y-4">
          {filteredSectors.map(({ sector, symbols }) => (
            <section key={sector} className="rounded-card border border-line bg-ink-light p-3">
              <div className="mb-2 flex items-center gap-2">
                <h3 className="text-2xs font-medium text-muted">{sector}</h3>
                <span className="text-2xs text-muted/60">{symbols.length}</span>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {symbols.map((sym) => (
                  <button
                    key={sym.ticker}
                    type="button"
                    onClick={() => handleToggle(sym.ticker, sym.active)}
                    className={`group inline-flex items-center gap-1 rounded px-2 py-1 font-mono text-2xs transition ${
                      sym.active
                        ? "border border-line bg-surface text-white hover:border-accent/30"
                        : "border border-line/50 bg-ink text-muted/50 hover:border-line"
                    }`}
                    title={sym.active ? `Disable ${sym.ticker}` : `Enable ${sym.ticker}`}
                  >
                    <span>{sym.ticker}</span>
                  </button>
                ))}
              </div>
            </section>
          ))}
        </div>
      )}
    </div>
  );
}
