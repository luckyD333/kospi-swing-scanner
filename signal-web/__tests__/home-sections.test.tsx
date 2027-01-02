import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, expect, it, vi } from 'vitest';
import Page from '@/app/page';
import CandidatesPage from '@/app/candidates/page';
import example from './fixtures/judge-screen.json';

vi.mock('next/navigation', () => ({ useRouter: () => ({}) }));
vi.mock('@/lib/adapt', () => ({ HOLDING_GUIDE_ENABLED: false, adaptSignal: (signal: unknown) => signal }));

function stock(code: string, score: number | null) {
  return { ...example.stocks[0], code, name: code, score, exclusions: [], matched: [],
    core_parts: { R1: [{ label: '거래량', ok: false }] } };
}

const picks = Array.from({ length: 11 }, (_, i) => ({
  code: 'ab' + (i + 1), name: '추천종목' + (i + 1), rank: i + 1,
  reason: '거래량 증가', price: 12000, pct_change: 2,
})).reverse();

function mockData(failure = '', empty = false) {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const key = new URL(url).pathname.split('/').pop();
    if (failure === key) throw new Error('조회 실패');
    if (key === 'signals') return Response.json({
      signals: [{ ticker: 'Ab1', name: '신호주식', signalComponents: [],strategyId: 'R1', strategyLabel: '전략', timeframe: '1d' }],
      scan_freshness_warning: failure === 'stale', market_indices: {},
    });
    if (key === 'muse-results') return Response.json({ latest: empty ? null : { generated_at: '2026-12-28T14:30:00+09:00', picks } });
    if (failure === 'unrun') return Response.json({ status: 'empty', generated_at: null, stocks: [] });
    return Response.json({ ...example, stocks: [
      stock('미달', 59.9), stock('미산정', null),
      ...empty ? [] : [{ ...stock('aB1', 60), name: '종목1' }, stock('기준점', 60), { ...stock('고득점', 91), exclusions: failure === 'excluded' ? ['거래량'] : [] }],
    ] });
  }));
}
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

const cardsOf = (html: string) => html.split('<footer')[0].split('class="ticker-card"').slice(1);
const sourcesOf = (card: string) => ['전략 신호', 'AI 분석', '기술 분석'].filter(s => card.includes(`>${s}</span>`));
const disabledSources = (html: string) => ['전략 신호', 'AI 분석', '기술 분석']
  .filter(s => new RegExp(`<option[^>]* disabled=""[^>]*>${s}<`).test(html));

it('홈에 순위순 추천 10개와 60점 이상만 점수순으로 표시하고 출처를 교차 표시한다', async () => {
  mockData('excluded');
  const html = renderToStaticMarkup(await Page());
  const cards = cardsOf(html);
  expect(cards).toHaveLength(12);
  // 세 출처가 모두 고른 종목은 카드 하나로 합치고 출처를 모두 표시한다.
  expect(cards[0]).toContain('>신호주식<');
  expect(cards.map(sourcesOf)).toEqual([
    ['전략 신호', 'AI 분석', '기술 분석'], ...Array(9).fill(['AI 분석']), ['기술 분석'], ['기술 분석'],
  ]);
  cards.slice(1, 10).forEach((card, i) => {
    expect(card).toContain(`>추천종목${i + 2}<`);
    expect(card).toMatch(new RegExp(`>근거</div><div[^>]*>추천 순위 ${i + 2}위<`));
    expect(card).toContain('>12,000<');
    expect(card).toContain('+2.00%');
  });
  expect(cards[10]).toMatch(/>고득점<.*>점수<\/div><div[^>]*>91\.0</);
  expect(cards[11]).toMatch(/>기준점<.*>점수<\/div><div[^>]*>60\.0</);
  expect(cards.map(card => card.includes('제외 사유 있음'))).toEqual(cards.map((_, i) => i === 10));
  expect(html).not.toMatch(/추천종목11|미달|미산정/);
  expect(html).toContain('href="/judge"');
  expect(html).toContain('href="/screen"');
  expect(html).not.toMatch(/전체 확정|단계별 관찰 후보/);
});

it('상단 지표, 필터, 신호, AI 분석, 기술 분석 카드 순서를 유지하고 후보 단계는 없다', async () => {
  mockData();
  const html = renderToStaticMarkup(await Page());
  const order = ['class="topnav topnav-main"', 'class="topnav topnav-market"', 'class="catalog-notice"', '>추천순<', 'class="ticker-card"', '>신호주식<', '>추천종목2<', '>고득점<', '<footer']
    .map(text => html.indexOf(text));
  expect(order).not.toContain(-1);
  expect(order).toEqual([...order].sort((a, b) => a - b));
  // 한 그리드로 합쳤으므로 필터 아래에 출처별 제목을 넣지 않는다.
  expect(html.slice(order[3], order[8])).not.toContain('<h2');
  expect(html).not.toMatch(/전체 확정|단계별 관찰 후보|신호 임박|준비 후보|일반 관심 종목|핵심조합 충족/);
});

