import type { LlmAction, LlmJudgment, LlmStatus, LlmSummaries, LlmSummary, PriceSource } from '@/types/llm-judgment';
import { formatStrategyLabel } from './strategy';

export const llmNotice = '신뢰도는 AI 모델이 추정한 값이며 실제 승률이나 수익을 보장하지 않습니다. 주문과 모의 계좌에는 반영하지 않습니다.';

export const llmStatuses: Record<LlmStatus, { label: string; tone: string }> = {
  pending: { label: '판정 대기 중', tone: 'var(--muted)' },
  excluded: { label: '매매 제외', tone: 'var(--quality-bad)' },
  skip: { label: '진입 보류', tone: 'var(--quality-warn)' },
  invalid: { label: '안전 기준 미충족', tone: 'var(--quality-bad)' },
  valid: { label: '통과', tone: 'var(--quality-good)' },
  expired: { label: '판정 만료 · 재판정 대기', tone: 'var(--muted)' },
  delayed: { label: '갱신 지연 · 재판정 대기', tone: 'var(--quality-warn)' },
};

export const summaryFor = (summaries: LlmSummaries | null | undefined, code: string) =>
  summaries?.[code.toUpperCase()];

export const isPassed = (summary?: LlmSummary) =>
  summary?.status === 'valid' && !summary.held && !summary.has_data_error;

export const formatConfidence = (value: number | null | undefined) =>
  value == null ? '—' : `${Number(value.toFixed(1))}%`;

// 최종 값이 아닌 가격에만 붙이는 출처 표시.
export const priceSourceLabel = (source: PriceSource | null | undefined) =>
  source && { final: null, recommendation: 'AI 분석 계산', strategy: '전략 계산', screener: '기술 분석 계산' }[source];

export const actionLabels: Record<LlmAction, string> = {
  enter_now: '즉시 진입', limit_pullback: '눌림 대기', skip: '진입 제외',
};

export const styleLabels: Record<LlmJudgment['style'], string> = { swing: '스윙', day: '단타' };

const SOURCES: Record<LlmJudgment['source'], string> = {
  final: '최종 추천', strategy: '전략 신호', screener: '기술 분석', universe: '전 종목 판정',
};

// core/llm_judgment.py 의 EXCLUDE_CODES 와 같은 7종.
const EXCLUDES: Record<string, string> = {
  overheated_chase: '과열 추격',
  market_headwind: '시장 역풍',
  low_liquidity: '거래대금 부족',
  disclosure_risk: '공시 위험',
  rr_insufficient: '손익비 1.5 미만',
  support_unclear: '지지선 불명확',
  other: '기타',
};

// core/llm_judgment.py 와 signal-api 의 탈락 사유. 형식 오류는 뒤에 ':필드'가 붙는다.
const REJECTS: Record<string, string> = {
  state_missing: '입력 상태 없음',
  filter_invalid: '필터 응답 형식 오류',
  filter_skip: '필터가 진입을 제외함',
  filter_win_prob_low: '필터 승률 50% 미만',
  price_skip: '가격 판정이 진입을 제외함',
  price_missing: '가격 판정 없음',
  price_invalid: '가격 응답 형식 오류',
  price_win_prob_low: '가격 승률 50% 미만',
  price_order_invalid: '손절·진입·목표 순서 오류',
  chase_limit_below_entry: '참고 구간 상단이 진입가보다 낮음',
  stop_cap_exceeded: '손절폭 한도 초과',
  rr_insufficient: '손익비 1.5 미만',
};

export function llmSourceLabel({ source, strategy }: LlmJudgment) {
  return SOURCES[source] + (strategy ? ' · ' + formatStrategyLabel(strategy, strategy) : '');
}

// 제외 코드가 있으면 '진입을 제외함'보다 구체적이므로 대신 보여 준다. 손절폭 초과 같은 다른 사유는 함께 남긴다.
export function llmRejectLabel({ excludeCode, rejectReasons }: LlmJudgment) {
  const labels = rejectReasons
    .filter(reason => !excludeCode || !['filter_skip', 'price_skip'].includes(reason))
    .map(reason => REJECTS[reason.split(':')[0]] ?? reason);
  if (excludeCode) labels.unshift(EXCLUDES[excludeCode] ?? excludeCode);
  return [...new Set(labels)].join(' · ');
}

// 최종 값 가격 출처. 대표 판정과 연결되지 않은 가격은 참고 정보로만 표시한다.
export const priceOriginLabels: Record<string, string> = {
  llm: '대표 판정', muse: 'AI 분석 전송', patch: '수동 수정', unknown: '출처 확인 불가',
};
