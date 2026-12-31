// @vitest-environment jsdom
import { flushSync } from 'react-dom';
import { createRoot } from 'react-dom/client';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import HomePage from '@/app/page';
import CandidatesPage from '@/app/candidates/page';
import JudgePage from '@/app/judge/page';
import ScreenPage from '@/app/screen/page';
import Results from '@/app/screen/Results';
import CatalogClient from '@/components/CatalogClient';
import HomeCandidates from '@/components/HomeCandidates';
import JudgeList from '@/components/JudgeList';
import TickerCard from '@/components/TickerCard';
import { LlmCell } from '@/components/LlmVerdict';
import { fetchLlmSummaries } from '@/lib/api';
import { homeCandidates } from '@/lib/home-candidates';
import { homeMuse, mergeCards } from '@/lib/home-grid';
import type { LlmStatus, LlmSummary } from '@/types/llm-judgment';
import type { ScreenData, ScreenStock } from '@/types/judge-screen';
import type { MusePick, MuseResultsResponse } from '@/types/muse-results';
import example from './fixtures/judge-screen.json';

vi.mock('next/navigation', () => ({
  useRouter: () => ({ refresh: () => {} }), useSearchParams: () => new URLSearchParams(),
}));

const summary = (code: string, status: LlmStatus, confidence: number | null, entry: number | null = null): LlmSummary =>
  ({ code, status, confidence, entry, judged_at: null, expires_at: null });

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
  rank: i + 1, code: codes[i], name, price: 10000, pct_change: 1, entry: 9900, stop: 9500, target: 11000, score: 80, stage: '상승', core_matches: [],
  filter_passed: true, win_prob: 55, expert1_votes: null, expert2_votes: null, judges24: null, reason: '이유', counter: '',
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
  ['pending', '판정 대기 중'], ['excluded', '매매 제외'], ['skip', '계획 없음'], ['invalid', '안전 기준 미충족'],
  ['valid', '통과'], ['expired', '판정 만료'], ['delayed', '갱신 지연'],
] as const)('%s 는 "%s"로 표시하고 통과일 때만 진입가를 보여 준다', (status, label) => {
  // 서버가 잘못 보내더라도 유효하지 않은 진입가는 표시하지 않는다
  host.innerHTML = renderToStaticMarkup(<LlmCell summary={summary('000001', status, 72.5, 10100)} />);
  expect(host.textContent).toContain('72.5%');
  expect(host.textContent).toContain(label);
  expect(host.textContent!.includes('10,100원')).toBe(status === 'valid');
});

it.each(['pending', 'excluded', 'valid', 'expired'] as const)('홈 카드는 판정이 %s 여도 추천이 저장한 가격을 신뢰도와 함께 표시한다', status => {
  const [card] = mergeCards([], homeMuse(muse), null, { '000001': summary('000001', status, 72.5, 10100) });
  host.innerHTML = renderToStaticMarkup(<TickerCard card={card} index={0} />);
  expect(host.textContent).toMatch(/진입가9,900손절가9,500목표가11,000신뢰도72.5%/);
  expect(host.textContent).not.toContain('10,100');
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
  ['홈', '9,900', () => <CatalogClient cards={[]} muse={homeMuse(muse)} llm={llm} marketIndices={{}} generatedAtDisplay="" />],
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

it('스크리너는 점수순을 유지하고, 고르면 신뢰도순 정렬과 통과 종목 필터를 적용한다', () => {
  mount(<Results stocks={stocks} ids={[]} labels={new Map()} unknownCount={0} llm={llm} />);
  expect(host.textContent).toContain('모델이 추정한 값');
  expect(shown()).toEqual(names);
  const header = [...host.querySelectorAll<HTMLButtonElement>('thead button')].find(b => b.textContent!.startsWith('신뢰도'))!;
  click(header);
  expect(shown()).toEqual(['나종목', '가종목', '다종목']);
  click(header);
  expect(shown(), '신뢰도가 없는 종목은 오름차순에서도 마지막').toEqual(['가종목', '나종목', '다종목']);
  click(passedOnly());
  expect(shown()).toEqual(['가종목']);
  expect(host.textContent).toContain('결과 1종목');
  expect(host.textContent).not.toMatch(/9,700원|10,600원/);
});

it('통과 종목이 없으면 필터를 고를 수 없고, 고른 뒤 사라지면 이유를 알리고 풀 수 있다', () => {
  const none = { '000001': summary('000001', 'expired', 60) };
  const results = (value: Record<string, LlmSummary>) =>
    <Results stocks={stocks} ids={[]} labels={new Map()} unknownCount={0} llm={value} />;
  mount(results(none));
  expect(passedOnly().disabled).toBe(true);
  flushSync(() => root!.render(results(llm)));
  click(passedOnly());
  flushSync(() => root!.render(results(none)));
  expect(host.textContent).toContain('AI 판정을 통과한 종목이 없습니다');
  click(passedOnly());
  expect(shown()).toEqual(names);
});

it('AI 추천은 추천 순위를 유지하며 판정을 붙이고, 판정 조회 실패를 알린다', () => {
  const now = Date.parse(generated_at);
  mount(<JudgeList data={muse} now={now} llm={llm} />);
  expect(shown()).toEqual(names);
  expect([...host.querySelectorAll('article')].slice(0, 3).map(a => a.textContent)).toEqual([
    expect.stringMatching(/9,900원.*60%통과/), expect.stringMatching(/80%매매 제외/), expect.stringContaining('판정 대기 중'),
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
  ['홈', '9,900', HomePage], ['후보', '10,100원', CandidatesPage],
  ['AI 추천', '9,900원', JudgePage], ['스크리너', '10,100원', ScreenPage],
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
