import type { Decision } from './plan-judgments';

interface Order {
  ticker: string;
  name: string;
  signal_date: string;
  entry: number | null;
  stop: number | null;
  target: number | null;
  holding_limit: number;
}

interface Holding extends Order {
  quantity: number;
  avg_price: number;
  entry_date: string;
  holding_days: number;
}

export interface Account {
  id: string;
  label: string;
  initial_capital: number;
  equity: number;
  return_pct: number;
  mdd_pct: number;
  trade_count: number;
  win_rate_pct: number | null;
  equity_curve: { date: string; equity: number }[];
  pending_orders: Order[];
  positions: (Holding & { current_price: number; unrealized_pnl: number })[];
  trades: (Holding & {
    exit_date: string;
    pnl: number;
    reason: 'stop' | 'target' | 'breakout' | 'expiry';
  })[];
}

export interface PlanSummary {
  trade_count: number;
  win_rate_pct: number | null;
  avg_return_pct: number | null;
  avg_win_pct: number | null;
  avg_loss_pct: number | null;
  avg_holding_days: number | null;
  exit_counts: Record<'stop' | 'target' | 'expiry', number>;
  open_count: number;
  pending_count: number;
  unfilled_count: number;
  fill_rate_pct: number | null;
  void_count: number;
}

export interface PlanTrade {
  code: string;
  name: string;
  signal_date: string;
  trade_allowed: boolean;
  fill_date: string;
  exit_date: string;
  reason: 'stop' | 'target' | 'expiry';
  return_pct: number;
  decision?: Decision | null;
}

type PlanGroup = 'all' | 'allowed' | 'blocked';

// 스크리너 매매 계획 가상 원장 (/api/plan-performance)
export type PlanPerformanceResponse = {
  // LLM 판정별 성과. 이 필드들이 생기기 전 API 응답에는 없다
  decision_status?: 'ok' | 'empty' | 'malformed';
  decision_summary?: Record<PlanGroup, Record<Decision | 'none', PlanSummary>> | null;
  cost_pct: number;
  holding_limit: number;
  missing_dates: string[];
  recent_trades: PlanTrade[];
} & (
  | { status: 'empty'; started_at: null; last_run_date: null; summary: null }
  | { status: 'ok'; started_at: string; last_run_date: string; summary: Record<PlanGroup, PlanSummary> }
);

export type PerformanceResponse = {
  accounts: Account[];
  benchmark_curve: { date: string; normalized: number }[];
} & (
  | { status: 'empty'; started_at: null; last_run_date: null }
  | { status: 'ok'; started_at: string; last_run_date: string }
);
