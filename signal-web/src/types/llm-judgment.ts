export type LlmAction = 'enter_now' | 'limit_pullback' | 'skip';

export interface LlmPrices {
  entry: number;
  stop: number;
  target: number;
  chaseLimit: number;
}

// LLM 필터·가격 판정의 공개 필드. 통과 여부는 서버가 검증해 정하고, 탈락이면 prices 는 null 이다.
export interface LlmJudgment {
  source: 'final' | 'strategy' | 'screener';
  strategy: string | null;
  timeframe: string | null;
  style: 'swing' | 'day';
  passed: boolean;
  reject_reasons: string[];
  prices: LlmPrices | null;
  win_prob: number | null;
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
  judgments: LlmJudgment[];
}
