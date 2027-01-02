import { describe, expect, it } from 'vitest';
import { computeValidity, metaValidity } from '@/lib/detail-view';
import type {
  DisclosureObservation, FinalValue, QuoteSnapshot, RepresentativeJudgment,
} from '@/types/llm-judgment';

const NOW = Date.parse('2027-01-04T10:00:00+09:00');

const representative = (over: Partial<RepresentativeJudgment> = {}): RepresentativeJudgment => ({
  source: 'universe', timeframe: '1d', style: 'swing', passed: true, rejectReasons: [],
  confidence: 70, priceConfidence: 65,
  prices: { entry: 10000, stop: 9500, target: 11200, chaseLimit: 10300 },
  reason: '근거', stateSummary: '상태',
  inputPrice: 9900, inputAsOf: '2027-01-04T09:50:00+09:00',
  judgedAt: '2027-01-04T09:55:00+09:00', expiresAt: '2027-01-05T08:10:00+09:00',
  resultStatus: 'valid', hasDataError: false, expired: false, delayed: false,
  held: false, heldAt: null, unreviewedDisclosures: [],
  disclosureStatus: 'reflected', fundamentalsInjected: true,
  ...over,
});

const finalValue = (over: Partial<FinalValue> = {}): FinalValue => ({
  version: 1, passed: true, confidence: 70, score: null,
  prices: { entry: 10000, stop: 9500, target: 11200, chaseLimit: 10300 },
  priceOrigin: 'llm', priceAsOf: '2027-01-04T09:55:00+09:00', valueOrigin: 'llm',
  representativeLinked: true, reason: '근거',
  judgedAt: '2027-01-04T09:55:00+09:00', expiresAt: '2027-01-05T08:10:00+09:00',
  expired: false, pricesValid: true,
  ...over,
});

const quote: QuoteSnapshot = {
  price: 10100, changePct: 1.0, asOf: '2027-01-04T10:00:00+09:00',
  session: 'regular', source: 'live_quote', timeBasis: 'observed',
  afterHours: null, nxt: null,
};

const observation = (over: Partial<DisclosureObservation> = {}): DisclosureObservation => ({
  status: 'ok', observedAt: '2027-01-04T10:00:00+09:00', held: false, heldAt: null,
  expired: false, hasDataError: false, disclosureStatus: 'reflected', ...over,
});

const base = () => ({
  blocked: false, representative: representative(), finalValue: finalValue(),
  observation: observation(), quoteSnapshot: quote, now: NOW,
});

describe('공통 유효 상태 우선순위', () => {
  it('차단 > 데이터 오류 > 신규 공시 미검토 > 만료 순으로 정한다', () => {
    const all = {
      ...base(), blocked: true,
      representative: representative({ hasDataError: true, held: true, expired: true }),
    };
    expect(computeValidity(all).status).toBe('blocked');
    expect(computeValidity({ ...all, blocked: false }).status).toBe('data_error');
    expect(computeValidity({
      ...all, blocked: false, representative: representative({ held: true, expired: true }),
    }).status).toBe('disclosure_unreviewed');
    expect(computeValidity({
      ...all, blocked: false, representative: representative({ expired: true }),
    }).status).toBe('expired');
    expect(computeValidity(base()).status).toBe('valid');
  });

  it('원래 판정 결과·오류·보류·만료 사실을 독립적으로 보존한다', () => {
    const validity = computeValidity({
      ...base(), blocked: true,
      representative: representative({
        resultStatus: 'invalid', hasDataError: true, held: true, expired: true,
      }),
    });
    expect(validity).toMatchObject({
      status: 'blocked', resultStatus: 'invalid',
      blocked: true, hasDataError: true, held: true, expired: true, planEnabled: false,
    });
  });

  it('실시간 공시 관측의 보류·실패를 즉시 반영하고 빈 목록으로 보류를 해제하지 않는다', () => {
    expect(computeValidity({
      ...base(), observation: observation({ held: true, disclosureStatus: 'unreviewed' }),
    }).status).toBe('disclosure_unreviewed');
    expect(computeValidity({
      ...base(), observation: observation({ status: 'unavailable', hasDataError: true }),
    }).status).toBe('data_error');
    expect(computeValidity({
      ...base(), observation: observation({ status: 'partial', hasDataError: true }),
    }).status).toBe('data_error');
    expect(computeValidity({ ...base(), disclosureFailed: true }).status).toBe('data_error');
    // 저장된 보류는 실시간 빈 목록으로 풀리지 않는다.
    expect(computeValidity({
      ...base(), representative: representative({ held: true }),
      observation: observation({ status: 'empty' }),
    }).status).toBe('disclosure_unreviewed');
  });

  it('만료 시각이 지나면 재조회 없이 만료로 본다', () => {
    const at = Date.parse('2027-01-05T08:10:00+09:00');
    expect(computeValidity({ ...base(), now: at - 1000 }).status).toBe('valid');
    expect(computeValidity({ ...base(), now: at }).status).toBe('expired');
    expect(computeValidity({
      ...base(), representative: representative({ delayed: true }),
    }).status).toBe('expired');
  });
});

describe('실행형 계획 활성화', () => {
  it('유효·연결·스냅샷·가격 순서가 모두 맞을 때만 켠다', () => {
    expect(computeValidity(base()).planEnabled).toBe(true);
    expect(computeValidity({ ...base(), finalValue: finalValue({ representativeLinked: false }) }).planEnabled).toBe(false);
    expect(computeValidity({ ...base(), finalValue: null }).planEnabled).toBe(false);
    expect(computeValidity({ ...base(), quoteSnapshot: { ...quote, price: null } }).planEnabled).toBe(false);
    expect(computeValidity({ ...base(), quoteSnapshot: null }).planEnabled).toBe(false);
    expect(computeValidity({
      ...base(),
      representative: representative({ prices: { entry: 9000, stop: 9500, target: 11200, chaseLimit: 9100 } }),
    }).planEnabled).toBe(false);
    expect(computeValidity({
      ...base(), representative: representative({ resultStatus: 'excluded', passed: false }),
    }).planEnabled).toBe(false);
  });

  it('비활성 사유별 참고 구간 표현을 준다', () => {
    expect(computeValidity(base()).referenceLabel).toBe('참고 구간 상단');
    expect(computeValidity({ ...base(), blocked: true }).referenceLabel).toBe('참고 구간(차단)');
    expect(computeValidity({
      ...base(), representative: representative({ expired: true }),
    }).referenceLabel).toBe('참고 구간(만료)');
    expect(computeValidity({
      ...base(), representative: representative({ held: true }),
    }).referenceLabel).toBe('참고 구간(신규 공시 미검토)');
  });
});

describe('판정별 메타데이터 유효 상태', () => {
  it('전략 판정도 만료·보류·오류를 현재 유효 상태로 구분한다', () => {
    expect(metaValidity(representative(), NOW)).toMatchObject({ status: 'valid', enabled: true });
    expect(metaValidity(representative({ expired: true }), NOW)).toMatchObject({ status: 'expired', enabled: false });
    expect(metaValidity(representative({ held: true }), NOW).status).toBe('disclosure_unreviewed');
    expect(metaValidity(representative({ hasDataError: true, resultStatus: 'invalid' }), NOW).status).toBe('data_error');
  });
});
