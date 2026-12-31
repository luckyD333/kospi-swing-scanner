import type { CardProps } from './adapt';
import type { JudgeScreenResponse } from '@/types/judge-screen';
import type { LlmSummaries, LlmSummary } from '@/types/llm-judgment';
import type { MusePreview } from '@/types/muse-results';
import { formatChange, formatKST } from './judge';
import { summaryFor } from './llm-judgments';

// 이 점수부터 스크리너가 선정한 종목으로 본다.
export const SCREEN_MIN_SCORE = 70;

export function homeMuse(data: MusePreview | null) {
  if (!data?.latest) return data ? { picks: [], generated_at: null } : null;
  const picks = [...data.latest.picks].sort((a, b) => a.rank - b.rank).slice(0, 10)
    .map(({ code, name, price, pct_change, entry, stop, target, score, stage, rank }) =>
      ({ code, name, price, pct_change, entry, stop, target, score, stage, rank }));
  return { picks, generated_at: data.latest.generated_at };
}

export function homeScreen(data: JudgeScreenResponse | null) {
  if (!data) return null;
  const stocks = data.stocks.filter(s => s.plan?.trade_allowed !== false && s.score != null && s.score >= SCREEN_MIN_SCORE)
    .sort((a, b) => b.score! - a.score!)
    .map(({ code, name, price, pct_change, plan, score, stage, stage_name, verdict, exclusions }) =>
      ({ code, name, price, pct_change, plan, score, stage, stage_name, verdict, excluded: exclusions.length > 0 }));
  const blockedExclusions = data.stocks
    .filter(s => s.plan?.trade_allowed === false && s.exclusions.length > 0)
    .map(s => s.code.toUpperCase());
  return { stocks, blockedExclusions, generated_at: data.generated_at, status: data.status };
}

export function directionOf(change: number | null | undefined) {
  return !change ? 'flat' : change > 0 ? 'up' : 'down';
}

export const SOURCES = ['전략 신호', 'AI 추천', '스크리너'] as const;
export type Source = typeof SOURCES[number];

export type GridCard = Omit<CardProps, 'signalStatus'> & {
  signalStatus: CardProps['signalStatus'] | null;
  // 종목의 대표 판정. 출처가 달라도 같다.
  llm?: LlmSummary;
  // 이 종목을 선정한 모든 출처
  sources?: Source[];
  // 카드의 가격·점수·단계를 가져온 출처와 그 생성 시각
  source?: Source;
  sourceTime?: string;
  // 출처별 카드. 서로 다른 출처의 값을 한 카드에 섞지 않는다.
  views?: GridCard[];
  score?: number | null;
  stage?: string | null;
  excluded?: boolean;
  targetEstimated?: boolean;
};

type Muse = NonNullable<ReturnType<typeof homeMuse>>;
type Screen = NonNullable<ReturnType<typeof homeScreen>>;

function standaloneCard(item: Muse['picks'][number] | Screen['stocks'][number], generatedAt: string | null): GridCard {
  const ai = 'rank' in item;
  const plan = ai ? item : item.plan;
  const stage = ai ? item.stage : item.stage_name || item.stage?.toString();
  return {
    source: ai ? 'AI 추천' : '스크리너', sourceTime: generatedAt ? formatKST(generatedAt) : undefined,
    excluded: !ai && item.excluded,
    ticker: item.code, name: item.name, currentPrice: item.price ?? null,
    priceDisplay: item.price?.toLocaleString('ko-KR') ?? '—', changeDisplay: formatChange(item.pct_change),
    direction: directionOf(item.pct_change),
    entry: plan?.entry ?? null, stop: plan?.stop ?? null, target1: plan?.target ?? null,
    targetEstimated: !ai && item.plan?.target_estimated,
    strategyId: ai ? 'muse' : 'screen', strategyLabel: ai ? `추천 순위 ${item.rank}위` : item.verdict || stage || '—',
    stage, score: item.score ?? null, rank: ai ? item.rank : null,
    signalStatus: null, signalComponents: [], timeframe: '—', generatedAtDisplay: '—',
    reward1Pct: null, rsi: null, signalDate: null, decisionScore: null,
    signalStrength: null, decisionRegretScore: null,
    productType: null, pool: 'STOCK', confirmationLevel: null, perTickerRegime: null,
    atrBucket: null, recommendedHoldingBars: null, holdingConfidence: null, holdingStatus: null,
  };
}

