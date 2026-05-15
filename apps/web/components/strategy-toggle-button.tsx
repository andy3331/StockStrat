"use client";

import { LoaderCircle, Power, PowerOff } from "lucide-react";
import { useState } from "react";

import { api } from "@/lib/api";

export function StrategyToggleButton({
  strategyId,
  initialEnabled,
  onChange,
}: {
  strategyId: number;
  initialEnabled: boolean;
  onChange?: (enabled: boolean, guidance: string) => void;
}) {
  const [enabled, setEnabled] = useState(initialEnabled);
  const [loading, setLoading] = useState(false);

  async function handleToggle() {
    if (loading) return;
    setLoading(true);
    try {
      const nextEnabled = !enabled;
      const result = await api.toggleStrategy(strategyId, nextEnabled);
      setEnabled(result.enabled);
      onChange?.(result.enabled, result.current_guidance);
    } finally {
      setLoading(false);
    }
  }

  return (
    <button
      type="button"
      onClick={handleToggle}
      disabled={loading}
      className={`inline-flex items-center gap-2 rounded-card border px-3 py-2 text-xs font-medium transition ${
        enabled
          ? "border-success/20 bg-success/10 text-success hover:bg-success/15"
          : "border-danger/20 bg-danger/10 text-danger hover:bg-danger/15"
      } disabled:cursor-not-allowed disabled:opacity-60`}
    >
      {loading ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : enabled ? <Power className="h-3.5 w-3.5" /> : <PowerOff className="h-3.5 w-3.5" />}
      <span>{enabled ? "Enabled" : "Disabled"}</span>
    </button>
  );
}
