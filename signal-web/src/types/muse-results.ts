interface Vote<T extends string> {
  name: string;
  stance: T;
  reason?: string | null;
}

type ExpertVote = Vote<'for' | 'against' | 'neutral' | 'hold'>;
type MasterStyle = 'short' | 'mid' | 'long';
type JudgeStance = 'buy' | 'neutral' | 'sell' | 'hold';

export interface MuseVotesDetail {
  expert1?: ExpertVote[] | null;
  masters?: (ExpertVote & { style: MasterStyle })[] | null;
  judges24?: Vote<JudgeStance>[] | null;
}

export interface DiscussionTurn {
  speaker: string;
  role: '전문가' | '거장' | '판정단' | '의장';
  stance?: ExpertVote['stance'] | JudgeStance | 'final' | null;
  text: string;
  code?: string | null;
}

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
  expert2_votes: Record<MasterStyle, number | null> | null;
  judges24: Record<JudgeStance, number> | null;
  group_conclusions?: Partial<Record<'expert' | 'masters' | 'judges', string | null>> | null;
  votes_detail?: MuseVotesDetail | null;
  entry: number | null;
  stop: number | null;
  target: number | null;
}

export interface MuseSummary<T = Pick<MusePick, 'rank' | 'code' | 'name' | 'price'>> {
  edition?: 'intraday' | 'close' | null;
  generated_at: string;
  received_at: string;
  market_summary: string;
  picks: T[];
}

export interface MuseResultsResponse {
  status: 'ok' | 'empty';
  latest: (MuseSummary<MusePick> & { schema_version: string; source: string; discussion?: DiscussionTurn[] }) | null;
  history: MuseSummary[];
}

export interface MusePreview {
  latest: {
    generated_at: string;
    picks: Pick<MusePick, 'code' | 'name' | 'price' | 'pct_change' | 'entry' | 'stop' | 'target' | 'score' | 'stage' | 'rank'>[];
  } | null;
}
