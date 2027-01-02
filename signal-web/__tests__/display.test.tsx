// @vitest-environment jsdom
import { act } from 'react';
import { flushSync } from 'react-dom';
import { createRoot } from 'react-dom/client';
import { renderToStaticMarkup as render } from 'react-dom/server';
import { afterEach, expect, it, vi } from 'vitest';
import JudgePage from '@/app/judge/page';
import CandidatesPage from '@/app/candidates/page';
import MarketPage from '@/app/market/page';
import ScreenPage from '@/app/screen/page';
import PerformancePage from '@/app/performance/page';
import NotFound from '@/app/not-found';
import JudgeScreen from '@/app/screen/JudgeScreen';
import Results from '@/app/screen/Results';
import CatalogClient from '@/components/CatalogClient';
import DetailClient from '@/components/DetailClient';
import FearGreedGauge from '@/components/FearGreedGauge';
import { adaptDetailV2, adaptSignal } from '@/lib/adapt';
import type { Signal } from '@/types/signal';
import type { ScreenList } from '@/types/judge-screen';
import { resultsProps, screenData, screenList } from './fixtures/screen-list';

vi.mock('next/navigation', () => ({ useRouter: () => ({}), useSearchParams: () => new URLSearchParams(location.search) }));
vi.mock('@/lib/api', () => ({
  fetchPerformance: async () => null, fetchSignals: async () => null,
  fetchMuseResults: async () => null, fetchMuseMarket: async () => null,
  fetchJudgeScreen: async () => null, fetchPlanPerformance: async () => null,
  fetchPlanJudgments: async () => null, fetchLlmSummaries: async () => ({}),
  fetchCatalog: async () => null, fetchCandidates: async () => null,
  fetchScreenList: async () => null, fetchScreenStock: async () => ({
    ...screenData.stocks[0], judges: Array.from({ length: 24 }, (_, i) => ({
      ...screenData.stocks[0].judges[0], no: i + 1, name: '위원' + (i + 1),
    })),
  }),
}));

