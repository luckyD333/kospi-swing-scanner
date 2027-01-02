export type LlmAction = 'enter_now' | 'limit_pullback' | 'skip';

// 목록 요약의 상태. 서버가 판정 결과와 만료 시각을 보고 정한다.
export type LlmStatus = 'pending' | 'excluded' | 'skip' | 'invalid' | 'valid' | 'expired' | 'delayed';

export interface LlmPrices {
  entry: number;
  stop: number;
  target: number;
  // 참고 구간 상단. 출처 가격만 있는 참고 계획에는 없을 수 있으며 진입가로 채우지 않는다.
  chaseLimit: number | null;
}

// 가격을 계산한 곳. final 은 외부 판정이나 수정으로 정한 최종 값이고, 나머지는 종목을 고른 출처의 계산값이다.
export type PriceSource = 'final' | 'recommendation' | 'strategy' | 'screener';

// /api/llm-judgments/summary 의 종목별 항목. 판정이 없으면 pending 이다. 가격은 판정 결과와 관계없이 온다.
export interface LlmSummary {
  code: string;
  status: LlmStatus;
  confidence: number | null;
  // 가격 판정의 승률. 판정이 계산한 가격이 아니면 null 이다.
  price_confidence: number | null;
  entry: number | null;
  stop: number | null;
  target: number | null;
  price_source: PriceSource | null;
  judged_at: string | null;
  expires_at: string | null;
  // 판정 원본 메타데이터. 구형 응답에는 없을 수 있다.
  input_price?: number | null;
  input_as_of?: string | null;
  result_status?: ResultStatus;
  has_data_error?: boolean;
  expired?: boolean;
  delayed?: boolean;
  held?: boolean;
  held_at?: string | null;
  disclosure_status?: DisclosureStatus;
  fundamentals_injected?: boolean;
}

// 대문자 종목 코드별 요약. 서버가 이력을 읽지 못한 종목은 빠진다.
export type LlmSummaries = Partial<Record<string, LlmSummary>>;

// ── 종목 상세 계약 (view=detail) ──────────────────────────────────────────

// 상세 헤더의 단일 최신 시세. 시간외·NXT 는 미제공이라 항상 null 이다.
export interface QuoteSnapshot {
  price: number | null;
  changePct: number | null;
  asOf: string | null;
  session: 'holiday' | 'pre_open' | 'regular' | 'after_close' | null;
  source: 'live_quote' | 'screen_quote' | 'confirmed_close' | null;
  timeBasis: 'observed' | 'confirmed_close' | null;
  afterHours: null;
  nxt: null;
}

export type ResultStatus = 'valid' | 'excluded' | 'skip' | 'invalid' | 'pending';
export type DisclosureStatus = 'reflected' | 'unreviewed' | 'unknown';

// 판정 원본 메타데이터. 입력 기준가는 판정 당시 가격이며 최신 시세로 덮어쓰지 않는다.
export interface JudgmentMeta {
  inputPrice: number | null;
  inputAsOf: string | null;
  judgedAt: string | null;
  expiresAt: string | null;
  resultStatus: ResultStatus;
  hasDataError: boolean;
  expired: boolean;
  delayed: boolean;
  held: boolean;
  heldAt: string | null;
  unreviewedDisclosures: { title: string | null; publishedAt: string }[];
  disclosureStatus: DisclosureStatus;
  fundamentalsInjected: boolean;
}

// 대표 판정 원본. 최종 값과 합성하지 않는다.
export interface RepresentativeJudgment extends JudgmentMeta {
  source: 'final' | 'strategy' | 'screener' | 'universe';
  timeframe: string | null;
  style: 'swing' | 'day';
  passed: boolean;
  rejectReasons: string[];
  confidence: number | null;
  priceConfidence: number | null;
  prices: LlmPrices | null;
  reason: string | null;
  stateSummary: string | null;
}

// ticker_values 의 현재 최종 값. 대표 판정과 가격 출처가 연결됐는지를 함께 준다.
export interface FinalValue {
  version: number;
  passed: boolean | null;
  confidence: number | null;
  score: number | null;
  prices: LlmPrices | null;
  priceOrigin: 'llm' | 'muse' | 'patch' | 'unknown' | null;
  priceAsOf: string | null;
  valueOrigin: string;
  representativeLinked: boolean;
  reason: string | null;
  judgedAt: string | null;
  expiresAt: string | null;
  expired: boolean;
  pricesValid: boolean;
}

// 기존 공개 정책에서 허용된 참고 가격. 대표 판정의 신뢰도·승률을 붙이지 않는다.
export interface ReferencePlan {
  prices: LlmPrices;
  priceSource: PriceSource;
}

// 전략별 판정 원본.
export interface LlmJudgment extends JudgmentMeta {
  source: 'final' | 'strategy' | 'screener' | 'universe';
  strategy: string | null;
  timeframe: string | null;
  style: 'swing' | 'day';
  passed: boolean;
  rejectReasons: string[];
  prices: LlmPrices | null;
  winProb: number | null;
  action: LlmAction | null;
  excludeCode: string | null;
  reason: string | null;
  stateSummary: string | null;
}

// 공시 관측 결과. 실시간 공시 응답과 상세 응답이 같은 형태를 쓴다.
export interface DisclosureObservation {
  status: 'ok' | 'empty' | 'partial' | 'unavailable';
  observedAt: string | null;
  held: boolean;
  heldAt: string | null;
  expired: boolean;
  hasDataError: boolean;
  disclosureStatus: DisclosureStatus;
}

// 서버가 계산한 공통 유효 상태. 브라우저는 실시간 관측·만료 경과로 다시 계산한다.
export interface ServerValidity {
  status: string;
  resultStatus: ResultStatus;
  blocked: boolean;
  hasDataError: boolean;
  held: boolean;
  expired: boolean;
  delayed: boolean;
  representativeLinked: boolean;
  snapshotValid: boolean;
  planEnabled: boolean;
}

// GET /api/llm-judgments/{ticker}?view=detail
export interface LlmDetailResponse {
  status: 'ok' | 'empty';
  code: string;
  name: string | null;
  representativeJudgment: RepresentativeJudgment | null;
  finalValue: FinalValue | null;
  referencePlan: ReferencePlan | null;
  judgments: LlmJudgment[];
  disclosureObservation: DisclosureObservation;
  quoteSnapshot: QuoteSnapshot;
  validity: ServerValidity;
}

// GET /api/stocks/{code}?view=detail 중 상세 화면이 쓰는 부분.
export interface StockDetailResponse {
  code: string;
  name: string | null;
  judgment: unknown;
  quoteSnapshot: QuoteSnapshot;
  // 서버 규칙 선별 찬반 근거. 각 방향 최대 3개, 부족하면 그보다 적다.
  bulls?: string[];
  bears?: string[];
  [key: string]: unknown;
}

// 기존 호환 응답. 상세 화면은 view=detail 계약을 쓴다.
export interface LlmJudgmentsResponse {
  status: 'ok' | 'empty';
  code: string;
  name: string | null;
  judgments: unknown[];
}
