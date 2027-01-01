import type { ScreenData, ScreenList, ScreenListStock, ScreenStock } from '@/types/judge-screen';
import type { LlmSummary } from '@/types/llm-judgment';
import example from './judge-screen.json';

export const screenData = example as ScreenData;

// 목록용 응답(view=list)의 행처럼 상세 항목을 뺀다.
export function listStock(stock: ScreenStock, llm: LlmSummary | null = null): ScreenListStock {
  const { code, name, market, price, pct_change, score, verdict, stage_name, stage_sub, matched, base_date, input_hash } = stock;
  return {
    code, name, market, price, pct_change, score, verdict, stage_name, stage_sub, matched, base_date, input_hash,
    masters: { representative: stock.masters.representative },
    plan: stock.plan && { trade_allowed: stock.plan.trade_allowed ?? null }, llm,
  };
}

export function screenList(stocks: ScreenListStock[] = screenData.stocks.map(s => listStock(s)), rest: Partial<ScreenList> = {}): ScreenList {
  return { ...screenData, unknown_count: 0, llm_available: true, ...rest, stocks };
}

// 거르기와 정렬을 고르지 않은 Results 의 나머지 인자
export const resultsProps = {
  ids: [], labels: new Map<string, string>(), sort: { key: 'score', desc: true } as const, onSort: () => {},
  passedOnly: false, onPassedOnly: () => {}, pending: false, listPassedOnly: false,
};
