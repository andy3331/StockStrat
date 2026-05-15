export type Horizon = "short" | "medium" | "long";

export type StrategyDecision = {
  trade_state: string;
  suggested_action: string;
  entry_quality: string | null;
  setup_quality_score: number;
  trade_quality_score: number;
  confidence_score: number;
  confidence_label: string;
  legacy_confidence_score: number;
  confidence_caps: Array<{
    cap: number;
    reason: string;
    triggered: boolean;
  }>;
  targets: Array<{
    price: number;
    type: string;
    r_multiple: number | null;
    reason: string;
    confidence: number | null;
  }>;
  risk_reward_summary: {
    risk_per_share: number;
    stop_distance_percent: number;
    target1_r: number;
    target2_r: number | null;
    is_acceptable: boolean;
  };
  explanation: {
    summary: string;
    why_setup_exists: string[];
    why_actionable_or_not: string[];
    risk_explanation: string;
    invalidation_explanation: string;
    management_explanation: string | null;
  };
};

export type RankedSignal = {
  id: number;
  strategy_id: number;
  symbol: string;
  strategy: string;
  strategy_type: string;
  strategy_tags: string[];
  horizon: Horizon;
  signal_time: string;
  confidence: number;
  entry: number;
  stop: number;
  target1: number;
  target2: number | null;
  risk_reward: number;
  reasoning: string[];
  warnings: string[];
  status: string;
  score_breakdown: Record<string, number>;
  chart_preview: Array<{ time: string; close: number }>;
  data_source: string;
  scan_batch_id: string | null;
  timeframe: string | null;
  source_bar_time: string | null;
  latest_market_price: number | null;
  price_gap_pct: number | null;
  data_age_minutes: number | null;
  is_stale: boolean;
  signal_active: boolean;
  hard_invalidation: boolean;
  trigger_failures: string[];
  invalidation_evidence: string[];
  confirmation_state: string;
  confidence_delta: number;
  last_refreshed_at: string | null;
  action_state: string;
  is_too_late: boolean;
  entry_zone_low: number | null;
  entry_zone_high: number | null;
  raw_score: number | null;
  is_calibrated: boolean;
  suggested_position_size_pct: number | null;
  regime_score: number | null;
  max_hold_bars: number | null;
  management_state: string;
  recommended_action: string;
  management_summary: string;
  management_guidance: string[];
  management_trigger: {
    kind: string;
    title: string;
    detail: string;
  } | null;
  watched: boolean;
  watched_at: string | null;
  strategy_decision: StrategyDecision;
};

export type SignalDetail = RankedSignal & {
  invalidation_conditions: string[];
  similar_historical_signals: Array<{ date: string; confidence: number; outcome: string }>;
  backtest_summary: { sampleSize: number; winRate: number; expectancy: number };
  feature_snapshot: Record<string, unknown>;
  indicator_summary: Array<{
    label: string;
    value: number;
    tone: string;
  }>;
  trade_plan: {
    action_state: string;
    summary: string;
    entry_zone_low: number;
    entry_zone_high: number;
    current_price: number;
    risk_per_share: number;
    reward_per_share: number;
    remaining_reward_per_share: number;
    remaining_risk_per_share: number;
    remaining_reward_to_risk: number;
    reference_label: string;
    reference_value: number;
    is_too_late: boolean;
    guidance: string[];
  };
  chart_overlays: {
    indicator_lines: Array<{
      key: string;
      label: string;
      color: string;
      points: Array<{ time: string; value: number }>;
    }>;
    entry_zone_low: number | null;
    entry_zone_high: number | null;
    threshold_overlays: Array<{
      key: string;
      label: string;
      value: number;
      color: string;
    }>;
  };
  outcome_details: {
    outcome_label: string;
    exit_reason: string | null;
    exit_reason_label: string | null;
    exit_summary: string;
    close_trigger: string;
    exit_time: string | null;
    exit_price: number | null;
    held_bars: number | null;
    realized_pnl_pct: number | null;
    max_gain_pct: number | null;
    max_loss_pct: number | null;
    was_partial: boolean;
  } | null;
  chart_series: Array<{
    time: string;
    open: number;
    high: number;
    low: number;
    close: number;
    volume: number;
  }>;
};

export type StrategyDefinition = {
  id: number;
  name: string;
  horizon: Horizon;
  strategy_type: string;
  strategy_tags: string[];
  user_defined: boolean;
  description: string;
  parameters_json: Record<string, unknown>;
  weights_json: Record<string, number>;
  enabled: boolean;
  sample_size: number;
  win_rate: number;
  below_threshold: boolean;
  meaningful_sample: boolean;
  current_guidance: string;
  management_coverage: string;
  reliability_grade: string;
  reliability_reason: string;
  backtest_engine: string;
};

export type StrategyToggleResponse = {
  id: number;
  enabled: boolean;
  current_guidance: string;
};

export type StrategyScheduleItem = {
  job_id: string;
  label: string;
  cadence: string;
  next_run_hint: string;
};

export type StrategyScheduleResponse = {
  timezone: string;
  items: StrategyScheduleItem[];
};

export type ScanRunStatus = {
  scan_batch_id: string;
  source: string;
  horizon: string;
  status: string;
  started_at: string | null;
  completed_at: string | null;
  signals_created: number;
  symbols_scanned: number;
  strategies_scanned: number;
  error_message: string | null;
};

export type StrategyCalibration = {
  fitted_at: string | null;
  sample_size: number;
  is_valid: boolean;
  brier_score: number | null;
  bucket_accuracy: Array<Record<string, unknown>>;
  reliability_diagram: Array<Record<string, unknown>>;
  weights_version: number;
};

