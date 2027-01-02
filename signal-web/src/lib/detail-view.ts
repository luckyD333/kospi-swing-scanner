import type { Panel } from './api';
import { conditionName } from './judge-screen';
import { llmStatuses } from './llm-judgments';
import type { Algorithm, ScreenStock } from '@/types/judge-screen';
import type { LlmRepresentative } from '@/types/llm-judgment';
import type { MusePick } from '@/types/muse-results';

export const unavailable = (reason: string) => '확인 불가 · ' + reason;

function panelReason(panel?: Panel | null) {
  if (panel === undefined) return '분석 조회 실패';
  return panel === null ? '분석 대기 중' : '판정 의견 없음';
}

function firstSentence(text: string) {
  return text.trim().split(/(?<=[.!?。])\s+|\n/)[0];
}

export function verdictLine(panel: Panel | null | undefined, pick: MusePick | null,
  stock: ScreenStock | null, representative?: LlmRepresentative) {
  const summary = firstSentence(panel?.summary ?? '');
  if (summary) return summary;
  if (pick) return firstSentence(pick.reason || '') || `AI 최종 선정 ${pick.rank}위`;
  if (stock?.verdict) return stock.verdict;
  if (representative) return llmStatuses[representative.status].label;
  return unavailable(panelReason(panel));
}

function verdictColor(verdict: string) {
  if (verdict.includes('매수')) return 'var(--gain)';
  if (verdict.includes('중립')) return 'var(--muted)';
  if (verdict.includes('매도')) return 'var(--loss)';
  if (verdict.includes('유보')) return 'var(--quality-warn)';
  return 'var(--tag)';
}

// 같은 색이더라도 서로 다른 판정 문구는 합치지 않는다.
export function verdictDistribution(panel?: Panel | null) {
  return (['masters', 'experts'] as const).map(key => {
    const members = panel?.[key] ?? [];
    const counts = new Map<string, number>();
    for (const { verdict } of members) counts.set(verdict, (counts.get(verdict) ?? 0) + 1);
    return {
      label: key === 'masters' ? '거장' : '전문가', reason: panelReason(panel),
      segments: Array.from(counts, ([verdict, count]) => ({
        verdict, count, color: verdictColor(verdict), percent: 100 * count / members.length,
      })),
    };
  });
}

export function pricePosition(price: number, stop: number, target: number) {
  if (target <= stop || ![price, stop, target].every(Number.isFinite)) return null;
  return Math.max(0, Math.min(100, 100 * (price - stop) / (target - stop)));
}

export type Flow = { date: string; foreign: number | null; institution: number | null; individual: number | null };

const investors = [['foreign', '외국인'], ['institution', '기관'], ['individual', '개인']] as const;
export const signed = (n: number) => n.toLocaleString('ko-KR', { signDisplay: 'exceptZero' });

export function recentFlow(rows: Flow[]) {
  const days = [...rows].sort((a, b) => b.date.localeCompare(a.date)).slice(0, 5);
  const totals = investors.map(([key, label]) => {
    // 일부 날짜의 누락을 순매수 0주로 합산하지 않는다.
    const values = days.map(row => row[key]).filter((v): v is number => v != null);
    const value = values.length > 0 && values.length === days.length ? values.reduce((a, b) => a + b) : null;
    return { label, value };
  });
  return { days, totals };
}

export type FlowSummary = ReturnType<typeof recentFlow>;

export const conditionLabels = { ok: '충족', unknown: '확인 불가', miss: '미충족', warn: '주의' };

function conditionValue(stock: ScreenStock, id: string) {
  const parts = stock.core_parts?.[id];
  if (parts?.length) return `${parts.filter(part => part.ok).length}/${parts.length} 충족`;
  const m = stock.metrics;
  if (!m) return;
  // 조건과 측정 기간이 일치하는 종목별 수치만 사용한다.
  switch (id) {
    case 'K30': case 'K31': case 'P02': return m.rsi == null ? undefined : 'RSI ' + m.rsi.toFixed(1);
    case 'K03': case 'K05': case 'P12':
      return m.tradingValue == null ? undefined : (m.tradingValue / 1e8).toFixed(1) + '억 원';
    case 'K28': return m.volRatio == null ? undefined : m.volRatio.toFixed(2) + '배';
    case 'K13': case 'K15': case 'P01':
      return m.ma20 == null ? undefined : '20일선 ' + m.ma20.toLocaleString('ko-KR');
    case 'K14': case 'K16': case 'P08':
      return m.ma60 == null ? undefined : '60일선 ' + m.ma60.toLocaleString('ko-KR');
    case 'K17':
      if (m.ma5 == null || m.ma20 == null || m.ma60 == null) return;
      return [m.ma5, m.ma20, m.ma60].map(v => v.toLocaleString('ko-KR')).join(' / ');
  }
}

export function conditionsFor(stock: ScreenStock | null, algorithms: Algorithm[] = []) {
  if (!stock) return [];
  return algorithms.map(algorithm => {
    const { id } = algorithm;
    const status = stock.matched.includes(id) ? 'ok' : stock.unknown.includes(id) ? 'unknown' : 'miss';
    return { algorithm, name: conditionName(algorithm), status, value: conditionValue(stock, id) } as const;
  });
}

export type Condition = ReturnType<typeof conditionsFor>[number];
