import type { ScreenListStock, ScreenStock } from '@/types/judge-screen';
import type { Decision, PlanJudgmentsResponse } from '@/types/plan-judgments';

export const decisionLabels: Record<Decision, string> = { approve: '승인', reduce: '축소', reject: '거부' };

// 판정은 그날 마감 계획에 대한 것이므로 기준일·종목·input_hash 가 모두 같은 계획에만 붙인다.
// input_hash 가 없는 이전 배치 결과는 같은 계획인지 알 수 없어 붙이지 않는다.
export function judgmentFor(data: PlanJudgmentsResponse | null | undefined, stock: ScreenStock | ScreenListStock) {
  if (!stock.plan || !stock.input_hash || !data?.date || data.date !== stock.base_date) return undefined;
  return data.judgments.find(j => j.code === stock.code && j.input_hash === stock.input_hash);
}
