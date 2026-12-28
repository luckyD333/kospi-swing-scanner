export interface MusePick {
  rank: number;
  code: string;
  name: string;
  reason: string;
  counter: string;
  price: number | null;
  pct_change: number | null;
  score: number | null;
  stage: string | null;
  core_matches: string[];
  filter_passed: boolean | null;
  win_prob: number | null;
  expert1_votes: number | null;
  expert2_votes: Record<'short' | 'mid' | 'long', number | null> | null;
  judges24: Record<'buy' | 'neutral' | 'sell' | 'hold', number> | null;
  entry: number | null;
  stop: number | null;
  target: number | null;
}

export interface MuseSummary<T = Pick<MusePick, 'rank' | 'code' | 'name' | 'price'>> {
  generated_at: string;
  received_at: string;
  market_summary: string;
  picks: T[];
}

export interface MuseResultsResponse {
  status: 'ok' | 'empty';
  latest: (MuseSummary<MusePick> & { schema_version: string; source: string }) | null;
  history: MuseSummary[];
}
