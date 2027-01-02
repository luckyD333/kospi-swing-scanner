import type { Panel } from './api';
import { conditionName } from './judge-screen';
import { timestamp } from './judge';
import type { Algorithm, ScreenStock } from '@/types/judge-screen';
import type {
  DisclosureObservation, FinalValue, JudgmentMeta, QuoteSnapshot,
  RepresentativeJudgment, ResultStatus,
} from '@/types/llm-judgment';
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
  stock: ScreenStock | null, representative?: RepresentativeJudgment | null) {
  const summary = firstSentence(panel?.summary ?? '');
  if (summary) return summary;
  if (pick) return firstSentence(pick.reason || '') || `AI 최종 선정 ${pick.rank}위`;
  if (stock?.verdict) return stock.verdict;
  if (representative) return resultLabels[representative.resultStatus];
  return unavailable(panelReason(panel));
}

export const resultLabels: Record<ResultStatus, string> = {
  valid: '유효', excluded: '매매 제외', skip: '진입 보류',
  invalid: '안전 기준 미충족', pending: '판정 대기 중',
};

// ── 공통 유효 상태 ────────────────────────────────────────────────────────
// 우선순위는 차단 > 데이터 오류 > 신규 공시 미검토 > 만료 > 기본 판정 상태다.
// 원래 판정 결과·오류·보류·만료 사실은 각각 독립적으로 보존한다.

export type ValidityStatus =
  | 'blocked' | 'data_error' | 'disclosure_unreviewed' | 'expired' | ResultStatus;

export interface DetailValidity {
  status: ValidityStatus;
  label: string;
  tone: string;
  resultStatus: ResultStatus;
  blocked: boolean;
  hasDataError: boolean;
  held: boolean;
  expired: boolean;
  planEnabled: boolean;
  // 추격 한도의 중립 표현. 비활성이면 사유를 붙인 참고 구간으로 표시한다.
  referenceLabel: string;
}

const validityLabels: Record<ValidityStatus, { label: string; tone: string }> = {
  blocked: { label: '차단', tone: 'var(--quality-bad)' },
  data_error: { label: '데이터 오류', tone: 'var(--quality-bad)' },
  disclosure_unreviewed: { label: '신규 공시 미검토', tone: 'var(--quality-warn)' },
  expired: { label: '만료', tone: 'var(--muted)' },
  valid: { label: '유효', tone: 'var(--quality-good)' },
  excluded: { label: '매매 제외', tone: 'var(--quality-bad)' },
  skip: { label: '진입 보류', tone: 'var(--quality-warn)' },
  invalid: { label: '안전 기준 미충족', tone: 'var(--quality-bad)' },
  pending: { label: '판정 대기 중', tone: 'var(--muted)' },
};

const referenceLabels: Partial<Record<ValidityStatus, string>> = {
  blocked: '참고 구간(차단)',
  data_error: '참고 구간(데이터 오류)',
  disclosure_unreviewed: '참고 구간(신규 공시 미검토)',
  expired: '참고 구간(만료)',
};

function metaExpired(meta: JudgmentMeta | null | undefined, now: number) {
  if (!meta) return false;
  if (meta.expired || meta.delayed) return true;
  return meta.expiresAt != null && now >= timestamp(meta.expiresAt);
}

export interface ValidityInput {
  blocked?: boolean;
  representative?: RepresentativeJudgment | null;
  finalValue?: FinalValue | null;
  observation?: DisclosureObservation | null;
  // 실시간 공시 조회 자체가 실패한 경우. 공시 없음으로 처리하지 않는다.
  disclosureFailed?: boolean;
  quoteSnapshot?: QuoteSnapshot | null;
  now: number;
}

export function computeValidity({
  blocked = false, representative, finalValue, observation,
  disclosureFailed = false, quoteSnapshot, now,
}: ValidityInput): DetailValidity {
  const resultStatus = representative?.resultStatus ?? 'pending';
  const hasDataError = Boolean(representative?.hasDataError)
    || Boolean(observation?.hasDataError)
    || observation?.status === 'partial' || observation?.status === 'unavailable'
    || disclosureFailed;
  // 저장된 보류는 실시간 빈 목록으로 해제되지 않는다. 해제는 새 대표 판정으로만 확인한다.
  const held = Boolean(representative?.held) || Boolean(observation?.held);
  const linked = Boolean(finalValue?.representativeLinked);
  const expired = metaExpired(representative, now)
    || Boolean(observation?.expired)
    || Boolean(linked && finalValue
      && (finalValue.expired
        || (finalValue.expiresAt != null && now >= timestamp(finalValue.expiresAt))));
  const status: ValidityStatus = blocked ? 'blocked'
    : hasDataError ? 'data_error'
    : held ? 'disclosure_unreviewed'
    : expired ? 'expired'
    : resultStatus;
  const prices = representative?.prices;
  const planEnabled = resultStatus === 'valid' && !blocked && !hasDataError && !held && !expired
    && linked && quoteSnapshot?.price != null
    && prices != null && 0 < prices.stop && prices.stop < prices.entry && prices.entry < prices.target;
  return {
    status, ...validityLabels[status], resultStatus,
    blocked, hasDataError, held, expired, planEnabled,
    referenceLabel: planEnabled ? '참고 구간 상단' : referenceLabels[status] ?? '참고 구간 상단',
  };
}

// 전략별 판정 하나의 현재 유효 상태. 과거 판단은 판정 당시 결과로만 보존한다.
export function metaValidity(meta: JudgmentMeta, now: number) {
  const expired = metaExpired(meta, now);
  const status: ValidityStatus = meta.hasDataError ? 'data_error'
    : meta.held ? 'disclosure_unreviewed'
    : expired ? 'expired'
    : meta.resultStatus;
  return {
    status, ...validityLabels[status], expired,
    enabled: status === 'valid',
    referenceLabel: referenceLabels[status] ?? '참고 구간 상단',
  };
}

export const disclosureLabels = {
  reflected: '공시 반영됨', unreviewed: '신규 공시 미검토', unknown: '공시 반영 확인 불가',
} as const;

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
  const m = stock.metrics;
  if (!m) return;
  // 조건과 측정 기간이 일치하는 종목별 수치만 사용한다. 부품 충족 개수는 표시하지 않는다.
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