const host = document.createElement('div');
let root: ReturnType<typeof createRoot> | undefined;
function mount(element: React.ReactNode) {
  root = createRoot(host);
  flushSync(() => root!.render(element));
}
afterEach(() => {
  root?.unmount();
  root = undefined;
  host.innerHTML = '';
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function checkMenu(active: string | null) {
  const menu = host.querySelector('nav[aria-label="추천 및 탐색"]')!;
  // 첫 줄은 SIG-BORA 옆 메뉴, 둘째 줄은 시황 정보다.
  const mainRow = menu.closest('.topnav-main')!;
  expect(mainRow.querySelector('a')?.textContent).toBe('SIG-BORA');
  expect(mainRow.nextElementSibling?.matches('.topnav-market')).toBe(true);
  const links = [...menu.querySelectorAll('a')];
  expect(links.map(a => [a.textContent, a.getAttribute('href')])).toEqual([
    ['시황', '/market'], ['AI 분석', '/judge'], ['기술 분석', '/screen'],
    ['신호 대기', '/candidates'], ['성과', '/performance'],
  ]);
  for (const link of links) {
    const selected = link.getAttribute('href') === active;
    expect(link.getAttribute('aria-current')).toBe(selected ? 'page' : null);
    expect(link.getAttribute('style')?.includes('border-bottom:1px solid var(--ink)')).toBe(selected);
  }
  return menu;
}

it.each([
  ['/judge', JudgePage],
  ['/candidates', CandidatesPage],
  ['/market', () => MarketPage({ searchParams: Promise.resolve({}) })],
  ['/screen', () => ScreenPage({ searchParams: Promise.resolve({}) })],
  ['/performance', PerformancePage],
] as const)('%s 메뉴는 해당 탭만 활성화하고 전략 필터를 표시하지 않는다', async (href, page) => {
  host.innerHTML = render(await page());
  expect(checkMenu(href).querySelector('button')).toBeNull();
});

const match = {
  strategy: { id: 'custom', label: '테스트전략', timeframe: '1D' },
  trade_plan: { rsi_14: 40 },
};
const props = { marketIndices: {}, generatedAtDisplay: '16:40 KST' };
const snapshot = (price: number | null) => ({
  price, changePct: 0.5, asOf: '2026-12-28T16:40:00+09:00', session: 'after_close' as const,
  source: 'confirmed_close' as const, timeBasis: 'confirmed_close' as const,
  afterHours: null, nxt: null,
});

const select = (label: string) => host.querySelector<HTMLSelectElement>(`select[aria-label="${label}"]`)!;
function choose(label: string, value: string) {
  select(label).value = value;
  flushSync(() => { select(label).dispatchEvent(new Event('change', { bubbles: true })); });
}

it('홈은 활성 탭 없이 출처·자산·정렬 필터만 메뉴 뒤에 표시한다', () => {
  host.innerHTML = render(<CatalogClient {...props} cards={[]} />);
  const menu = checkMenu(null);
  expect([...host.querySelectorAll('select')].map(s => s.getAttribute('aria-label')))
    .toEqual(['출처', '자산', '정렬']);
  expect(host.querySelector('.filters label')).toBeNull();
  expect(menu.querySelector('select')).toBeNull();
});

it('결과 0건에서 출처와 자산 필터를 초기화하고 가격 정렬을 유지한다', () => {
  vi.stubGlobal('IntersectionObserver', class { observe() {} disconnect() {} unobserve() {} });
  const cards = ['가나다', '라마바'].map((name, i) => ({
    ...adaptSignal({ ...match, ticker: String(i), name, product_type: 'STOCK' } as Signal, ''),
    currentPrice: 4000 - i,
  }));
  mount(<CatalogClient {...props} cards={cards} />);
  const click = (label: string) => flushSync(() =>
    [...host.querySelectorAll('button')].find(b => b.textContent === label)!.click());
  choose('정렬', 'price');
  choose('출처', '전략 신호');
  choose('자산', 'ETF');
  expect(host.textContent).toContain('조건에 맞는 신호가 없습니다');
  expect(host.textContent).not.toContain('가나다');
  expect(host.textContent).not.toContain('현재 전략 신호가 없습니다');
  expect(host.querySelector('[role="status"] button')?.textContent).toBe('필터 초기화');
  click('필터 초기화');
  expect(host.textContent).toMatch(/라마바[\s\S]*가나다/);
  expect(host.textContent).not.toContain('조건에 맞는 신호가 없습니다');
  expect(['출처', '자산', '정렬'].map(label => select(label).value)).toEqual(['ALL', 'ALL', 'price']);
});

it('ETF 필터는 ETF 20개를 모두 표시하고 주식은 숨긴다', () => {
  vi.stubGlobal('IntersectionObserver', class { observe() {} disconnect() {} unobserve() {} });
  const card = (ticker: string, name: string, product_type: string) =>
    adaptSignal({ ...match, ticker, name, product_type } as Signal, '');
  const etfs = Array.from({ length: 20 }, (_, i) => `지수상품${String(i).padStart(2, '0')}`);
  const cards = [card('000100', '일반주식', 'STOCK'), ...etfs.map((name, i) => card(`40000${i}`, name, 'ETF'))];
  mount(<CatalogClient {...props} cards={cards} />);
  expect(host.textContent).toContain('일반주식');
  choose('자산', 'ETF');
  for (const name of etfs) expect(host.textContent).toContain(name);
  expect(host.textContent).not.toContain('일반주식');
});

it('현재가는 첫 HTML과 마운트 후 같고, 응답에 수식 가격이 섞여도 표시하지 않는다', () => {
  const priced = { ...match, trade_plan: { entry: 3835, stop: 3600, target_1: 4200, target_2: 4300, max_chase: 3880 } };
  const detail = adaptDetailV2({ ticker: '000001', name: '테스트', matches: [priced], live_quote: { current_price: 7777 } });
  const page = <DetailClient detail={detail} quoteSnapshot={snapshot(3900)} marketIndices={{}} />;
  expect(render(page)).toContain('3,900');
  const raf = vi.spyOn(window, 'requestAnimationFrame');
  mount(page);
  expect(host.textContent).toContain('← 목록으로');
  expect(host.textContent).toContain('3,900');
  expect(host.textContent).toContain('전략 선정 근거');
  expect(host.textContent).not.toMatch(/3,835|3,600|4,200|4,300|3,880|7,777|매매 파라미터/);
  expect(raf).not.toHaveBeenCalled();
});

it('상세 화면은 전략 선정 근거만 유지한다', () => {
  const factor = { weight: 40, normalized: 0.6, contribution: 24 };
  const detail = adaptDetailV2({
    ticker: '000001', name: '테스트', potential_score: 75, fundamentals: { per: 12 },
    potential_factors: [{ key: 'liquidity', ...factor }],
    matches: [{ ...match, opportunity_score: 68, opportunity_factors: [{ key: 'bull_reward', ...factor }] }],
  });
  host.innerHTML = render(<DetailClient detail={detail} quoteSnapshot={snapshot(null)} marketIndices={{}} />);
  checkMenu(null);
  expect(host.textContent).toContain('전략 선정 근거');
  expect(host.textContent).not.toMatch(/점수 구성 요소|가중치 × 백분위|12배/);
  expect(host.textContent).not.toMatch(/Factor Breakdown|weights\.yml|percentile/);
});

it('헤더는 스냅샷 가격과 시간외·NXT 미제공만 표시하고 이전 참고 지표는 생략한다', () => {
  const detail = adaptDetailV2({ ticker: '000001', name: '테스트', live_quote: { volume: 1234 } });
  host.innerHTML = render(<DetailClient detail={detail} quoteSnapshot={snapshot(3900)} marketIndices={{}} />);
  expect(host.textContent).toContain('3,900원');
  expect(host.textContent).toContain('시간외 미제공');
  expect(host.textContent).toContain('NXT 미제공');
  expect(host.textContent).not.toContain('거래량 1,234');
  host.innerHTML = render(<DetailClient detail={detail} quoteSnapshot={snapshot(null)} marketIndices={{}} />);
  expect(host.textContent).toContain('최신 시세 미제공');
  expect(host.textContent).not.toContain('주가 참고 지표');
});

it('핵심 조합을 고른 뒤 점수 필터를 적용해도 조합을 유지한다', () => {
  history.replaceState(null, '', '/screen?a=R1');
  try {
    mount(<JudgeScreen data={screenList()} query="view=list&qualified=true&a=R1" now={Date.now()} />);
    const score = [...host.querySelectorAll('button')].find(b => b.textContent === '기술 점수 60점 이상')!;
    score.click();
    expect(location.search).toBe('?a=R1&preset=score');
  } finally {
    history.replaceState(null, '', '/');
  }
});

it('스크리너 행은 상세로 연결하고, 링크를 눌러도 행을 펼치지 않는다', async () => {
  mount(<Results data={screenList()} {...resultsProps} />);
  const link = host.querySelector<HTMLAnchorElement>('tbody a')!;
  expect([link.getAttribute('href'), link.getAttribute('aria-label')]).toEqual(['/signals/000010', '가나 상세 보기']);
  const row = host.querySelector('tbody button')!;
  link.addEventListener('click', event => event.preventDefault());
  act(() => { link.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true })); });
  expect(row.getAttribute('aria-expanded')).toBe('false');
  await act(async () => { row.dispatchEvent(new MouseEvent('click', { bubbles: true })); });
  expect(row.getAttribute('aria-expanded')).toBe('true');
  expect(host.textContent).toContain('규칙 판정');
  expect(host.textContent).not.toContain('24명');
  expect(host.textContent).not.toContain('매수 15');
  expect(host.textContent).toContain('판정단');
  expect(host.querySelector('[aria-label=거장]')).not.toBeNull();
  expect(host.textContent).not.toContain('회의 내용');
});

