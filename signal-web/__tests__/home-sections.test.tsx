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
    const key = url.split('/').pop();
    if (failure === key) throw new Error('조회 실패');
    if (key === 'signals') return Response.json({
      signals: [{ ticker: 'Ab1', name: '신호주식', signalComponents: [],strategyId: 'R1', strategyLabel: '전략', timeframe: '1d' }],
      scan_freshness_warning: failure === 'stale', market_indices: {},
    });
    if (key === 'muse-results') return Response.json({ latest: empty ? null : { generated_at: '2026-12-28T14:30:00+09:00', picks } });
    if (failure === 'unrun') return Response.json({ status: 'empty', generated_at: null, stocks: [] });
    return Response.json({ ...example, stocks: [
      stock('미달', 69.9), stock('미산정', null),
      ...empty ? [] : [{ ...stock('aB1', 70), name: '종목1' }, { ...stock('고득점', 91), exclusions: failure === 'excluded' ? ['거래량'] : [] }],
    ] });
  }));
}
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

it('홈에 순위순 추천 10개와 70점 이상만 점수순으로 표시하고 출처를 교차 표시한다', async () => {
  mockData('excluded');
  const page = await Page();
  const html = renderToStaticMarkup(page.props.children);
  const [ai, screen] = html.split('aria-label="스크리너 점수 70점 이상"');
  expect(ai).toContain('href="/judge"');
  expect(ai).toContain('1위 추천종목1');
  expect(ai.indexOf('1위 추천종목1')).toBeLessThan(ai.indexOf('10위 추천종목10'));
  expect(ai).not.toContain('추천종목11');
  expect(ai).toContain('거래량 증가');
  expect(ai).toContain('12,000원');
  expect(ai).toContain('+2.00%');
  const aiRows = ai.match(/<li>.*?<\/li>/g)!;
  expect(aiRows).toHaveLength(10);
  expect(aiRows[0]).toMatch(/1위 추천종목1<.*>전략 신호<.*>70점\+</);
  expect(aiRows.slice(1).join('')).not.toMatch(/전략 신호|70점\+/);
  expect(screen).toContain('href="/screen"');
  expect(screen).toMatch(/고득점 · 91점.*종목1 · 70점/);
  expect(screen).not.toMatch(/미달|미산정/);
  const rows = screen.match(/<li>.*?<\/li>/g)!;
  expect(rows).toHaveLength(2);
  expect(rows[0]).toContain('제외 사유 있음');
  expect(rows[0]).not.toMatch(/전략 신호|AI 추천/);
  expect(rows[1]).toMatch(/종목1 · 70점.*>전략 신호<.*>AI 추천</);
  expect(rows[1]).not.toContain('제외 사유 있음');
  expect(html.match(/>전략 신호<\/span>/g)).toHaveLength(2);
  expect(html).not.toMatch(/전체 신호 현황|단계별 관찰 후보/);
});

it('상단 지표, 필터, 신호 카드 순서를 유지하고 그 아래에 새 섹션을 표시하며 후보 단계는 없다', async () => {
  mockData();
  const html = renderToStaticMarkup(await Page());
  const order = ['class="topnav"', '>추천순<', 'class="ticker-card"', '<h2>AI 추천</h2>', '<h2>스크리너 점수 70점 이상</h2>', '<footer']
    .map(text => html.indexOf(text));
  expect(order).not.toContain(-1);
  expect(order).toEqual([...order].sort((a, b) => a - b));
  // 필터와 카드 사이에는 제목을 넣지 않는다.
  expect(html.slice(order[1], order[2])).not.toContain('<h2');
  expect(html).not.toMatch(/전체 신호 현황|단계별 관찰 후보|신호 임박|준비 후보|일반 관심 종목|핵심조합 충족/);
});

it.each(['signals', 'stale'])('전략 신호 오류나 지연에도 다른 목록을 표시한다 (%s)', async failure => {
  mockData(failure);
  const html = renderToStaticMarkup(await Page());
  expect(html).toContain(failure === 'signals' ? '전략 신호를 불러오지 못했습니다' : '데이터 갱신 중');
  expect(html).toContain('추천종목1');
  expect(html).toContain('고득점');
  expect(html).not.toContain('>전략 신호</span>');
});

it('AI 조회 실패 시에도 스크리너를 표시한다', async () => {
  mockData('muse-results');
  const html = renderToStaticMarkup((await Page()).props.children);
  expect(html).toContain('AI 추천을 불러오지 못했습니다');
  expect(html).toContain('고득점');
});

it('빈 추천과 점수 미달을 조회 실패와 구분한다', async () => {
  mockData('', true);
  const html = renderToStaticMarkup((await Page()).props.children);
  expect(html).toContain('AI 추천 종목 없음');
  expect(html).toContain('70점 이상 종목 없음');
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
  const html = renderToStaticMarkup((await Page()).props.children);
  expect(html).toContain('아직 배치가 실행되지 않았습니다');
  expect(html).not.toContain('70점 이상 종목 없음');
});

it('각 목록에 기준 시각과 오래됨 경고를 표시한다', async () => {
  mockData();
  vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2027-01-06T17:00:00+09:00'));
  const html = renderToStaticMarkup((await Page()).props.children);
  const [ai, screen] = html.split('</section>');
  expect(ai).toMatch(/14:30:00 KST.*오래된 데이터/);
  expect(screen).toMatch(/16:45:00 KST.*오래된 데이터/);
});
