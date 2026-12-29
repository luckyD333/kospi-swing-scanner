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

export type PerformanceResponse = {
  accounts: Account[];
  benchmark_curve: { date: string; normalized: number }[];
} & (
  | { status: 'empty'; started_at: null; last_run_date: null }
  | { status: 'ok'; started_at: string; last_run_date: string }
);