it.each([false, true])('갱신 경고 %s에도 홈 공통 시각을 숨긴다', warning => {
  host.innerHTML = render(<CatalogClient {...props} cards={[]} scanFreshnessWarning={warning} />);
  const time = host.querySelector('.topnav-time')!;
  expect(time).toBeNull();
  expect(host.textContent).not.toContain('16:40 KST');
});

it.each([
  ['Extreme Fear', '극단적 공포'], ['Fear', '공포'], ['Neutral', '중립'],
  ['Greed', '탐욕'], ['Extreme Greed', '극단적 탐욕'],
] as const)('%s 구간을 한국어로 표시한다', (label, ko) => {
  host.innerHTML = render(<FearGreedGauge data={{ label, score: 50, history: [], status: 'informational',
    components: { momentum: 50, breadth: 50, volatility: 50 } }} />);
  expect(host.querySelector('.topnav-greed')?.textContent).toBe(ko);
  expect(host.textContent).not.toContain(label);
});

it('없는 페이지에서 첫 화면으로 이동할 수 있다', () => {
  host.innerHTML = render(<NotFound />);
  expect(host.textContent).toContain('페이지를 찾을 수 없습니다');
  expect(host.querySelector('a')?.getAttribute('href')).toBe('/');
});

it('표 스크롤과 데이터 변경, 0건 후 재표시 시 오른쪽 흐림을 갱신한다', () => {
  vi.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(390);
  const width = vi.spyOn(Element.prototype, 'scrollWidth', 'get').mockReturnValue(1200);
  const { stocks } = screenList();
  const results = (rows: ScreenList['stocks']) => <Results data={screenList(rows)} {...resultsProps} />;
  mount(results(stocks));
  expect(host.textContent).toContain('옆으로 밀어 보기');
  const scroller = host.querySelector('table')!.parentElement!;
  expect(scroller.dataset.atEnd).toBe('false');
  for (const left of [810, 400, 810]) {
    scroller.scrollLeft = left;
    act(() => { scroller.dispatchEvent(new Event('scroll')); });
    expect(scroller.dataset.atEnd).toBe(String(left === 810));
  }
  width.mockReturnValue(1400);
  flushSync(() => root!.render(results([...stocks])));
  expect(scroller.dataset.atEnd).toBe('false');
  width.mockReturnValue(1200);
  flushSync(() => root!.render(results(stocks)));
  expect(scroller.dataset.atEnd).toBe('true');

  flushSync(() => root!.render(results([])));
  expect(host.querySelector('table')).toBeNull();
  flushSync(() => root!.render(results(stocks)));
  expect(host.querySelector('table')!.parentElement!.dataset.atEnd).toBe('false');
});

