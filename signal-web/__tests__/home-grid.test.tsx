// @vitest-environment jsdom
import { createRoot } from 'react-dom/client';
import { flushSync } from 'react-dom';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, expect, it, vi } from 'vitest';
import Page from '@/app/page';
import CandidatesPage from '@/app/candidates/page';
import example from './fixtures/judge-screen.json';

const push = vi.fn();
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }) }));
vi.mock('@/lib/adapt', () => ({ HOLDING_GUIDE_ENABLED: false, adaptSignal: (signal: unknown) => signal }));

function stock(code: string, score: number | null) {
  return { ...example.stocks[0], code, name: code, score, exclusions: [], matched: [],
    core_parts: { R1: [{ label: '거래량', ok: false }] } };
}

const picks = Array.from({ length: 11 }, (_, i) => ({
  code: 'ab' + (i + 1), name: '추천종목' + (i + 1), rank: i + 1,
  reason: '거래량 증가', price: 12000, pct_change: 2, stage: '상승', score: 82, entry: 11900, stop: null, target: 13800,
})).reverse();

function mockData(failure = '', empty = false, noSignals = false, aiScore: number | null = 82) {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const key = url.split('/').pop();
    if (failure === key) throw new Error('조회 실패');
    if (key === 'signals') return Response.json({
      signals: noSignals ? [] : [{ ticker: 'Ab1', name: '신호주식', signalComponents: [],strategyId: 'R1', strategyLabel: '전략', timeframe: '1d' }],
      scan_freshness_warning: failure === 'stale', market_indices: {},
    });
    if (key === 'muse-results') return Response.json({ latest: empty ? null : { generated_at: '2026-12-28T14:30:00+09:00', picks: picks.map(p => p.rank === 1 ? { ...p, score: aiScore } : p) } });
    if (failure === 'unrun') return Response.json({ status: 'empty', generated_at: null, stocks: [] });
    return Response.json({ ...example, stocks: [
      stock('미달', 69.9), stock('미산정', null),
      ...empty ? [] : [{ ...stock('aB1', 70), name: '종목1', exclusions: ['거래량'] }, { ...stock('고득점', 91), exclusions: failure === 'excluded' ? ['거래량'] : [] }],
    ] });
  }));
}
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

it('세 출처를 한 그리드에 합치고 최신 추천 상위 10개와 70점 이상만 표시한다', async () => {
  mockData('excluded');
  const html = renderToStaticMarkup(await Page());
  const rows = html.split('class="ticker-card"').slice(1);
  expect(rows).toHaveLength(11);
  expect(rows[0]).toMatch(/>전략 신호<.*>AI 추천<.*>점수 70점 이상<.*신호주식/);
  expect(rows[1]).toMatch(/추천종목2.*12,000<.*[+]2.00%.*11,900.*손절.*—.*13,800.*82.*상승/);
  expect(rows[9]).toContain('추천종목10');
  expect(rows[10]).toMatch(/제외 사유 있음.*고득점.*91/);
  expect(html).not.toMatch(/추천종목11|미달|미산정|<h2>AI 추천|스크리너 점수 70점 이상|단계별 관찰 후보|신호 임박/);
});

it('신호가 없어도 AI와 스크리너를 병합하고 세 출처가 모두 비면 후보 링크를 표시한다', async () => {
  mockData('', false, true);
  const html = renderToStaticMarkup(await Page());
  expect(html).toMatch(/>AI 추천<.*>점수 70점 이상<.*추천종목1.*고득점/);
  expect(html).not.toContain('현재 전략 신호가 없습니다');
  mockData('', true, true);
  expect(renderToStaticMarkup(await Page())).toMatch(/현재 전략 신호가 없습니다.*후보 탭으로 이동/);
});