export type LatestBacktestSummary = {
  run_time: string | null;
  total_signals: number;
  win_rate: number;
  expectancy: number;
  engine: string;
  management_exit_rate: number;
  hard_management_exit_rate: number;
  soft_management_exit_rate: number;
  early_failure_rate: number;
  capped_rate: number;
  mean_test_win_rate: number;
  mean_test_expectancy: number;
};

export type StrategyDetail = StrategyDefinition & {
  signals_count: number;
  avg_gain: number;
  avg_loss: number;
  calibration: StrategyCalibration | null;
  latest_backtest: LatestBacktestSummary | null;
  recent_samples: RankedSignal[];
};

export type LearningRecord = {
  strategy_id: number;
  strategy_name: string;
  horizon: Horizon;
  current_weights: Record<string, number>;
  proposed_weight_changes: Record<string, number>;
  signals_count: number;
  sample_size: number;
  win_rate: number;
  avg_gain: number;
  avg_loss: number;
  below_threshold: boolean;
  meaningful_sample: boolean;
  reason: string;
};

export type BacktestResult = {
  run_id: number;
  total_signals: number;
  win_rate: number;
  profitable_trade_rate?: number | null;
  full_target_win_rate?: number | null;
  partial_profit_rate?: number | null;
  average_gain: number;
  average_loss: number;
  expectancy: number;
  confidence_bucket_accuracy: Array<{ bucket: string; accuracy: number; samples: number }>;
  diagnostics?: {
    requested_symbols: number;
    symbols_with_sufficient_history: number;
    symbols_skipped_for_history: string[];
    required_warmup_bars: number;
    evaluation_windows: number;
    top_rejections: Array<{ reason: string; count: number }>;
    requested_lookback_days: number;
    timeframe: string;
    playbit_bullish_state_windows?: number | null;
    playbit_raw_bullish_turns?: number | null;
    playbit_bullish_hold_windows?: number | null;
    playbit_filtered_actionable_signals?: number | null;
    playbit_filtered_turn_rejections?: Array<{ reason: string; count: number }>;
  } | null;
  trades: Array<{
    symbol: string;
    trigger_time: string | null;
    exit_time: string | null;
    entry: number;
    stop: number;
    target1: number;
    target2: number | null;
    exit_price: number | null;
    exit_reason: string;
    realized_pnl_pct: number | null;
    held_bars: number | null;
    confidence: number;
    effective_confidence: number;
    confidence_label: string;
    entry_quality: string | null;
    trade_state: string;
    suggested_action: string;
    target1_type: string | null;
    target2_type: string | null;
    was_partial: boolean;
    regime_trend: string | null;
    setup_type: string | null;
    signal_mode: string | null;
    playbit_state: string | null;
    setup_gate_failures: string[];
    chart_series: Array<{
      time: string;
      open: number;
      high: number;
      low: number;
      close: number;
      volume: number;
    }>;
    indicator_lines: Array<{
      key: string;
      label: string;
      color: string;
      points: Array<{ time: string; value: number }>;
    }>;
    threshold_overlays: Array<{
      key: string;
      label: string;
      value: number;
      color: string;
    }>;
    entry_zone_low: number | null;
    entry_zone_high: number | null;
  }>;
  notes: string[];
};

export type SystemStatus = {
  status: string;
  market_data: {
    provider: string;
    alpaca_key_present: boolean;
    alpaca_secret_present: boolean;
    configured_base_url: string;
    normalized_base_url: string;
    feed: string;
    auto_corrected_base_url: boolean;
    warnings: string[];
  };
  last_scan_at: string | null;
  last_completed_scan: ScanRunStatus | null;
  last_manual_scan: ScanRunStatus | null;
  last_scheduled_scan: ScanRunStatus | null;
  last_scheduled_scan_by_horizon: {
    short: ScanRunStatus | null;
    medium: ScanRunStatus | null;
    long: ScanRunStatus | null;
  };
};

export type RecentSignalItem = {
  id: number;
  symbol: string;
  strategy: string;
  horizon: Horizon;
  signal_time: string;
  confidence: number;
  status: string;
  target_hit: boolean;
  stop_hit: boolean;
  max_gain_pct: number | null;
  max_loss_pct: number | null;
  realized_pnl_pct: number | null;
  exit_reason: string | null;
  outcome_label: string;
};

export type WatchSignalResponse = {
  signal_id: number;
  watched: boolean;
  watched_at: string | null;
};

export type TickerIndicatorChoice = {
  key: string;
  label: string;
  selected: boolean;
};

export type TickerAnalysis = {
  ticker: string;
  timeframe: "5m" | "15m" | "1d" | "1w";
  provider: string;
  latest_price: number | null;
  as_of: string | null;
  warnings: string[];
  selected_indicators: string[];
  available_indicators: TickerIndicatorChoice[];
  chart_series: Array<{
    time: string;
    open: number;
    high: number;
    low: number;
    close: number;
    volume: number;
  }>;
  indicator_lines: Array<{
    key: string;
    label: string;
    color: string;
    points: Array<{ time: string; value: number }>;
  }>;
  indicator_summary: Array<{
    label: string;
    value: number;
    tone: string;
  }>;
  state_summary: {
    playbit_state: string | null;
    prior_playbit_state: string | null;
    bars_in_current_state: number | null;
    last_state_change_time: string | null;
    distance_above_top_percent: number | null;
    distance_below_bottom_percent: number | null;
    channel_width_percent: number | null;
  };
  active_signals: RankedSignal[];
};

export type UniverseStatus = {
  total: number;
  active: number;
  sectors: Record<string, Array<{ ticker: string; active: boolean; id: number }>>;
};

export type UniverseExpandResult = {
  added: number;
  total: number;
  new_tickers: string[];
};
