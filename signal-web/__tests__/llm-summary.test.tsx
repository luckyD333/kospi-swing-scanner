// @vitest-environment jsdom
import { flushSync } from 'react-dom';
import { createRoot } from 'react-dom/client';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import HomePage from '@/app/page';
import CandidatesPage from '@/app/candidates/page';
import JudgePage from '@/app/judge/page';
import Results from '@/app/screen/Results';
import CatalogClient from '@/components/CatalogClient';
import HomeCandidates from '@/components/HomeCandidates';
import JudgeList from '@/components/JudgeList';
import TickerCard from '@/components/TickerCard';
import { MetricRow } from '@/components/CardShell';
import { confidenceMetric, LlmCell, priceMetrics } from '@/components/LlmVerdict';
import { fetchLlmSummaries } from '@/lib/api';
import { homeCandidates } from '@/lib/home-candidates';
import { homeMuse, mergeCards } from '@/lib/home-grid';
import type { LlmStatus, LlmSummary } from '@/types/llm-judgment';
import type { ScreenData, ScreenStock } from '@/types/judge-screen';
import type { MusePick, MuseResultsResponse } from '@/types/muse-results';
import example from './fixtures/judge-screen.json';
import { listStock, resultsProps, screenList } from './fixtures/screen-list';

vi.mock('next/navigation', () => ({
  useRouter: () => ({ refresh: () => {} }), useSearchParams: () => new URLSearchParams(),
}));

const summary = (code: string, status: LlmStatus, confidence: number | null, entry: number | null = null): LlmSummary =>
  ({ code, status, confidence, price_confidence: null, price_source: entry ? 'final' : null, entry, stop: entry && entry - 400, target: entry && entry + 900, judged_at: null, expires_at: null });

// 기본 순서는 가, 나, 다이고 신뢰도 순서는 나, 가, 다이다.
const llm = {
  '000001': summary('000001', 'valid', 60, 10100),
  '000002': summary('000002', 'excluded', 80),
  '000003': summary('000003', 'pending', null),
};
const names = ['가종목', '나종목', '다종목'];
const codes = Object.keys(llm);

const stocks: ScreenStock[] = names.map((name, i) => ({
  ...(example as ScreenData).stocks[0], code: codes[i], name, score: 90 - i, matched: ['R1'],
}));
const screen: ScreenData = { ...(example as ScreenData), stocks };
const picks: MusePick[] = names.map((name, i) => ({
  rank: i + 1, code: codes[i], name, price: 10000, pct_change: 1, score: 80, stage: '상승', core_matches: [],
  filter_passed: true, expert1_votes: null, expert2_votes: null, judges24: null, reason: '이유', counter: '',
}));
const generated_at = '2026-12-28T14:30:00+09:00';
const latest = { generated_at, received_at: generated_at, market_summary: '', source: 'muse', schema_version: '1.0', picks };
const muse: MuseResultsResponse = { status: 'ok', latest, history: [] };

const host = document.createElement('div');
let root: ReturnType<typeof createRoot> | undefined;
function mount(element: React.ReactNode) {
  root = createRoot(host);
  flushSync(() => root!.render(element));
}
beforeEach(() => {
  vi.stubGlobal('IntersectionObserver', class { observe() {} disconnect() {} unobserve() {} });
});
afterEach(() => {
  root?.unmount();
  root = undefined;
  host.innerHTML = '';
  vi.unstubAllGlobals();
});

// 화면에 나온 종목 이름을 순서대로 읽는다.
const shown = () => host.textContent!.match(/[가나다]종목/g)?.filter((name, i, all) => all.indexOf(name) === i) ?? [];
const passedOnly = () => [...host.querySelectorAll('button')].find(b => b.textContent === '통과 종목만')!;
const click = (button: HTMLElement) => flushSync(() => button.click());
function sortBy(value: string) {
  const select = host.querySelector<HTMLSelectElement>('select[aria-label="정렬"]')!;
  select.value = value;
  flushSync(() => { select.dispatchEvent(new Event('change', { bubbles: true })); });
}

