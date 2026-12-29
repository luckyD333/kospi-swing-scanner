export interface SignalDisplay {
  current_price: string;
  change: string;
  direction: 'up' | 'down' | 'flat';
  volume: string;
  market_cap: string | null;
}

export interface LiveQuote {
  current_price: number | null;
  change_pct: number | null;
  volume: number | null;
  market_cap_krw: number | null;
  _display?: SignalDisplay;
}

export interface StrategyInfo {
  id: string;
  label: string;
  category: string | null;
  timeframe: string | null;
  description: string | null;
}

export interface TradePlanDerived {
  risk_per_share: number | null;
  risk_pct: number | null;
  reward_1_pct: number | null;
  reward_2_pct: number | null;
}

export interface TradePlan {
  entry: number;
  stop: number;
  target_1: number | null;
  target_2: number | null;
  rr_ratio: number | null;
  rr_band: string | null;
  atr_14: number | null;
  rsi_14: number | null;
  rsi_1d?: number | null;
  rsi_1w?: number | null;
  rsi_1h?: number | null;
  derived: TradePlanDerived | null;
  // PR-C (P1-1): 주문 타입 의도
  order_type_intent?: string | null;    // BREAKOUT | PULLBACK | IMMEDIATE
  order_type_label_ko?: string | null;  // 역지정가 | 지정가 | 시장가 | 상한 지정가
  // 감사 F6: IMMEDIATE 시 갭상승 추격 상한 (entry×1.03 tick 내림)
  max_chase?: number | null;
}

export interface DecisionFactor {
  key: string;
  label: string;
  weight: number;
  normalized: number;
  contribution: number;
}

export interface RegretFactor {
  key: string;
  label: string;
  weight: number;
  normalized: number;
  contribution: number;
}

export interface DecisionMeta {
  final_score: number;
  factors: DecisionFactor[];
  max_regret: number | null;
  // 신규 — max_regret 의 명확한 alias (기회 점수)
  regret_score?: number | null;
  regret_factors?: RegretFactor[] | null;
  // regime-aware ensemble wiring 노출
  ensemble_score?: number | null;   // compute_regime_aware_ensemble_score 결과
  regime_label?: string | null;      // 가중치 적용 regime (BULL/NEUTRAL/BEAR)
  fng_label?: string | null;         // 구형 payload 역직렬화 호환 전용
  // 2026-05-20 상황별 최적 holding 추천 (plan: warm-percolating-cosmos.md)
  recommended_holding_bars?: number | null;   // 1~7일 권장 보유 봉 수 (null = SKIP/LOW_CONFIDENCE)
  holding_confidence?: number | null;          // 0.0~1.0 신뢰도
  holding_status?: string | null;              // "OK" / "SKIP" / "LOW_CONFIDENCE"
}

export interface Ranking {
  score: number | null;
  rank: number | null;
  percentile: number | null;
  // 신규 — UI 표시용 신호 강도 (c.score / 10, 0~100)
  signal_strength?: number | null;
  decision: DecisionMeta | null;
}

export interface Fundamentals {
  per: number | null;
  pbr: number | null;
  eps: number | null;
  dividend_yield_pct: number | null;
  high_52w: number | null;
  low_52w: number | null;
}

export interface Flow {
  foreign_ratio_pct: number | null;
  institutional_net_krw: number | null;
}

export interface ExternalLinks {
  naver_finance: string | null;
}

export type SignalStatus = 'VALID' | 'TARGET_REACHED' | 'STOPPED_OUT' | 'STALE';

export interface SignalFreshness {
  bars_since_trigger: number | null;
  price_drift_pct: number | null;
  plan_expired: boolean;
}

export interface SignalComponentPayload {
  key?: string | null;
  label?: string | null;
  status?: string | null;
  value?: string | null;
}

export interface Signal {
  ticker: string;
  name: string | null;
  name_en: string | null;
  strategy: StrategyInfo;
  trade_plan: TradePlan;
  ranking: Ranking | null;
  live_quote: LiveQuote | null;
  fundamentals: Fundamentals | null;
  flow: Flow | null;
  external_links: ExternalLinks | null;
  signal_date?: string | null;
  signal_status?: SignalStatus;
  // PR-B (P0-2): 상품 유형 + 랭킹 풀
  product_type?: string | null;   // STOCK/ETN/ETF/REIT/SPAC/UNKNOWN
  pool?: string | null;           // STOCK/ETN_ETF/OTHER
  // PR-K (P3-1): 거래 용이성 점수
  tradability_score?: number | null;
  // PR-H/PR-J (P2-3, P3-2): confirmation 등급 + 시장 국면
  confirmation_level?: string | null;  // STRONG/MEDIUM/WEAK
  active_regime?: string | null;       // BULL/NEUTRAL/BEAR
  per_ticker_regime?: string | null;   // UPTREND_STRONG/RANGE/... (종목별 국면)
  atr_bucket?: string | null;          // LOW/MID/HIGH (종목별 변동성 구간)
  // 신호 신선도 메타
  signal_freshness?: SignalFreshness;
  signal_components?: SignalComponentPayload[] | null;
}

