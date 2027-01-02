// @vitest-environment jsdom
import { act } from 'react';
import { flushSync } from 'react-dom';
import { createRoot } from 'react-dom/client';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, expect, it, vi } from 'vitest';
import DetailClient from '@/components/DetailClient';
import UnifiedDetail, { type UnifiedDetailProps } from '@/components/UnifiedDetail';
import { adaptDetailV2 } from '@/lib/adapt';
import type { Panel } from '@/lib/api';
import type { QuoteSnapshot, RepresentativeJudgment } from '@/types/llm-judgment';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: () => {}, push: () => {} }) }));

const NOW = Date.parse('2027-01-04T10:00:00+09:00');

const quoteSnapshot: QuoteSnapshot = {
  price: 10100, changePct: 1.0, asOf: '2027-01-04T09:59:00+09:00',
  session: 'regular', source: 'live_quote', timeBasis: 'observed',
  afterHours: null, nxt: null,
};

const representative: RepresentativeJudgment = {
  source: 'universe', timeframe: '1d', style: 'swing', passed: true, rejectReasons: [],
  confidence: 70, priceConfidence: 65,
  prices: { entry: 10000, stop: 9500, target: 11200, chaseLimit: 10300 },
  reason: '추세 유효', stateSummary: '상태 요약',
  inputPrice: 9900, inputAsOf: '2027-01-04T09:50:00+09:00',
  judgedAt: '2027-01-04T09:55:00+09:00', expiresAt: '2027-01-05T08:10:00+09:00',
  resultStatus: 'valid', hasDataError: false, expired: false, delayed: false,
  held: false, heldAt: null, unreviewedDisclosures: [],
  disclosureStatus: 'reflected', fundamentalsInjected: false,
};

const finalValue = {
  version: 1, passed: true, confidence: 70, score: null,
  prices: { entry: 10000, stop: 9500, target: 11200, chaseLimit: 10300 },
  priceOrigin: 'llm' as const, priceAsOf: '2027-01-04T09:55:00+09:00', valueOrigin: 'llm',
  representativeLinked: true, reason: '추세 유효',
  judgedAt: '2027-01-04T09:55:00+09:00', expiresAt: '2027-01-05T08:10:00+09:00',
  expired: false, pricesValid: true,
};

const panel: Panel = {
  generated_at: '2027-01-04T09:40:00+09:00', summary: '종합', risks: '위험',
  agreement: '공통', disagreement: '엇갈림',
  masters: [{ name: '거장1', verdict: '매수', reason: '근거' }],
  experts: [{ name: '전문가1', verdict: '중립', reason: '근거' }],
  fundamentalsInjected: false,
};

function detailProps(over: Partial<UnifiedDetailProps['ai']> = {}): UnifiedDetailProps {
  return {
    quoteSnapshot,
    ai: {
      panel, pick: null, pickReason: 'AI 최종 10에 선정되지 않음',
      representative, finalValue, referencePlan: null,
      disclosureObservation: {
        status: 'ok', observedAt: '2027-01-04T10:00:00+09:00', held: false, heldAt: null,
        expired: false, hasDataError: false, disclosureStatus: 'reflected',
      },
      llmJudgments: [{
        source: 'strategy', strategy: 'breakout', timeframe: '1d', style: 'swing',
        passed: true, rejectReasons: [], prices: null, winProb: 60,
        action: 'enter_now', excludeCode: null, reason: '돌파', stateSummary: '상태',
        inputPrice: 9800, inputAsOf: '2027-01-04T09:30:00+09:00',
        judgedAt: '2027-01-04T09:35:00+09:00', expiresAt: '2027-01-05T08:10:00+09:00',
        resultStatus: 'valid', hasDataError: false, expired: true, delayed: false,
        held: false, heldAt: null, unreviewedDisclosures: [],
        disclosureStatus: 'unknown', fundamentalsInjected: false,
      }],
      now: NOW, ...over,
    },
    technical: {
      stock: null, screen: null, stockReason: '현재 기술 분석 결과에 없음',
      matches: [], showStrategy: false, strategyReason: '현재 확인된 전략 신호 없음', now: NOW,
    },
    sections: {}, saved: undefined,
  };
}

const host = document.createElement('div');
let root: ReturnType<typeof createRoot> | undefined;
afterEach(() => {
  root?.unmount(); root = undefined; host.innerHTML = '';
  vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks();
});

it('헤더 가격은 스냅샷에서만 오고 시간외·NXT 미제공과 유효 상태 배지를 보여 준다', () => {
  const props = detailProps();
  const html = renderToStaticMarkup(
    <DetailClient detail={adaptDetailV2({ ticker: '000010', name: '가나', matches: [] })}
      quoteSnapshot={quoteSnapshot} ai={props.ai} technical={props.technical} marketIndices={{}} />);
  expect(html).toContain('10,100');
  expect(html).toContain('시간외 미제공');
  expect(html).toContain('NXT 미제공');
  expect(html).toContain('판정 유효 상태');
  expect(html).toContain('유효');
  // 판정 입력 기준가는 헤더 현재가와 별개로 보존된다.
  expect(html).toContain('입력 기준가');
  expect(html).toContain('9,900원');
});

it('adaptDetailV2는 live_quote 가격을 상세 가격으로 소비하지 않는다', () => {
  const detail = adaptDetailV2({
    ticker: '000010', name: '가나', matches: [],
    live_quote: { current_price: 777777, change_pct: 9.9, volume: 123 },
  }) as unknown as Record<string, unknown>;
  expect(detail.currentPrice).toBeUndefined();
  expect(detail.priceDisplay).toBeUndefined();
  expect(JSON.stringify(detail)).not.toContain('777777');
});