it.each(['signals', 'stale'])('전략 신호 오류나 지연에도 다른 목록을 표시한다 (%s)', async failure => {
  mockData(failure);
  const html = renderToStaticMarkup(await Page());
  expect(html).toContain(failure === 'signals' ? '전략 신호를 불러오지 못했습니다' : '데이터 갱신 중');
  expect(html).toContain('>추천종목1<');
  expect(html).toContain('>고득점<');
  expect(html).not.toContain('신호주식');
  expect(html).not.toContain('>전략 신호</span>');
});

it('AI 조회 실패 시에도 기술 분석을 표시한다', async () => {
  mockData('muse-results');
  const html = renderToStaticMarkup(await Page());
  expect(html).toContain('AI 분석을 불러오지 못했습니다');
  expect(html).not.toContain('기술 분석을 불러오지 못했습니다');
  expect(cardsOf(html).map(sourcesOf)).toEqual([['전략 신호', '기술 분석'], ['기술 분석'], ['기술 분석']]);
  expect(html).toContain('>고득점<');
});

it('빈 추천과 점수 미달을 조회 실패와 구분한다', async () => {
  mockData('', true);
  const empty = renderToStaticMarkup(await Page());
  expect(empty).not.toContain('불러오지 못했습니다');
  expect(empty).not.toContain('미달');
  expect(cardsOf(empty).map(sourcesOf)).toEqual([['전략 신호']]);
  // 결과가 없는 출처는 필터에서 고를 수 없다.
  expect(disabledSources(empty)).toEqual(['AI 분석', '기술 분석']);

  mockData('muse-results', true);
  const museFailed = renderToStaticMarkup(await Page());
  expect(museFailed).toContain('AI 분석을 불러오지 못했습니다');
  expect(museFailed).not.toContain('기술 분석을 불러오지 못했습니다');
  mockData('judge-screen', true);
  const screenFailed = renderToStaticMarkup(await Page());
  expect(screenFailed).toContain('기술 분석을 불러오지 못했습니다');
  expect(screenFailed).not.toContain('AI 분석을 불러오지 못했습니다');
});

it('후보 메뉴를 활성화하고 요약과 확정 종목을 제외한 목록을 표시한다', async () => {
  mockData();
  const html = renderToStaticMarkup(await CandidatesPage());
  expect(html).toMatch(/href="\/candidates" aria-current="page"[^>]*>신호 대기</);
  expect(html).toContain('전체 확정 1');
  expect(html).toContain('신호 임박');
  expect(html).toContain('고득점');
  expect(html).not.toContain('종목1');
});

it.each(['signals', 'judge-screen', 'stale'])('후보 조회 실패 또는 스캔 지연 시 안내만 표시한다 (%s)', async failure => {
  mockData(failure);
  const html = renderToStaticMarkup(await CandidatesPage());
  expect(html).toContain('후보를 불러오지 못했습니다');
  expect(html).not.toMatch(/전체 신호 현황|단계별 관찰 후보/);
});

it('판정 배치 미실행을 점수 미달과 구분한다', async () => {
  mockData('unrun');
  const unrun = renderToStaticMarkup(await Page());
  expect(unrun).toContain('기술 분석 · 아직 배치가 실행되지 않았습니다');
  expect(unrun).not.toContain('불러오지 못했습니다');
  mockData('', true);
  expect(renderToStaticMarkup(await Page())).not.toContain('아직 배치가 실행되지 않았습니다');
});

it('오래된 목록마다 기준 시각과 오래됨 경고를 표시하고 최신이면 표시하지 않는다', async () => {
  mockData();
  const now = vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2027-01-06T17:00:00+09:00'));
  const html = renderToStaticMarkup(await Page());
  const alerts = html.match(/<div role="alert".*?<\/div>/)![0].match(/<p>.*?<\/p>/g)!;
  expect(alerts).toHaveLength(2);
  expect(alerts[0]).toMatch(/AI 분석 · 오래된 데이터 · 마지막 갱신 .*28.* 14:30 KST/);
  expect(alerts[1]).toMatch(/기술 분석 · 오래된 데이터 · 마지막 갱신 .*28.* 16:45 KST/);

  now.mockReturnValue(Date.parse('2026-12-28T17:00:00+09:00'));
  expect(renderToStaticMarkup(await Page())).not.toMatch(/오래된 데이터|role="alert"/);
});
