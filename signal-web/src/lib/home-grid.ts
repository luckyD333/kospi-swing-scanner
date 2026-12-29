import type { CardProps } from './adapt';
import type { JudgeScreenResponse } from '@/types/judge-screen';
import type { MuseResultsResponse } from '@/types/muse-results';
import { formatChange } from './judge';

export function homeMuse(data: MuseResultsResponse | null) {
  if (!data?.latest) return data ? { picks: [], generated_at: null } : null;
  const picks = [...data.latest.picks].sort((a, b) => a.rank - b.rank).slice(0, 10)
    .map(({ code, name, price, pct_change, entry, stop, target, score, stage, rank }) =>
      ({ code, name, price, pct_change, entry, stop, target, score, stage, rank }));
  return { picks, generated_at: data.latest.generated_at };
}

export function homeScreen(data: JudgeScreenResponse | null) {
  if (!data) return null;
  const stocks = data.stocks.filter(s => s.score != null && s.score >= 70)
    .sort((a, b) => b.score! - a.score!)
    .map(({ code, name, price, pct_change, plan, score, stage, stage_name, verdict, exclusions }) =>
      ({ code, name, price, pct_change, plan, score, stage, stage_name, verdict, excluded: exclusions.length > 0 }));
  return { stocks, generated_at: data.generated_at, status: data.status };
}

type Source = '전략 신호' | 'AI 추천' | '점수 70점 이상';
export type GridCard = Omit<CardProps, 'entry' | 'stop' | 'signalStatus'> & {
  entry: number | null;
  stop: number | null;
  signalStatus: CardProps['signalStatus'] | null;
  sources?: Source[];
  destination?: '/judge' | '/screen';
  score?: number | null;
  stage?: string | null;
  excluded?: boolean;
  targetEstimated?: boolean;
};

export function mergeCards(signals: CardProps[], muse?: ReturnType<typeof homeMuse>, screen?: ReturnType<typeof homeScreen>, includeStandalone = true) {
  const cards = new Map<string, GridCard>();
  for (const signal of signals) {
    cards.set(signal.ticker.toUpperCase(), { ...signal, sources: ['전략 신호'] });
  }
  for (const item of [...(muse?.picks ?? []), ...(screen?.stocks ?? [])]) {
    const key = item.code.toUpperCase();
    const ai = 'rank' in item;
    const source = ai ? 'AI 추천' : '점수 70점 이상';
    const existing = cards.get(key);
    if (existing) {
      if (!existing.sources?.includes(source)) existing.sources?.push(source);
      if (!ai && item.excluded) existing.excluded = true;
      if (!ai && existing.destination === '/judge') existing.score = item.score;
      continue;
    }
    if (!includeStandalone) continue;
    const plan = ai ? item : item.plan;
    const change = item.pct_change;
    const stage = ai ? item.stage : item.stage_name || item.stage?.toString();
    cards.set(key, {
      sources: [source], destination: ai ? '/judge' : '/screen',
      excluded: !ai && item.excluded,
      ticker: item.code, name: item.name, currentPrice: item.price ?? null,
      priceDisplay: item.price?.toLocaleString('ko-KR') ?? '—', changeDisplay: formatChange(change),
      direction: change == null || change === 0 ? 'flat' : change > 0 ? 'up' : 'down',
      entry: plan?.entry ?? null, stop: plan?.stop ?? null, target1: plan?.target ?? null,
      targetEstimated: !ai && item.plan?.target_estimated,
      strategyId: ai ? 'muse' : 'screen', strategyLabel: ai ? 'AI 추천' : item.verdict || stage || '—',
      stage, score: item.score ?? null, rank: ai ? item.rank : null,
      signalStatus: null, signalComponents: [], timeframe: '—', generatedAtDisplay: '—',
      reward1Pct: null, rsi: null, signalDate: null, decisionScore: null,
      signalStrength: null, decisionRegretScore: null, orderTypeLabel: null, maxChase: null,
      productType: null, pool: null, confirmationLevel: null, perTickerRegime: null,
      atrBucket: null, recommendedHoldingBars: null, holdingConfidence: null, holdingStatus: null,
    });
  }
  return [...cards.values()];
}
