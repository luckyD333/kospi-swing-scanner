import { timestamp } from './judge';
import { conditionName } from './judge-screen';
import { CORE_NAMES } from './labels';
import type { JudgeScreenResponse, ScreenData, ScreenStock } from '@/types/judge-screen';

const coreIds = ['R1', 'R5', 'R3', 'R4'];

export type Candidate = {
  stock: ScreenStock;
  combination: { id: string; name: string } | null;
  remaining: string[];
};

function topFive(items: Candidate[]) {
  return items.sort(({ stock: a }, { stock: b }) =>
    (b.score ?? -Infinity) - (a.score ?? -Infinity) || a.name.localeCompare(b.name, 'ko')
  ).slice(0, 5);
}

// 홈에서 표시하거나 분류에 쓰는 필드만 검사한다. 구 배치에는 core_parts가 없다.
function validStock(stock: ScreenStock) {
  const parts = stock?.core_parts;
  return stock && typeof stock.code === 'string' && typeof stock.name === 'string' &&
    Number.isFinite(stock.price) && (stock.pct_change === null || Number.isFinite(stock.pct_change)) &&
    (stock.score === null || Number.isFinite(stock.score)) && typeof stock.verdict === 'string' &&
    Array.isArray(stock.exclusions) && Array.isArray(stock.matched) &&
    stock.matched.every(id => typeof id === 'string') &&
    (parts === undefined || (parts && typeof parts === 'object' && !Array.isArray(parts) &&
      Object.values(parts).every(list => Array.isArray(list) && list.every(p =>
        typeof p?.label === 'string' && (p.ok === null || typeof p.ok === 'boolean')))));
}

export function readHomeCandidates(data: JudgeScreenResponse | null, codes: string[], reached?: string[]) {
  if (data?.status !== 'ok' || typeof data.generated_at !== 'string' ||
      !Number.isFinite(timestamp(data.generated_at)) ||
      !Array.isArray(data.algorithms) || !data.algorithms.length ||
      !data.algorithms.every(a => typeof a?.id === 'string' && typeof a.name === 'string') ||
      !Array.isArray(data.stocks) || !data.stocks.length || !data.stocks.every(validStock)) return null;
  return homeCandidates(data, codes, reached);
}

// reached는 목표가에 도달한 종목(대문자). 후보에서는 빼지만 확정 건수에는 넣지 않는다.
export function homeCandidates(data: ScreenData, signalCodes: readonly string[], reached: readonly string[] = []) {
  const signals = new Set(signalCodes.map(code => code.toUpperCase()));
  const hidden = new Set([...signals, ...reached]);
  const names = new Map(data.algorithms.map(a => [a.id, conditionName(a)]));
  const met: Candidate[] = [];
  const imminent: Candidate[] = [];
  const preparing: Candidate[] = [];
  const interest: Candidate[] = [];

  for (const stock of data.stocks) {
    if (stock.exclusions.length || hidden.has(stock.code.toUpperCase())) continue;
    const matched = coreIds.find(id => stock.matched.includes(id));
    if (matched) {
      met.push({ stock, combination: { id: matched, name: names.get(matched) ?? CORE_NAMES[matched] }, remaining: [] });
      continue;
    }

    let best: Candidate | undefined;
    for (const id of coreIds) {
      const parts = stock.core_parts?.[id];
      if (!parts?.length || parts.some(p => p.ok === null)) continue;
      const remaining = parts.filter(p => p.ok === false).map(p => p.label);
      // 수급 데이터가 없어 자동 통과한 조건은 준비 근거에서 제외한다.
      if (remaining.length === 2 && !parts.some(p => p.ok && !p.label.includes('미적용'))) continue;
      // 동률이면 coreIds에서 먼저 나온 조합을 유지한다.
      if (!best || remaining.length < best.remaining.length) {
        best = { stock, combination: { id, name: names.get(id) ?? CORE_NAMES[id] }, remaining };
      }
    }
    if (best?.remaining.length === 0) continue;
    if (best?.remaining.length === 1) imminent.push(best);
    else if (best?.remaining.length === 2) preparing.push(best);
    else interest.push({ stock, combination: null, remaining: [] });
  }

  return {
    generatedAt: data.generated_at,
    baseDates: [...new Set(data.stocks.map(s => s.base_date).filter(Boolean))].sort(),
    met: topFive(met),
    imminent: topFive(imminent),
    preparing: topFive(preparing),
    interest: imminent.length || preparing.length ? [] : topFive(interest),
    counts: {
      analyzed: data.stocks.length, confirmed: signals.size, met: met.length,
      imminent: imminent.length, preparing: preparing.length, interest: imminent.length || preparing.length ? 0 : interest.length,
    },
  };
}

const stages = [
  { key: 'met', label: '핵심조합 충족', tone: 'var(--ink)' },
  { key: 'imminent', label: '신호 임박', tone: 'var(--quality-warn)' },
  { key: 'preparing', label: '준비 후보', tone: 'var(--link)' },
  { key: 'interest', label: '일반 관심 종목 · 매매 신호 아님', tone: 'var(--body)' },
] as const;

export type StagedCandidate = Candidate & { label: string; tone: string };

// 후보가 있는 단계만 순서대로 돌려준다. 단계별 목록은 이미 점수순이다.
export function candidateStages(data: ReturnType<typeof homeCandidates>) {
  return stages.filter(({ key }) => data[key].length).map(({ key, label, tone }) => ({
    key, label, items: data[key].map((c): StagedCandidate => ({ ...c, label, tone })),
  }));
}

export function orderedCandidates(data: ReturnType<typeof homeCandidates>): StagedCandidate[] {
  return candidateStages(data).flatMap(stage => stage.items);
}