it.each([
  ['pending', '판정 대기 중'], ['excluded', '매매 제외'], ['skip', '진입 보류'], ['invalid', '안전 기준 미충족'],
  ['valid', '통과'], ['expired', '판정 만료'], ['delayed', '갱신 지연'],
] as const)('%s 는 "%s"로 표시하고 세 가격도 함께 보여 준다', (status, label) => {
  host.innerHTML = renderToStaticMarkup(<LlmCell summary={summary('000001', status, 72.5, 10100)} />);
  expect(host.textContent).toContain('72.5%');
  expect(host.textContent).toContain(label);
  expect(host.textContent).toContain('진입 10,100원 손절 9,700원 목표 11,000원');
});

it('가격 승률과 출처가 계산한 가격임을 표에 적는다', () => {
  const row = { ...summary('000001', 'skip', 53, 10100), price_confidence: 39 };
  host.innerHTML = renderToStaticMarkup(<LlmCell summary={row} />);
  expect(host.textContent).toContain('53% 진입 보류 · 가격 승률 39%');
  expect(host.textContent).not.toContain('계산');
  host.innerHTML = renderToStaticMarkup(<LlmCell summary={{ ...row, price_source: 'strategy' }} />);
  expect(host.textContent).toContain('(전략 계산)');
  host.innerHTML = renderToStaticMarkup(
    <MetricRow items={[...priceMetrics({ ...row, price_source: 'screener' }), confidenceMetric(row)]} />);
  expect(host.textContent).toBe('진입가10,100원기술 분석 계산손절가9,700원목표가11,000원신뢰도53%진입 보류가격 승률 39%');
});

it.each(['pending', 'excluded', 'valid', 'expired'] as const)('홈 카드는 판정이 %s 일 때도 세 가격과 신뢰도를 함께 표시한다', status => {
  const [card] = mergeCards([], homeMuse(muse), null, { '000001': summary('000001', status, 72.5, 10100) });
  host.innerHTML = renderToStaticMarkup(<TickerCard card={card} index={0} />);
  expect(host.textContent).toContain('진입가10,100손절가9,700목표가11,000신뢰도72.5%');
});

it('가격 없이 통과한 종목은 통과와 신뢰도를 표시하고 세 가격은 비운다', () => {
  const valid = summary('000001', 'valid', 72.5);
  host.innerHTML = renderToStaticMarkup(<MetricRow items={[...priceMetrics(valid), confidenceMetric(valid)]} />);
  expect(host.textContent).toBe('진입가—손절가—목표가—신뢰도72.5%통과');
});

it('신뢰도가 없으면 —, 요약을 받지 못한 종목은 대기 중이 아니라 확인 불가로 표시한다', () => {
  const [card] = mergeCards([], homeMuse(muse), null, { '000001': summary('000001', 'pending', null) });
  host.innerHTML = renderToStaticMarkup(<TickerCard card={card} index={0} />);
  expect(host.textContent).toMatch(/신뢰도—판정 대기 중/);
  host.innerHTML = renderToStaticMarkup(<TickerCard card={{ ...card, llm: undefined }} index={0} />);
  expect(host.textContent).toContain('판정 확인 불가');
  expect(host.textContent).not.toContain('대기 중');
});

it.each([
  ['홈', '10,100', () => <CatalogClient cards={[]} muse={homeMuse(muse)} llm={llm} marketIndices={{}} generatedAtDisplay="" />],
  ['후보', '10,100원', () => <HomeCandidates data={homeCandidates(screen, [])} llm={llm} />],
])('%s는 기본 순서를 유지하고, 고르면 신뢰도순 정렬과 통과 종목 필터를 적용한다', (_, price, element) => {
  mount(element());
  expect(host.textContent).toContain('모델이 추정한 값');
  expect(shown()).toEqual(names);
  expect(passedOnly().getAttribute('aria-pressed')).toBe('false');
  sortBy('ai');
  expect(shown()).toEqual(['나종목', '가종목', '다종목']);
  click(passedOnly());
  expect(shown()).toEqual(['가종목']);
  expect(host.textContent).toContain(price);
  click(passedOnly());
  sortBy(host.querySelector<HTMLOptionElement>('select[aria-label="정렬"] option')!.value);
  expect(shown()).toEqual(names);
});

