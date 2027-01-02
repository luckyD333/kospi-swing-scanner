import type { LlmSummary } from './llm-judgment';

export interface Algorithm {
  id: string;
  kind: 'core' | 'strategy' | 'condition';
  // 필수 조건 여부. 서버가 정하며 구형 배치 응답에는 없을 수 있다.
  isCore?: boolean;
  // 5축 분류. 서버가 정하며 구형 배치 응답에는 없을 수 있다.
  axis?: 'trend' | 'flow' | 'momentum' | 'value' | 'risk';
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
  // 진입·손절·목표 가격은 공개 API 에서 항상 null 이라 적지 않는다
  plan: {
    rr: number; target_estimated: boolean;
    // 이 필드들이 생기기 전 배치 결과에는 없다
    rr_label?: string; trade_allowed?: boolean; block_reasons?: string[];
  } | null;
  input_hash?: string | null; // 계획이 없으면 null. 이 필드가 생기기 전 배치 결과에는 없다
  checklist: { label: string; ok: boolean | null }[];
  supports: Level[];
  resistances: Level[];
  metrics?: Record<string, number | null>;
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

// 목록용 보기(view=list)의 행. 나머지 항목은 펼칠 때 종목 상세에서 받는다.
export type ScreenListStock = Pick<ScreenStock,
  'code' | 'name' | 'market' | 'price' | 'pct_change' | 'score' | 'verdict' | 'stage_name' | 'stage_sub'
  | 'matched' | 'base_date' | 'input_hash'> & {
  masters: { representative: string };
  plan: { trade_allowed: boolean | null } | null;
  llm: LlmSummary | null; // null 이면 이 종목의 판정을 읽지 못한 것이다
};

export type ScreenList = Omit<ScreenData, 'stocks'> & {
  stocks: ScreenListStock[]; unknown_count: number; llm_available: boolean;
  qualified_only?: boolean;
};

export type ScreenListResponse = ScreenList | Extract<JudgeScreenResponse, { status: 'empty' }>;