it('출처별로 이동하고 자산, 전략, 시간축 필터를 각각 적용하면 신호만 남긴다', async () => {
  mockData();
  vi.stubGlobal('IntersectionObserver', class { observe() {} disconnect() {} });
  const host = document.createElement('div');
  const root = createRoot(host);
  const page = await Page();
  const rows = () => host.querySelectorAll<HTMLElement>('.ticker-card');
  const click = (label: string) => flushSync(() =>
    [...host.querySelectorAll('button')].find(b => b.textContent === label)!.click());
  try {
    flushSync(() => root.render(page));
    expect(new Set([...rows()].map(row => row.parentElement?.parentElement)).size).toBe(1);
    for (const i of [0, 1, 10]) rows()[i].click();
    expect(push.mock.calls).toEqual([['/signals/Ab1'], ['/judge'], ['/screen']]);
    click('가격');
    expect(rows()).toHaveLength(11);
    expect(rows()[10].textContent).toContain('신호주식');
    for (const [index, label] of ['주식', '전략', '일봉'].entries()) {
      click(label);
      expect(rows()).toHaveLength(1);
      expect(rows()[0].textContent).toMatch(/AI 추천.*점수 70점 이상.*제외 사유 있음.*신호주식/);
      flushSync(() => [...host.querySelectorAll('button')].filter(b => b.textContent === '전체')[index].click());
      expect(rows()).toHaveLength(11);
    }
  } finally {
    root.unmount();
  }
});

it.each(['signals', 'stale'])('전략 신호 오류나 지연에도 다른 목록을 표시한다 (%s)', async failure => {
  mockData(failure);
  const html = renderToStaticMarkup(await Page());
  expect(html).toContain('href="/" aria-current="page"');
  expect(html).toContain(failure === 'signals' ? '전략 신호를 불러오지 못했습니다' : '데이터 갱신 중');
  expect(html).toContain('추천종목1');
  expect(html).toContain('고득점');
  expect(html).not.toContain('>전략 신호</span>');
});

it('스크리너 조회 실패 시 신호와 AI 추천을 유지한다', async () => {
  mockData('judge-screen');
  const html = renderToStaticMarkup(await Page());
  expect(html).toContain('스크리너를 불러오지 못했습니다');
  expect(html).toContain('신호주식');
  expect(html).toContain('추천종목2');
});

it('AI 조회 실패 시에도 스크리너를 표시한다', async () => {
  mockData('muse-results');
  const html = renderToStaticMarkup(await Page());
  expect(html).toContain('AI 추천을 불러오지 못했습니다');
  expect(html).toContain('고득점');
});

it('후보 메뉴를 활성화하고 요약과 확정 종목을 제외한 목록을 표시한다', async () => {
  mockData();
  const html = renderToStaticMarkup(await CandidatesPage());
  expect(html).toMatch(/href="\/candidates" aria-current="page"[^>]*>후보</);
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
  const html = renderToStaticMarkup(await Page());
  expect(html).toContain('아직 배치가 실행되지 않았습니다');
  expect(html).not.toContain('70점 이상 종목 없음');
});

it('각 목록에 기준 시각과 오래됨 경고를 표시한다', async () => {
  mockData();
  vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2027-01-06T17:00:00+09:00'));
  const html = renderToStaticMarkup(await Page());

  expect(html).toMatch(/14:30:00 KST.*오래된 데이터/);
  expect(html).toMatch(/16:45:00 KST.*오래된 데이터/);
});

it('스크리너 목표가에만 추정 표시를 붙이고 두 출처의 현재가에서 원을 생략한다', async () => {
  mockData();
  const rows = renderToStaticMarkup(await Page()).split('class="ticker-card"').slice(1);
  expect(rows[10]).toContain('10,600 (추정)');
  expect(rows[1]).not.toContain('(추정)');
  expect(rows[1]).toContain('>12,000<');
  expect(rows[10]).toContain('>10,000<');
});

it.each([null, 42, 82])('중복 카드에서 AI 점수 %s보다 스크리너 점수를 우선한다', async score => {
  mockData('', false, true, score);
  const row = renderToStaticMarkup(await Page()).split('class="ticker-card"')[1];
  expect(row).toMatch(/점수 70점 이상.*추천종목1.*>70</);
});

it('최신 데이터도 그리드 위에 두 기준 시각을 경고 없이 표시한다', async () => {
  mockData();
  vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-12-28T17:00:00+09:00'));
  const header = renderToStaticMarkup(await Page()).split('class="ticker-card"')[0];
  expect(header).toMatch(/AI 추천 기준 .*14:30:00 KST.*스크리너 기준 .*16:45:00 KST/);
  expect(header).not.toContain('오래된 데이터');
});
