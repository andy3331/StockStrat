import { TickerResearchWorkbench } from "@/components/ticker-research-workbench";
import { api } from "@/lib/api";

export default async function TickerPage({
  searchParams,
}: {
  searchParams: { ticker?: string; timeframe?: string; indicators?: string };
}) {
  const ticker = (searchParams.ticker ?? "SPY").toUpperCase();
  const timeframe = normalizeTimeframe(searchParams.timeframe);
  const indicators = (searchParams.indicators ?? "playbit_ema")
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);

  let initialAnalysis = null;
  try {
    initialAnalysis = await api.getTickerAnalysis(ticker, timeframe, indicators);
  } catch {
    initialAnalysis = null;
  }

  return (
    <TickerResearchWorkbench
      initialTicker={ticker}
      initialTimeframe={timeframe}
      initialAnalysis={initialAnalysis}
    />
  );
}

function normalizeTimeframe(value?: string): "5m" | "15m" | "1d" | "1w" {
  if (value === "5m" || value === "15m" || value === "1d" || value === "1w") {
    return value;
  }
  return "1d";
}
