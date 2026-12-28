import type { Algorithm, ScreenStock } from '@/types/judge-screen';

export const presets = {
  score: '타점 60점+',
  masters: '거장 매수 우세',
  votes24: '판정단 매수 우세',
};

export interface Selection {
  ids: string[];
  mode: 'and' | 'or';
  preset?: keyof typeof presets;
}

export function parseSelection(query: string, algorithms: Algorithm[]): Selection {
  const params = new URLSearchParams(query);
  const valid = new Set(algorithms.map(a => a.id));
  const ids = [...new Set(params.get('a')?.split(',').filter(id => valid.has(id)))];
  const preset = params.get('preset');
  return {
    ids,
    mode: params.get('mode') === 'or' ? 'or' : 'and',
    preset: preset === 'score' || preset === 'masters' || preset === 'votes24' ? preset : undefined,
  };
}

export function serializeSelection({ ids, mode, preset }: Selection) {
  const params = new URLSearchParams();
  if (ids.length) params.set('a', ids.join(','));
  if (mode === 'or') params.set('mode', mode);
  if (preset) params.set('preset', preset);
  return params.toString().replaceAll('%2C', ',');
}

// KST 17:40부터 당일 16:40 배치를 요구하고 그 전에는 직전 평일을 본다.
export function isBatchStale(generated: number, now: number) {
  const kstOffset = 9 * 3600000;
  const deadline = new Date(now + kstOffset);
  deadline.setUTCHours(17, 40, 0, 0);
  if (deadline.getTime() > now + kstOffset) deadline.setUTCDate(deadline.getUTCDate() - 1);
  while ([0, 6].includes(deadline.getUTCDay())) {
    deadline.setUTCDate(deadline.getUTCDate() - 1);
  }
  const scheduled = deadline.getTime() - kstOffset - 3600000;
  return !Number.isFinite(generated) || generated < scheduled;
}

export function evaluate(stock: ScreenStock, { ids, mode, preset }: Selection) {
  if (preset === 'score' && (stock.score ?? 0) < 60) return false;
  if (preset === 'masters' || preset === 'votes24') {
    const { buy, neutral, sell } = stock[preset];
    if (buy <= neutral + sell) return false;
  }
  const hit = (id: string) => stock.matched.includes(id);
  if (!ids.length || (mode === 'and' ? ids.every(hit) : ids.some(hit))) return true;
  const possible = (id: string) => hit(id) || stock.unknown.includes(id);
  return (mode === 'and' ? ids.every(possible) : ids.some(possible)) ? null : false;
}

export function matches(stock: ScreenStock, selection: Selection) {
  return evaluate(stock, selection) === true;
}

export type SortKey = 'score' | 'price' | 'pct_change' | 'masters' | 'votes24';

export function compareStocks(key: SortKey, descending: boolean) {
  const value = (s: ScreenStock) => key === 'masters' || key === 'votes24' ? s[key].buy : s[key];
  return (a: ScreenStock, b: ScreenStock) => {
    const x = value(a), y = value(b);
    if (x == null || y == null) return Number(x == null) - Number(y == null);
    return descending ? y - x : x - y;
  };
}