// 종목마다 카드 하나로 합친다. 대표 데이터는 전략 신호, AI 추천, 스크리너 순으로 고른다.
export function mergeCards(
  signals: CardProps[], muse?: Muse | null, screen?: Screen | null, llm?: LlmSummaries | null,
): GridCard[] {
  const groups = new Map<string, GridCard[]>();
  const add = (card: GridCard) => {
    const key = card.ticker.toUpperCase();
    const views = groups.get(key);
    if (!views) groups.set(key, [card]);
    else if (!views.some(v => v.source === card.source)) views.push(card);
  };
  for (const signal of signals) add({ ...signal, source: '전략 신호', sourceTime: signal.generatedAtDisplay });
  for (const pick of muse?.picks ?? []) add(standaloneCard(pick, muse!.generated_at));
  for (const stock of screen?.stocks ?? []) add(standaloneCard(stock, screen!.generated_at));

  const blocked = new Set(screen?.blockedExclusions);
  return [...groups.entries()].map(([code, group]) => {
    // 종목 자체의 속성만 공유한다.
    const { name, productType, pool } = group[0];
    const sources = group.map(v => v.source!);
    const excluded = blocked.has(code) || group.some(v => v.excluded);
    const views = group.map(v => ({ ...v, name, productType, pool, sources, excluded, llm: summaryFor(llm, code) }));
    return { ...views[0], views };
  });
}

export function cardsForSource(cards: GridCard[], source: 'ALL' | Source): GridCard[] {
  return source === 'ALL' ? cards : cards.flatMap(c => c.views?.find(v => v.source === source) ?? []);
}

export const SORT_OPTIONS = [
  { value: 'composite', label: '추천순' },
  { value: 'ai', label: '신뢰도' },
  { value: 'signal', label: '신호 강도' },
  { value: 'decision', label: '잠재력 점수' },
  { value: 'opportunity', label: '기회 점수' },
  { value: 'price', label: '가격' },
] as const;
export type SortKey = typeof SORT_OPTIONS[number]['value'];

const SORT_VALUES: Record<SortKey, (c: GridCard) => number | null | undefined> = {
  // 추천순: 가중 평균 (종합 50% + 기회 35% + 신호 15%).
  // 세 점수 모두 0~100 척도로 의미가 다르므로 가중치 명시 (단순 평균 X — 이중 가중 방지).
  // 일반 스캔(decisionScore/decisionRegretScore null) 시 signalStrength fallback.
  composite: ({ decisionScore: decision, decisionRegretScore: regret, signalStrength: signal }) =>
    decision != null && regret != null && signal != null
      ? decision * 0.50 + regret * 0.35 + signal * 0.15 : signal,
  ai: c => c.llm?.confidence,
  signal: c => c.signalStrength,
  decision: c => c.decisionScore,
  opportunity: c => c.decisionRegretScore,
  price: c => c.currentPrice,
};

// 추천순은 값이 없어도 출처별 기본 순서가 있어 항상 고를 수 있다.
export function sortableKeys(cards: GridCard[]): Set<SortKey> {
  return new Set(SORT_OPTIONS.map(o => o.value)
    .filter(key => key === 'composite' || cards.some(c => SORT_VALUES[key](c) != null)));
}

// 값이 없으면 항상 뒤에 둔다.
export function compareValues(a: number | null | undefined, b: number | null | undefined, ascending = false) {
  if (a == null || b == null) return Number(a == null) - Number(b == null);
  return ascending ? a - b : b - a;
}

export function compareCards(key: SortKey) {
  const value = SORT_VALUES[key];
  return (a: GridCard, b: GridCard) =>
    compareValues(value(a), value(b), key === 'price')
    || (key === 'signal' ? compareValues(a.decisionScore, b.decisionScore) : 0)
    // 값이 같거나 없으면 출처 순서, 그 안에서는 AI 순위와 스크리너 점수 순서를 따른다.
    || (a.source && b.source ? SOURCES.indexOf(a.source) - SOURCES.indexOf(b.source) : 0)
    || (a.source === 'AI 추천' ? compareValues(a.rank, b.rank, true) : 0)
    || (a.source === '스크리너' ? compareValues(a.score, b.score) : 0);
}
