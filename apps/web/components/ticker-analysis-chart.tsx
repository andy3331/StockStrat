"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  CandlestickSeries,
  ColorType,
  createChart,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
  type IChartApi,
  type LogicalRange,
  type MouseEventParams,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";

import { LocalTimeText } from "@/components/local-time-text";

type ChartBar = {
  time: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};

type IndicatorLine = {
  key: string;
  label: string;
  color: string;
  points: Array<{
    time: string;
    value: number;
  }>;
};

type ProjectedSignal = {
  id: number;
  strategy: string;
  signal_time: string;
  entry: number;
  stop: number;
  target1: number;
  target2: number | null;
  entry_zone_low: number | null;
  entry_zone_high: number | null;
};

const TRADE_LEVEL_COLORS = {
  entry: "#38BDF8",
  stop: "#FB7185",
  target1: "#FACC15",
  target2: "#A78BFA",
  entryZone: "rgba(148, 163, 184, 0.9)",
} as const;

export function TickerAnalysisChart({
  data,
  indicatorLines,
  timeframe,
  currentState,
  projectedSignal,
}: {
  data: ChartBar[];
  indicatorLines: IndicatorLine[];
  timeframe: string;
  currentState: string | null;
  projectedSignal: ProjectedSignal | null;
}) {
  const priceShellRef = useRef<HTMLDivElement | null>(null);
  const volumeShellRef = useRef<HTMLDivElement | null>(null);
  const priceChartRef = useRef<HTMLDivElement | null>(null);
  const volumeChartRef = useRef<HTMLDivElement | null>(null);

  const chartData = useMemo(
    () =>
      [...data]
        .map((bar) => ({
          time: formatChartTime(bar.time),
          open: bar.open,
          high: bar.high,
          low: bar.low,
          close: bar.close,
          volume: bar.volume,
        }))
        .sort((a, b) => a.time - b.time),
    [data],
  );
  const [activeTime, setActiveTime] = useState<UTCTimestamp | null>(null);

  const candleLookup = useMemo(
    () =>
      new Map(
        chartData.map((bar) => [
          bar.time,
          {
            open: bar.open,
            high: bar.high,
            low: bar.low,
            close: bar.close,
            volume: bar.volume,
          },
        ]),
      ),
    [chartData],
  );

  const activeCandle =
    (activeTime !== null ? candleLookup.get(activeTime) : undefined) ??
    (chartData.length ? candleLookup.get(chartData[chartData.length - 1].time) : undefined);

  useEffect(() => {
    setActiveTime(chartData.length ? chartData[chartData.length - 1].time : null);
  }, [chartData]);

  useEffect(() => {
    if (
      !priceShellRef.current ||
      !volumeShellRef.current ||
      !priceChartRef.current ||
      !volumeChartRef.current ||
      !chartData.length
    ) {
      return;
    }

    const priceChart = createStyledChart(priceChartRef.current, 360);
    const volumeChart = createStyledChart(volumeChartRef.current, 112);

    const candleSeries = priceChart.addSeries(CandlestickSeries, {
      upColor: "#34D399",
      downColor: "#FB7185",
      borderVisible: false,
      wickUpColor: "#34D399",
      wickDownColor: "#FB7185",
      priceLineVisible: false,
    });
    candleSeries.setData(chartData);

    for (const indicatorLine of indicatorLines) {
      const series = priceChart.addSeries(LineSeries, {
        color: indicatorLine.color,
        lineWidth: indicatorLine.key.includes("playbit") ? 2 : 1,
        priceLineVisible: false,
        lastValueVisible: false,
      });
      series.setData(
        indicatorLine.points.map((point) => ({
          time: formatChartTime(point.time),
          value: point.value,
        })),
      );
    }

    if (projectedSignal) {
      const entrySeries = priceChart.addSeries(LineSeries, {
        color: TRADE_LEVEL_COLORS.entry,
        lineWidth: 2,
        lineStyle: 2,
        priceLineVisible: false,
        lastValueVisible: false,
      });
      entrySeries.setData(chartData.map((bar) => ({ time: bar.time, value: projectedSignal.entry })));

      const stopSeries = priceChart.addSeries(LineSeries, {
        color: TRADE_LEVEL_COLORS.stop,
        lineWidth: 2,
        lineStyle: 2,
        priceLineVisible: false,
        lastValueVisible: false,
      });
      stopSeries.setData(chartData.map((bar) => ({ time: bar.time, value: projectedSignal.stop })));

      const targetOneSeries = priceChart.addSeries(LineSeries, {
        color: TRADE_LEVEL_COLORS.target1,
        lineWidth: 2,
        lineStyle: 2,
        priceLineVisible: false,
        lastValueVisible: false,
      });
      targetOneSeries.setData(chartData.map((bar) => ({ time: bar.time, value: projectedSignal.target1 })));

      if (typeof projectedSignal.target2 === "number") {
        const targetTwoSeries = priceChart.addSeries(LineSeries, {
          color: TRADE_LEVEL_COLORS.target2,
          lineWidth: 2,
          lineStyle: 3,
          priceLineVisible: false,
          lastValueVisible: false,
        });
        targetTwoSeries.setData(chartData.map((bar) => ({ time: bar.time, value: projectedSignal.target2 })));
      }

      if (typeof projectedSignal.entry_zone_low === "number") {
        const zoneLowSeries = priceChart.addSeries(LineSeries, {
          color: TRADE_LEVEL_COLORS.entryZone,
          lineWidth: 1,
          lineStyle: 4,
          priceLineVisible: false,
          lastValueVisible: false,
        });
        zoneLowSeries.setData(chartData.map((bar) => ({ time: bar.time, value: projectedSignal.entry_zone_low })));
      }

      if (typeof projectedSignal.entry_zone_high === "number") {
        const zoneHighSeries = priceChart.addSeries(LineSeries, {
          color: TRADE_LEVEL_COLORS.entryZone,
          lineWidth: 1,
          lineStyle: 4,
          priceLineVisible: false,
          lastValueVisible: false,
        });
        zoneHighSeries.setData(chartData.map((bar) => ({ time: bar.time, value: projectedSignal.entry_zone_high })));
      }
    }

    const histogramSeries = volumeChart.addSeries(HistogramSeries, {
      color: "rgba(125, 211, 252, 0.65)",
      priceLineVisible: false,
      lastValueVisible: false,
      priceScaleId: "",
    });
    histogramSeries.priceScale().applyOptions({
      scaleMargins: {
        top: 0.1,
        bottom: 0,
      },
    });
    histogramSeries.setData(
      chartData.map((bar) => ({
        time: bar.time,
        value: bar.volume,
        color: bar.close >= bar.open ? "rgba(52, 211, 153, 0.7)" : "rgba(251, 113, 133, 0.7)",
      })),
    );

    const handleCrosshairMove = (param: MouseEventParams<Time>) => {
      if (typeof param.time === "number") {
        setActiveTime(param.time as UTCTimestamp);
        return;
      }
      setActiveTime(chartData.length ? chartData[chartData.length - 1].time : null);
    };

    priceChart.timeScale().fitContent();
    volumeChart.timeScale().fitContent();
    priceChart.subscribeCrosshairMove(handleCrosshairMove);

    let syncingRange = false;
    const linkVisibleRange = (source: IChartApi, target: IChartApi) => {
      source.timeScale().subscribeVisibleLogicalRangeChange((range: LogicalRange | null) => {
        if (syncingRange || range === null) return;
        syncingRange = true;
        target.timeScale().setVisibleLogicalRange(range);
        syncingRange = false;
      });
    };
    linkVisibleRange(priceChart, volumeChart);
    linkVisibleRange(volumeChart, priceChart);

    const syncChartSize = () => {
      if (!priceShellRef.current || !volumeShellRef.current) return;
      const priceWidth = priceShellRef.current.clientWidth - 24;
      const volumeWidth = volumeShellRef.current.clientWidth - 24;
      if (priceWidth > 0) priceChart.applyOptions({ width: priceWidth });
      if (volumeWidth > 0) volumeChart.applyOptions({ width: volumeWidth });
    };

    syncChartSize();

    const resizeObserver = new ResizeObserver(() => {
      window.requestAnimationFrame(syncChartSize);
    });
    resizeObserver.observe(priceShellRef.current);
    resizeObserver.observe(volumeShellRef.current);

    return () => {
      resizeObserver.disconnect();
      priceChart.unsubscribeCrosshairMove(handleCrosshairMove);
      priceChart.remove();
      volumeChart.remove();
    };
  }, [chartData, indicatorLines, projectedSignal]);

  if (!chartData.length) {
    return (
      <div className="h-72 rounded-[1.5rem] border border-dashed border-white/10 bg-black/20 p-4 text-sm text-slate-500">
        No chart data is available for this ticker yet.
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="grid gap-2 rounded-[1.25rem] border border-white/10 bg-black/20 p-3 text-xs text-slate-300 md:grid-cols-[auto_1fr_auto]">
        <InfoPill label="Timeframe" value={formatTimeframe(timeframe)} />
        <InfoPill label="Candles" value={`Each bar = ${formatTimeframeUnit(timeframe)}`} />
        <InfoPill label="PlayBit state" value={currentState ? prettyState(currentState) : "Not enough history"} />
      </div>

      {projectedSignal ? (
        <div className="rounded-[1.25rem] border border-accent/20 bg-accent/5 p-3 text-xs text-slate-200">
          <div className="text-2xs uppercase tracking-wide text-accent">Projected active signal</div>
          <div className="mt-1 text-sm text-white">
            {projectedSignal.strategy} |{" "}
            <LocalTimeText
              iso={projectedSignal.signal_time}
              options={{ month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }}
              titleOptions={{
                month: "short",
                day: "numeric",
                year: "numeric",
                hour: "numeric",
                minute: "2-digit",
                second: "2-digit",
              }}
            />
          </div>
          <div className="mt-2 text-xs text-slate-300">
            The chart is currently projecting this signal&apos;s live trade plan. Exact levels are listed once in the
            trade-level guide below.
          </div>
        </div>
      ) : null}

      {projectedSignal ? (
        <div className="rounded-[1.25rem] border border-white/10 bg-white/5 p-3 text-xs text-slate-200">
          <div className="text-2xs uppercase tracking-wide text-slate-400">Trade levels</div>
          <div className="mt-2 grid gap-2 md:grid-cols-2 xl:grid-cols-5">
            <LevelGuideChip
              label="Entry"
              color={TRADE_LEVEL_COLORS.entry}
              value={projectedSignal.entry.toFixed(2)}
              note="Primary trigger line"
            />
            <LevelGuideChip
              label="Stop"
              color={TRADE_LEVEL_COLORS.stop}
              value={projectedSignal.stop.toFixed(2)}
              note="Risk invalidation line"
            />
            <LevelGuideChip
              label="Target 1"
              color={TRADE_LEVEL_COLORS.target1}
              value={projectedSignal.target1.toFixed(2)}
              note="First profit objective"
            />
            {typeof projectedSignal.target2 === "number" ? (
              <LevelGuideChip
                label="Target 2"
                color={TRADE_LEVEL_COLORS.target2}
                value={projectedSignal.target2.toFixed(2)}
                note="Runner objective"
              />
            ) : null}
            {typeof projectedSignal.entry_zone_low === "number" ||
            typeof projectedSignal.entry_zone_high === "number" ? (
              <LevelGuideChip
                label="Entry zone"
                color={TRADE_LEVEL_COLORS.entryZone}
                value={`${typeof projectedSignal.entry_zone_low === "number" ? projectedSignal.entry_zone_low.toFixed(2) : "-"} to ${typeof projectedSignal.entry_zone_high === "number" ? projectedSignal.entry_zone_high.toFixed(2) : "-"}`}
                note="Preferred add / trigger band"
              />
            ) : null}
          </div>
        </div>
      ) : null}

      {activeCandle ? (
        <div className="grid gap-2 rounded-[1.25rem] border border-cyan-500/20 bg-cyan-500/5 p-3 text-xs text-slate-200 sm:grid-cols-3 lg:grid-cols-7">
          <InfoPill
            label="Hovered bar"
            value={
              activeTime != null || chartData[chartData.length - 1]?.time ? (
                <LocalTimeText
                  iso={new Date(((activeTime ?? chartData[chartData.length - 1]?.time ?? 0) as number) * 1000).toISOString()}
                  options={{ month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }}
                  titleOptions={{
                    month: "short",
                    day: "numeric",
                    year: "numeric",
                    hour: "numeric",
                    minute: "2-digit",
                    second: "2-digit",
                  }}
                />
              ) : (
                "-"
              )
            }
          />
          <InfoPill label="Open" value={activeCandle.open.toFixed(2)} />
          <InfoPill label="High" value={activeCandle.high.toFixed(2)} />
          <InfoPill label="Low" value={activeCandle.low.toFixed(2)} />
          <InfoPill label="Close" value={activeCandle.close.toFixed(2)} />
          <InfoPill label="Volume" value={formatVolume(activeCandle.volume)} />
          <InfoPill
            label="Body"
            value={`${activeCandle.close >= activeCandle.open ? "+" : ""}${(activeCandle.close - activeCandle.open).toFixed(2)}`}
          />
        </div>
      ) : null}

      <div className="flex flex-wrap gap-2 text-xs text-slate-300">
        {projectedSignal ? (
          <>
            <LegendChip label="Entry" color={TRADE_LEVEL_COLORS.entry} />
            <LegendChip label="Stop" color={TRADE_LEVEL_COLORS.stop} />
            <LegendChip label="Target 1" color={TRADE_LEVEL_COLORS.target1} />
            {typeof projectedSignal.target2 === "number" ? (
              <LegendChip label="Target 2" color={TRADE_LEVEL_COLORS.target2} />
            ) : null}
            {typeof projectedSignal.entry_zone_low === "number" ||
            typeof projectedSignal.entry_zone_high === "number" ? (
              <LegendChip label="Entry zone" color={TRADE_LEVEL_COLORS.entryZone} />
            ) : null}
          </>
        ) : null}
        {indicatorLines.map((line) => (
          <LegendChip key={line.key} label={line.label} color={line.color} />
        ))}
      </div>
      <div className="rounded-[1rem] border border-white/10 bg-white/5 px-3 py-2 text-xs text-slate-400">
        Price and volume are locked to the same zoom range so bar alignment stays exact as you pan or zoom out.
      </div>

      <div ref={priceShellRef} className="h-80 overflow-hidden rounded-[1.5rem] border border-white/10 bg-black/20 p-3">
        <div ref={priceChartRef} className="h-full w-full overflow-hidden" />
      </div>
      <div ref={volumeShellRef} className="h-28 overflow-hidden rounded-[1.5rem] border border-white/10 bg-black/20 p-3">
        <div ref={volumeChartRef} className="h-full w-full overflow-hidden" />
      </div>
    </div>
  );
}

function InfoPill({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex min-h-[58px] flex-col justify-center rounded-[1.25rem] border border-white/10 bg-white/5 px-3 py-2">
      <span className="text-slate-500">{label}</span>
      <span className="mt-1 leading-tight text-white">{value}</span>
    </div>
  );
}

function LegendChip({ label, color }: { label: string; color: string }) {
  return (
    <div className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/5 px-3 py-1">
      <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: color }} />
      <span>{label}</span>
    </div>
  );
}