it('기술 분석은 서버가 준 순서와 판정을 그대로 표시하고, 기본 목록에 통과 종목이 없어도 통과 필터를 켤 수 있다', () => {
  const results = (value: Partial<Record<string, LlmSummary>>) =>
    <Results data={screenList(stocks.map(s => listStock(s, value[s.code] ?? null)))} {...resultsProps} />;
  mount(results(llm));
  expect(host.textContent).toContain('모델이 추정한 값');
  expect(shown()).toEqual(names);
  expect(host.textContent).toContain('10,100원');
  expect(host.textContent).toContain('손절 9,700원 목표 11,000원');
  expect(passedOnly().disabled).toBe(false);
  // 기본 목록 밖의 통과 종목도 전체 검색으로 찾을 수 있어야 한다.
  flushSync(() => root!.render(results({ '000001': summary('000001', 'expired', 60) })));
  expect(passedOnly().disabled).toBe(false);
  flushSync(() => root!.render(
    <Results data={screenList(stocks.map(s => listStock(s, null)), { llm_available: false })} {...resultsProps} />));
  expect(passedOnly().disabled).toBe(true);
});

it('AI 분석은 추천 순위를 유지하며 판정을 붙이고, 판정 조회 실패를 알린다', () => {
  const now = Date.parse(generated_at);
  mount(<JudgeList data={muse} now={now} llm={llm} />);
  expect(shown()).toEqual(names);
  expect([...host.querySelectorAll('article')].slice(0, 3).map(a => a.textContent)).toEqual([
    expect.stringMatching(/진입가10,100원손절가9,700원목표가11,000원신뢰도60%통과/), expect.stringMatching(/80%매매 제외/), expect.stringContaining('판정 대기 중'),
  ]);
  flushSync(() => root!.render(<JudgeList data={muse} now={now} llm={null} />));
  expect(host.querySelector('[role="alert"]')!.textContent).toContain('AI 판정을 불러오지 못했습니다');
  expect(shown()).toEqual(names);
});

function mockApi(summaryStatus = 200) {
  const mock = vi.fn(async (url: string) => {
    const { pathname, searchParams } = new URL(url);
    if (pathname.endsWith('/summary')) {
      return summaryStatus !== 200 ? new Response(null, { status: summaryStatus }) : Response.json({
        judgments: searchParams.get('codes')!.split(',').map(code => llm[code as keyof typeof llm]), unavailable: [],
      });
    }
    if (pathname.endsWith('/signals')) return Response.json({ signals: [], market_indices: {} });
    if (pathname.endsWith('/muse-results')) return Response.json(muse);
    if (pathname.endsWith('/judge-screen')) return Response.json(screen);
    return new Response(null, { status: 404 });
  });
  vi.stubGlobal('fetch', mock);
  return () => mock.mock.calls.map(([url]) => String(url)).filter(url => url.includes('llm-judgments'));
}

it.each([
  ['홈', '10,100', HomePage], ['신호 대기', '10,100원', CandidatesPage], ['AI 분석', '10,100원', JudgePage],
])('%s 화면은 판정을 종목별로 반복하지 않고 한 번에 조회하며, 실패해도 목록을 유지한다', async (_, price, page) => {
  const calls = mockApi();
  host.innerHTML = renderToStaticMarkup(await page());
  expect(calls()).toHaveLength(1);
  expect(new URL(calls()[0]).searchParams.get('codes')!.split(',').sort()).toEqual(codes);
  expect(host.textContent).toContain(price);

  mockApi(503);
  host.innerHTML = renderToStaticMarkup(await page());
  expect(host.textContent).toContain('AI 판정을 불러오지 못했습니다');
  expect(shown()).toEqual(names);
});

it('요약 조회는 중복과 형식이 다른 코드를 빼고, 500개씩 나누며, 대상이 없으면 요청하지 않는다', async () => {
  const mock = vi.fn(async (_url: string) => Response.json({ judgments: [], unavailable: [] }));
  vi.stubGlobal('fetch', mock);
  const requested = () => mock.mock.calls.map(([url]) => new URL(url).searchParams.get('codes')!.split(','));
  expect(await fetchLlmSummaries(['한글', 'abc'])).toEqual({});
  expect(mock).not.toHaveBeenCalled();
  await fetchLlmSummaries(['0001a0', '0001A0', '005930', '한글']);
  expect(requested()).toEqual([['0001A0', '005930']]);
  mock.mockClear();
  await fetchLlmSummaries(Array.from({ length: 501 }, (_, i) => String(i).padStart(6, '0')));
  expect(requested().map(chunk => chunk.length)).toEqual([500, 1]);
});
