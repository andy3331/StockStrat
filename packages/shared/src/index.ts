export type Horizon = "short" | "medium" | "long";

export type SignalStatus =
  | "open"
  | "target_hit"
  | "stopped"
  | "expired"
  | "invalidated";

export type ScoreBreakdown = {
  trendAlignment: number;
  volumeConfirmation: number;
  setupQuality: number;
  riskReward: number;
  recentBias: number;
  marketContext: number;
  historicalStrategyPerformance: number;
};

export type RankedSignal = {
  id: string;
  symbol: string;
  strategy: string;
  horizon: Horizon;
  signalTime: string;
  confidence: number;
  entry: number;
  stop: number;
  target1: number;
  target2: number | null;
  riskReward: number;
  reasoning: string[];
  warnings: string[];
  status: SignalStatus;
  scoreBreakdown: ScoreBreakdown;
  chartPreview: Array<{
    time: string;
    close: number;
  }>;
};

export type SignalDetail = RankedSignal & {
  invalidationConditions: string[];
  similarHistoricalSignals: Array<{
    date: string;
    confidence: number;
    outcome: string;
  }>;
  backtestSummary: {
    sampleSize: number;
    winRate: number;
    expectancy: number;
  };
};

export type BacktestSummary = {
  runId: string;
  totalSignals: number;
  winRate: number;
  averageGain: number;
  averageLoss: number;
  expectancy: number;
  confidenceBucketAccuracy: Array<{
    bucket: string;
    accuracy: number;
    samples: number;
  }>;
  notes: string[];
};
