// @vitest-environment jsdom
import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it, vi } from 'vitest';
import Results from '@/app/screen/Results';
import CatalogClient from '@/components/CatalogClient';
import JudgeList from '@/components/JudgeList';
import LlmPlan from '@/components/LlmPlan';
import { computeValidity } from '@/lib/detail-view';
import { adaptSignal } from '@/lib/adapt';
import { isHidden, signalTickers } from '@/lib/catalog';
import { readHomeCandidates } from '@/lib/home-candidates';
import { homeMuse, homeScreen } from '@/lib/home-grid';
import type { JudgeScreenResponse, ScreenData } from '@/types/judge-screen';
import type { MusePick } from '@/types/muse-results';
import type { Signal, SignalsResponse } from '@/types/signal';
import example from './fixtures/judge-screen.json';
import { resultsProps, screenList } from './fixtures/screen-list';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

const generated_at = '2026-12-28T15:40:00+09:00';
const data = example as ScreenData;
// 투표 수를 뺀 공개 응답
const pick: MusePick = {
  rank: 1, code: '005930', name: '삼성전자', price: 100000, pct_change: 1.2, score: 82.5, stage: '매수',
  core_matches: [], filter_passed: true, reason: '돌파', counter: '',
};

function judge(fields: Partial<MusePick>) {
  return renderToStaticMarkup(<JudgeList now={Date.parse(generated_at)} data={{
    status: 'ok', history: [], latest: {
      generated_at, received_at: generated_at, market_summary: '', source: 'muse', schema_version: '1.0',
      picks: [{ ...pick, ...fields }],
    },
  }} />);
}

it('투표 수 없이 회의 명단과 결론을 표시한다', () => {
  const html = judge({
    group_conclusions: { expert: '추세 확인' },
    votes_detail: {
      expert1: [{ name: '김민준', stance: 'for' }],
      masters: [{ name: '박거장', stance: 'for', style: 'short' }],
      judges24: [{ name: '최위원', stance: 'buy' }, { name: '정위원', stance: 'sell' }],
    },
  });
  for (const text of ['거장 판정', '전문가 회의', '판정단 · 규칙 판정', '추세 확인', '김민준', '박거장', '최위원']) {
    expect(html).toContain(text);
  }
  expect(html).not.toMatch(/찬성 \d|\d표|매수 \d|24명 집계|집계 기반/);
});

it('투표 수가 섞여 와도 표시하지 않고, 보여 줄 내용이 없으면 회의를 생략한다', () => {
  const html = judge({
    expert1_votes: 5, expert2_votes: { short: 3, mid: 0, long: null },
    judges24: { buy: 15, neutral: 5, sell: 2, hold: 2 },
  });
  expect(html).not.toMatch(/찬성 \d|\d표|매수 15|3\/4|24명 집계/);
  expect(judge({})).not.toMatch(/회의 내용|판정단/);
});

it('기술 분석 표에 투표 수를 표시하지 않는다', () => {
  const html = renderToStaticMarkup(<Results data={screenList()} {...resultsProps} />);
  expect(html).toContain('거장 판정');
  expect(html).toContain(data.stocks[0].masters.representative);
  expect(html).not.toMatch(/매수 \d+ · 중립|매도 \d+ · 유보/);
});

const stock = data.stocks[0];
function signal(status: string, id = 'strategy_one_d_v2') {
  return {
    ticker: stock.code, name: '도달종목', product_type: 'STOCK', signal_status: status,
    strategy: { id, label: '', timeframe: '1D' }, trade_plan: { entry: null, stop: null, target_1: null },
  } as unknown as Signal;
}
const response = (...signals: Signal[]) => ({ signals, generated_at_display: '' }) as unknown as SignalsResponse;
const screen = {
  ...data, status: 'ok', stocks: [{ ...stock, score: 90, exclusions: [], matched: ['R1'], plan: null }],
} as unknown as JudgeScreenResponse;

it('목표가에 도달한 종목은 가격이 없어도 후보에 넣지 않는다', () => {
  expect(isHidden(adaptSignal(signal('TARGET_REACHED'), ''))).toBe(true);
  const reached = signalTickers(response(signal('TARGET_REACHED')))!;
  expect(reached).toEqual({ confirmed: [], reached: [stock.code] });
  expect(readHomeCandidates(screen, [])!.counts.met).toBe(1);
  expect(readHomeCandidates(screen, reached.confirmed, reached.reached)!.counts).toMatchObject({ met: 0, confirmed: 0 });
  // 유효한 전략이 남아 있으면 확정 종목이다
  expect(signalTickers(response(signal('TARGET_REACHED'), signal('VALID', 'strategy_two'))))
    .toEqual({ confirmed: [stock.code], reached: [] });
});

it('목표가에 도달한 전략만 제외하고 AI 분석 출처는 홈에 유지한다', () => {
  vi.stubGlobal('IntersectionObserver', class { observe() {} disconnect() {} unobserve() {} });
  const muse = homeMuse({ latest: { generated_at, picks: [{ ...pick, code: stock.code, name: '도달종목' }] } });
  const home = (status: string) => renderToStaticMarkup(<CatalogClient marketIndices={{}} generatedAtDisplay=""
    cards={[adaptSignal(signal(status), '')]} muse={muse} screen={homeScreen(screen)} />);
  try {
    expect(home('VALID')).toContain('도달종목');
    expect(home('TARGET_REACHED')).toContain('도달종목');
  } finally {
    vi.unstubAllGlobals();
  }
});

it.each(['expired', 'delayed'] as const)('%s 판정은 만료로 표시하고 실행형 계획을 닫는다', status => {
  const representative = {
    source: 'universe' as const, timeframe: '1d', style: 'swing' as const, passed: true,
    rejectReasons: [], confidence: 70, priceConfidence: 55, reason: '수급 개선',
    stateSummary: null, prices: null, inputPrice: 9900, inputAsOf: generated_at,
    judgedAt: generated_at, expiresAt: '2026-12-31T15:30:00+09:00',
    resultStatus: 'valid' as const, hasDataError: false,
    expired: status === 'expired', delayed: status === 'delayed',
    held: false, heldAt: null, unreviewedDisclosures: [],
    disclosureStatus: 'reflected' as const, fundamentalsInjected: false,
  };
  const validity = computeValidity({
    representative, now: Date.parse('2027-01-04T10:00:00+09:00'),
  });
  const html = renderToStaticMarkup(<LlmPlan representative={representative} validity={validity} />);
  expect(html).toContain('유효 상태');
  expect(html).toContain('만료');
  expect(html).toContain('입력 기준가');
});