it('전체 신호가 만료되면 후보 링크를, 필터 적용 후에는 초기화를 표시한다', () => {
  const card = {
    ...adaptSignal({ ...match, ticker: '000001', name: '만료종목', product_type: 'STOCK' } as Signal, ''),
    signalFreshness: { bars_since_trigger: 10, price_drift_pct: null, plan_expired: true },
  };
  mount(<CatalogClient {...props} cards={[card]} />);
  expect(host.textContent).toContain('현재 표시할 수 있는 신호가 없습니다');
  expect(host.textContent).toContain('신호 1개 중 0개 표시');
  expect(host.querySelector('[role="status"] a')?.getAttribute('href')).toBe('/candidates');
  expect(host.querySelector('[role="status"] button')).toBeNull();
  choose('자산', '주식');
  expect(host.querySelector('[role="status"] button')?.textContent).toBe('필터 초기화');
  expect(host.textContent).toContain('신호 1개 중 0개 표시');
  choose('출처', 'AI 추천');
  expect(host.textContent).not.toContain('신호 1개 중 0개 표시');
});

it('상세는 quote 없이 4개 조회를 병렬로 시작하고 수급 실패와 무관하게 차트와 스냅샷을 표시한다', async () => {
  const fetcher = vi.fn(async (url: string) => {
    const key = url.split('/').at(-1);
    if (key === 'flow') return new Response(null, { status: 503 });
    const data = key === 'chart' ? [{ date: '20261228', close: 43000, volume: 1000 }] : [];
    return Response.json({ data, fetched_at: '2026-12-28T16:45:00+09:00' });
  });
  vi.stubGlobal('fetch', fetcher);
  const detail = adaptDetailV2({ ticker: '000001', name: '테스트' });
  await act(async () => {
    mount(<DetailClient detail={detail} quoteSnapshot={snapshot(43210)} marketIndices={{}} />);
    expect(fetcher.mock.calls.map(([url]) => url.split('/').at(-1))).toEqual(['flow', 'chart', 'disclosure', 'news']);
  });
  expect(host.textContent).toContain('43,210원');
  expect(host.textContent).toContain('조회 실패');
  expect(host.querySelector('svg[aria-label*="종가"]')?.innerHTML).not.toMatch(/NaN|Infinity/);
  expect(host.querySelector('[aria-label="거래일별 종가"]')?.getAttribute('aria-valuetext')).toContain('43,000원');
});
