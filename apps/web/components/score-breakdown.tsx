export function ScoreBreakdown({ breakdown }: { breakdown: Record<string, number> }) {
  const maxVal = Math.max(...Object.values(breakdown), 1);

  return (
    <div className="space-y-1.5">
      {Object.entries(breakdown)
        .sort((a, b) => b[1] - a[1])
        .map(([key, value]) => (
          <div key={key} className="flex items-center gap-2">
            <span className="w-[100px] truncate text-2xs text-muted capitalize">{key.replaceAll("_", " ")}</span>
            <div className="relative h-1.5 flex-1 overflow-hidden rounded-full bg-surface">
              <div
                className="absolute inset-y-0 left-0 rounded-full bg-accent/50"
                style={{ width: `${(value / maxVal) * 100}%` }}
              />
            </div>
            <span className="w-8 text-right font-mono text-2xs text-white tabular-nums">{value.toFixed(1)}</span>
          </div>
        ))}
    </div>
  );
}