function LevelGuideChip({
  label,
  color,
  value,
  note,
}: {
  label: string;
  color: string;
  value: string;
  note: string;
}) {
  return (
    <div className="rounded-[1rem] border border-white/10 bg-black/20 px-3 py-2">
      <div className="flex items-center gap-2">
        <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: color }} />
        <span className="text-slate-400">{label}</span>
      </div>
      <div className="mt-1 text-sm text-white">{value}</div>
      <div className="mt-1 text-[11px] text-slate-500">{note}</div>
    </div>
  );
}

function createStyledChart(container: HTMLDivElement, height: number): IChartApi {
  return createChart(container, {
    width: container.clientWidth,
    height,
    layout: {
      background: { type: ColorType.Solid, color: "#0b1220" },
      textColor: "#94a3b8",
      attributionLogo: false,
    },
    grid: {
      vertLines: { color: "rgba(148, 163, 184, 0.08)" },
      horzLines: { color: "rgba(148, 163, 184, 0.08)" },
    },
    rightPriceScale: {
      borderColor: "rgba(148, 163, 184, 0.18)",
    },
    timeScale: {
      borderColor: "rgba(148, 163, 184, 0.18)",
      timeVisible: true,
      secondsVisible: false,
    },
    crosshair: {
      mode: CrosshairMode.Normal,
    },
  });
}

function formatChartTime(value: string): UTCTimestamp {
  return Math.floor(new Date(value).getTime() / 1000) as UTCTimestamp;
}

function formatTimeframe(value: string) {
  if (value === "1d") return "Daily";
  if (value === "1w") return "Weekly";
  if (value === "15m") return "15-minute";
  if (value === "5m") return "5-minute";
  return value;
}

function formatTimeframeUnit(value: string) {
  if (value === "1d") return "1 trading day";
  if (value === "1w") return "1 trading week";
  if (value === "15m") return "15 minutes";
  if (value === "5m") return "5 minutes";
  return value;
}

function prettyState(value: string) {
  return value.replace("_", " ");
}

function formatVolume(value: number) {
  if (value >= 1_000_000_000) return `${(value / 1_000_000_000).toFixed(2)}B`;
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(2)}M`;
  if (value >= 1_000) return `${(value / 1_000).toFixed(1)}K`;
  return value.toFixed(0);
}