export interface MarketIndex {
  label: string;
  value_display: string;
  change_display: string;
  direction: 'up' | 'down' | 'flat';
}

export interface Filters {
  strategies: string[];
  timeframes: string[];
  sort_options: string[];
}

export interface Stats {
  total_signals: number;
  by_strategy: Record<string, number>;
  by_rr_band: Record<string, number>;
  by_product_type?: Record<string, number>;
  by_pool?: Record<string, number>;
  etf_exposure_ticker_limit?: number;
}

export interface RegimeScore {
  score: number;
  regime: string;
}

export interface BreadthScore {
  up_ratio: number | null;
  above_ma20_ratio: number | null;
  avg_atr_pct: number | null;
  top_volume_return_avg: number | null;
}

export interface AxesScore {
  trend_score: number;
  volatility_regime: 'LOW' | 'MID' | 'HIGH' | 'CRISIS';
}

export type FearGreedLabel =
  | 'Extreme Fear'
  | 'Fear'
  | 'Neutral'
  | 'Greed'
  | 'Extreme Greed';

export interface FearGreedComponents {
  momentum: number;
  breadth: number;
  volatility: number;
  /** KOSPI 125일 평균 대비 위치. 지수 일봉을 못 받은 날에는 없다. */
  trend?: number;
}

export interface FearGreedHistoryPoint {
  date: string;
  score: number;
}

/** 다른 사이트가 공개한 공포탐욕지수 */
export interface FearGreedPeer {
  key: string;
  name: string;
  url: string;
  score: number;
  label: string;
  asof: string;
}

export interface FearGreedSnapshot {
  score: number;
  label: FearGreedLabel;
  components: FearGreedComponents;
  history: FearGreedHistoryPoint[];
  peers?: FearGreedPeer[];
  status?: 'informational';
}

export interface VKospiSnapshot {
  value: number;
  change_pct: number;
  asof: string;
  percentile_90d: number;
  status: 'informational';
}

export interface MarketPhaseRun {
  label: string;
  start: string;
  days: number;
  history_count: number;
  history_median_days: number | null;
  percentile: number | null;
  progress: '초입' | '중간' | '후반' | null;
}

export interface MarketPhaseSignal {
  code: 'cycle_turning' | 'uptrend_slowing' | 'rebound_attempt';
  label: string;
  detail: string;
}

// 이번 주 주봉 장세 + 과거 같은 장세였던 주의 다음 주 성적 (예측이 아닌 과거 통계)
export interface MarketPhaseWeeklyAction {
  rest: boolean;
  label: '신규 매수 쉬기' | '매수 가능';
  basis: string;
}

export interface MarketPhaseWeekly {
  label: string;
  prev_label?: string;
  action?: MarketPhaseWeeklyAction;
  week_start: string;
  asof: string;
  weeks: number;
  next_week: {
    action?: MarketPhaseWeeklyAction;
    up_ratio: number | null;
    mean_return_pct: number | null;
    samples: number;
    base_up_ratio: number;
    bias: '상승 우위' | '하락 우위' | '평균 수준' | null;
  };
}

// KOSPI 장세 — 큰 흐름(상승/하락 국면) + 세부 장세 5단계. 정보용, 매수 판단 미반영.
export interface MarketPhaseSnapshot {
  asof: string;
  cycle: MarketPhaseRun;
  stage: MarketPhaseRun;
  weekly?: MarketPhaseWeekly | null;
  signals: MarketPhaseSignal[];
  metrics: {
    close: number;
    return_20d_pct: number;
    drawdown_1y_pct: number;
    ma20: number;
    ma60: number;
  };
  history_from: string;
  status: 'informational';
}

export interface SignalsResponse {
  schema_version: string;
  generated_at: string;
  generated_at_display: string;
  target_date?: string;
  target_date_display?: string;
  asof?: string;
  market_indices: Record<string, MarketIndex>;
  market_regime: Record<string, RegimeScore> | null;
  market_breadth?: Record<string, BreadthScore> | null;
  market_axes?: Record<string, AxesScore> | null;
  fear_greed?: FearGreedSnapshot | null;
  v_kospi?: VKospiSnapshot | null;
  market_phase?: MarketPhaseSnapshot | null;
  filters: Filters;
  signals: Signal[];
  stats: Stats;
  scan_freshness_warning?: boolean;
}
