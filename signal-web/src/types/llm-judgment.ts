export type LlmAction = 'enter_now' | 'limit_pullback' | 'skip';

// 대표 판정의 상태. 서버가 판정 결과와 만료 시각을 보고 정한다.
export type LlmStatus = 'pending' | 'excluded' | 'skip' | 'invalid' | 'valid' | 'expired' | 'delayed';

export interface LlmPrices {
  entry: number;
  stop: number;
  target: number;
  chaseLimit: number;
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
}

// 대문자 종목 코드별 요약. 서버가 이력을 읽지 못한 종목은 빠진다.
export type LlmSummaries = Partial<Record<string, LlmSummary>>;

// 종목 전체를 대상으로 한 최신 일봉 스윙 판정. 출처·전략별 판정과 구분한다.
export interface LlmRepresentative {
  status: LlmStatus;
  confidence: number | null;
  price_confidence: number | null;
  reason: string | null;
  prices: LlmPrices | null;
  price_source: PriceSource | null;
  // 판정 없이 출처의 가격만 있으면 null 이다.
  judged_at: string | null;
  expires_at: string | null;
}

// LLM 필터·가격 판정에서 화면에 쓰는 필드. 통과 여부는 서버가 검증해 정한다.
// 응답의 승률과 가격은 종목의 최종 값과 다를 수 있어 쓰지 않는다. 최종 값은 representative 에 있다.
export interface LlmJudgment {
  source: 'final' | 'strategy' | 'screener' | 'universe';
  strategy: string | null;
  timeframe: string | null;
  style: 'swing' | 'day';
  passed: boolean;
  reject_reasons: string[];
  action: LlmAction | null;
  excludeCode: string | null;
  reason: string | null;
  state_summary: string | null;
  judged_at: string;
}

// /api/llm-judgments/{ticker}. judgments 는 출처·전략·시간봉별 최신 1건이며 최종 추천이 먼저 온다.
export interface LlmJudgmentsResponse {
  status: 'ok' | 'empty';
  code: string;
  name: string | null;
  // 대표 판정이 있을 때만 온다. 같은 판정은 judgments 에 들어 있지 않다.
  representative?: LlmRepresentative;
  judgments: LlmJudgment[];
}
