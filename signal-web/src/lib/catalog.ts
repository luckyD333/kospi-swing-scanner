import type { CardProps } from '@/lib/adapt';

export function activeSignalCards(cards: CardProps[]) {
  return cards.filter(c => c.strategyId !== 'all' && c.signalStatus !== 'STOPPED_OUT' && c.signalStatus !== 'STALE');
}

export function groupSignalCards(rawCards: CardProps[], timeframe = 'ALL') {
  const grouped = new Map<string, CardProps[]>();
  for (const c of rawCards) {
    const arr = grouped.get(c.ticker) ?? [];
    arr.push(c);
    grouped.set(c.ticker, arr);
  }
  return Array.from(grouped.values())
    .filter(group => timeframe === 'ALL' || group.some(c => c.timeframe === timeframe))
    .map(group => {
      const candidates = timeframe === 'ALL' ? group : group.filter(c => c.timeframe === timeframe);
      const rep = candidates.reduce((best, c) => {
        const br = best.rank ?? Infinity;
        const cr = c.rank ?? Infinity;
        if (cr < br) return c;
        if (cr === br) return (c.signalStrength ?? -Infinity) > (best.signalStrength ?? -Infinity) ? c : best;
        return best;
      });
      const tagSet = new Set<string>();
      const allStrategyTags: Array<{ label: string; timeframe: string }> = [];
      for (const c of group) {
        const key = `${c.strategyLabel}|${c.timeframe}`;
        if (!tagSet.has(key)) {
          tagSet.add(key);
          allStrategyTags.push({ label: c.strategyLabel, timeframe: c.timeframe });
        }
      }
      return { ...rep, allStrategyTags };
    });
}

// 표시 제외 기준 plan_expired 또는 price_drift >= target
export const isHidden = (card: CardProps): boolean => {
  const fr = card.signalFreshness;
  if (!fr) return false;
  if (fr.plan_expired) return true;
  const drift = fr.price_drift_pct;
  const target = card.reward1Pct;
  if (drift != null && target != null && drift >= target) return true;
  return false;
};

export function confirmedTickers(cards: CardProps[]) {
  return groupSignalCards(activeSignalCards(cards)).filter(c => !isHidden(c)).map(c => c.ticker);
}