it('실시간 중요 공시가 도착하면 120초 갱신을 기다리지 않고 즉시 비활성화한다', async () => {
  const fetcher = vi.fn(async (url: string) => {
    const key = url.split('/').at(-1)?.split('?')[0];
    if (key === 'disclosure') return Response.json({
      fetched_at: '2027-01-04T10:01:00+09:00',
      data: [{ title: '유상증자결정', date: '2027-01-04', source: 'DART', url: null, original: true, clauses: [] }],
      observation: {
        status: 'ok', observedAt: '2027-01-04T10:01:00+09:00', held: true,
        heldAt: '2027-01-04T10:01:00+09:00', expired: true, hasDataError: false,
        disclosureStatus: 'unreviewed',
      },
    });
    if (url.includes('llm-judgments')) return new Response(null, { status: 503 });
    return Response.json({ data: [], fetched_at: '2027-01-04T10:01:00+09:00' });
  });
  vi.stubGlobal('fetch', fetcher);
  const props = detailProps();
  await act(async () => {
    root = createRoot(host);
    root.render(<DetailClient detail={adaptDetailV2({ ticker: '000010', name: '가나', matches: [] })}
      quoteSnapshot={quoteSnapshot} ai={props.ai} technical={props.technical} marketIndices={{}} />);
  });
  const urls = fetcher.mock.calls.map(([url]) => String(url));
  expect(urls.some(url => url.includes('/analysis/quote'))).toBe(false);
  expect(host.textContent).toContain('신규 공시 미검토');
  expect(host.textContent).toContain('참고 구간(신규 공시 미검토)');
  expect(host.textContent).not.toContain('추격 한도');
});

it('공시 조회 실패를 공시 없음으로 처리하지 않고 데이터 오류로 표시한다', async () => {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const key = url.split('/').at(-1)?.split('?')[0];
    if (key === 'disclosure') return new Response(null, { status: 503 });
    if (url.includes('llm-judgments')) return new Response(null, { status: 503 });
    return Response.json({ data: [], fetched_at: '2027-01-04T10:01:00+09:00' });
  }));
  const props = detailProps();
  await act(async () => {
    root = createRoot(host);
    root.render(<DetailClient detail={adaptDetailV2({ ticker: '000010', name: '가나', matches: [] })}
      quoteSnapshot={quoteSnapshot} ai={props.ai} technical={props.technical} marketIndices={{}} />);
  });
  expect(host.textContent).toContain('데이터 오류');
});

it('만료 시각이 지나면 재조회 없이 실행형 표시를 닫는다', async () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date('2027-01-05T08:09:59+09:00'));
  vi.stubGlobal('fetch', vi.fn(async () =>
    Response.json({ data: [], fetched_at: '2027-01-05T08:09:59+09:00' })));
  const props = detailProps();
  props.ai = { ...props.ai, now: Date.now() };
  props.technical = { ...props.technical, now: Date.now() };
  await act(async () => {
    root = createRoot(host);
    root.render(<DetailClient detail={adaptDetailV2({ ticker: '000010', name: '가나', matches: [] })}
      quoteSnapshot={quoteSnapshot} ai={props.ai} technical={props.technical} marketIndices={{}} />);
  });
  expect(host.textContent).toContain('참고 구간 상단');
  await act(async () => { vi.advanceTimersByTime(2000); });
  expect(host.textContent).toContain('참고 구간(만료)');
  expect(host.textContent).toContain('만료');
});

it('분포·카운트 없이 메타데이터와 재무 미반영 배지를 표시하고 게이지는 한 번만 나온다', () => {
  const html = renderToStaticMarkup(<UnifiedDetail {...detailProps()} />);
  expect(html).not.toContain('verdict-distribution');
  expect(html).not.toMatch(/매수 1|중립 1|분포/);
  expect(html.match(/data-chart="score-gauge"/g)).toHaveLength(1);
  expect(html).toContain('재무 미반영');
  expect(html).toContain('입력 기준가');
  expect(html).toContain('공시 반영');
  // 만료된 전략 판정은 현재 통과·즉시 진입으로 표시하지 않는다.
  expect(html).toContain('판정 당시');
  expect(html).toContain('판정 당시 결과');
  expect(html).not.toMatch(/>결과 <b/);
  // 신뢰도·가격 승률은 상단 요약 카드에 없다.
  const summary = html.slice(html.indexOf('data-section="summary"'), html.indexOf('data-section="chart"'));
  expect(summary).not.toMatch(/신뢰도|승률/);
});

it('차단이면 만료·보류보다 먼저 표시하고 계획을 참고 구간(차단)으로 중립화한다', () => {
  const props = detailProps({
    representative: { ...representative, held: true, expired: true },
  });
  props.technical = {
    ...props.technical,
    stock: {
      code: '000010', name: '가나', market: 'KOSPI', price: 10000, pct_change: 0,
      volume_rank: 1, market_cap_rank: 1, score: 50, verdict: '관망', stage: 3,
      stage_name: '상승', stage_sub: '', matched: [], unknown: [],
      votes24: { buy_dominant: false }, masters: { buy_dominant: false, representative: '중립' },
      plan: { rr: 1, target_estimated: false, trade_allowed: false, block_reasons: ['제외 조건'] },
      checklist: [], supports: [], resistances: [], exclusions: [], judges: [],
      base_date: '2027-01-04', intraday_excluded: false, bars_source: 'chart', missing_inputs: [],
    },
  };
  const html = renderToStaticMarkup(<UnifiedDetail {...props} />);
  expect(html).toContain('참고 구간(차단)');
  expect(html).not.toContain('추격 한도');
  expect(html).toContain('판정 당시 손익비');
});
