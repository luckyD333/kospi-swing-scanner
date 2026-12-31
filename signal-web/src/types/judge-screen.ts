export interface Algorithm {
  id: string;
  kind: 'core' | 'strategy' | 'condition';
  name: string;
  desc: string;
  tag: string;
  group: string;
  computable: boolean;
  evidence: string | null;
  exit: string | null;
  matched_count: number;
  unknown_count: number;
}

// 공개 응답은 매수 우세 여부만 제공한다. 구 버전 응답도 읽을 수 있게 한다.
export type Votes = { buy_dominant: boolean } | {
  buy: number; neutral: number; sell: number; hold: number;
};

type Level = { price: number; strength: number };

export interface ScreenStock {
  code: string;
  name: string;
  market: 'KOSPI' | 'KOSDAQ';
  price: number;
  pct_change: number | null;
  volume_rank: number;
  market_cap_rank: number;
  score: number | null;
  verdict: string;
  stage: number;
  stage_name: string;
  stage_sub: string;
  matched: string[];
  core_parts?: Record<string, { label: string; ok: boolean | null }[]>;
  unknown: string[];
  votes24: Votes;
  masters: Votes & { representative: string };
  plan_reason?: string | null;
  plan: {
    entry: number | null; stop: number | null; target: number | null;
    rr: number; target_estimated: boolean;
    // 이 필드들이 생기기 전 배치 결과에는 없다
    rr_label?: string; trade_allowed?: boolean; block_reasons?: string[];
  } | null;
  input_hash?: string | null; // 계획이 없으면 null. 이 필드가 생기기 전 배치 결과에는 없다
  checklist: { label: string; ok: boolean | null }[];
  supports: Level[];
  resistances: Level[];
  breakout_line?: number | null; // 이 필드가 생기기 전 배치 결과에는 없다
  exclusions: string[];
  judges: {
    no: number; name: string; group: string; verdict: string;
    confidence: number | null; reason: string;
  }[];
  base_date: string;
  intraday_excluded: boolean;
  bars_source: 'cache' | 'chart';
  missing_inputs: string[];
}

export interface ScreenData {
  status: 'ok';
  schema_version: string;
  generated_at: string;
  universe: {
    definition: string;
    count: number;
    intersection_count: number;
    excluded_count: number;
    excluded: Record<'etf' | 'preferred' | 'spac' | 'low_price', number>;
    partial: boolean;
  };
  algorithms: Algorithm[];
  stocks: ScreenStock[];
  failed: { code: string; name: string; reason: string }[];
}

export type JudgeScreenResponse = ScreenData | {
  status: 'empty'; generated_at: null; universe: null; algorithms: []; stocks: []; failed: [];
};
