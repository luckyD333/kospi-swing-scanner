import { adaptSignal, type CardProps } from '@/lib/adapt';
import type { SignalsResponse } from '@/types/signal';

export function activeSignalCards(cards: CardProps[]) {
  return cards.filter(c => c.strategyId !== 'all' && c.signalStatus !== 'STOPPED_OUT' && c.signalStatus !== 'STALE');
}

export function groupSignalCards(rawCards: CardProps[]) {
  const grouped = new Map<string, CardProps[]>();
  for (const c of rawCards) {
    const arr = grouped.get(c.ticker) ?? [];
    arr.push(c);
    grouped.set(c.ticker, arr);
  }
  return Array.from(grouped.values())
    .map(group => {
      // 유효한 전략이 없을 때만 만료 안내용 대표를 남긴다.
      const valid = group.filter(c => !isHidden(c));
      const selected = valid.length ? valid : group;
      const rep = selected.reduce((best, c) => {
        const br = best.rank ?? Infinity;
        const cr = c.rank ?? Infinity;
        if (cr < br) return c;
        if (cr === br) return (c.signalStrength ?? -Infinity) > (best.signalStrength ?? -Infinity) ? c : best;
        return best;
      });
      const tagSet = new Set<string>();
      const allStrategyTags: Array<{ label: string; timeframe: string }> = [];
      for (const c of selected) {
        const key = `${c.strategyLabel}|${c.timeframe}`;
        if (!tagSet.has(key)) {
          tagSet.add(key);
          allStrategyTags.push({ label: c.strategyLabel, timeframe: c.timeframe });
        }
      }
      return { ...rep, allStrategyTags };
    });
}

// 표시 제외 기준 목표가 도달, plan_expired 또는 price_drift >= target.
// 공개 응답에는 목표가가 없어 상승폭으로 비교할 수 없으므로 서버가 정한 상태를 먼저 본다.
export const isHidden = (card: CardProps): boolean => {
  if (card.signalStatus === 'TARGET_REACHED') return true;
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

// 목표가에 도달했고 남은 유효 전략이 없는 종목(대문자). 전략 신호에만 적용한다.
export function reachedTickers(cards: CardProps[]) {
  const live = new Set(confirmedTickers(cards).map(ticker => ticker.toUpperCase()));
  const reached = activeSignalCards(cards).filter(c => c.signalStatus === 'TARGET_REACHED')
    .map(c => c.ticker.toUpperCase());
  return [...new Set(reached)].filter(ticker => !live.has(ticker));
}

// 조회에 실패했거나 스캔이 지연되면 어떤 종목이 확정이고 목표가에 도달했는지 알 수 없으므로 null을 돌려준다.
export function signalTickers(data: SignalsResponse | null) {
  if (!data || data.scan_freshness_warning) return null;
  const cards = data.signals.map(s => adaptSignal(s, data.generated_at_display));
  return { confirmed: confirmedTickers(cards), reached: reachedTickers(cards) };
}
