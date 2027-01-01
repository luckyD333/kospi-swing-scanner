// @vitest-environment jsdom
import { createRoot } from 'react-dom/client';
import { flushSync } from 'react-dom';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, expect, it, vi } from 'vitest';
import Page from '@/app/page';
import CandidatesPage from '@/app/candidates/page';
import CatalogClient from '@/components/CatalogClient';
import TickerCard from '@/components/TickerCard';
import type { CardProps } from '@/lib/adapt';
import { cardsForSource, compareCards, homeMuse, homeScreen, mergeCards, type Source } from '@/lib/home-grid';
import type { JudgeScreenResponse } from '@/types/judge-screen';
import type { MuseResultsResponse } from '@/types/muse-results';
import example from './fixtures/judge-screen.json';

vi.mock('next/navigation', () => ({ useRouter: () => ({}) }));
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
    const key = new URL(url).pathname.split('/').pop();
    if (failure === key) throw new Error('조회 실패');
    if (key === 'signals') return Response.json({
      signals: noSignals ? [] : [{ ticker: 'Ab1', name: '신호주식', productType: 'STOCK', signalComponents: [], strategyId: 'R1', strategyLabel: '전략', timeframe: '1d' }],
      scan_freshness_warning: failure === 'stale', market_indices: {},
    });
    if (key === 'muse-results') return Response.json({ latest: empty ? null : { generated_at: '2026-12-28T14:30:00+09:00', picks: picks.map(p => p.rank === 1 ? { ...p, score: aiScore } : p) } });
    if (failure === 'unrun') return Response.json({ status: 'empty', generated_at: null, stocks: [] });
    return Response.json({ ...example, stocks: [
      stock('미달', 59.9), stock('미산정', null),
      ...empty ? [] : [{ ...stock('aB1', 60), name: '종목1', exclusions: ['거래량'] }, { ...stock('고득점', 91), exclusions: failure === 'excluded' ? ['거래량'] : [] }],
    ] });
  }));
}
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

it('세 출처를 한 그리드에 합치고 최신 추천 상위 10개와 60점 이상만 표시한다', async () => {
  mockData('excluded');
  const html = renderToStaticMarkup(await Page());
  const rows = html.split('class="ticker-card"').slice(1);
  expect(rows).toHaveLength(11);
  expect(rows[0]).toMatch(/>전략 신호<.*>AI 분석<.*>기술 분석<.*신호주식/);
  expect(rows[1]).toMatch(/추천종목2.*12,000<.*[+]2.00%.*82.*상승/);
  expect(rows[9]).toContain('추천종목10');
  expect(rows[10]).toMatch(/제외 사유 있음.*고득점.*91/);
  expect(html).not.toMatch(/추천종목11|미달|미산정|<h2>AI 분석|기술 분석 점수 60점 이상|단계별 관찰 후보|신호 임박/);
});

it('신호가 없어도 AI와 스크리너를 병합하고 세 출처가 모두 비면 후보 링크를 표시한다', async () => {
  mockData('', false, true);
  const html = renderToStaticMarkup(await Page());
  expect(html).toMatch(/>AI 분석<.*>기술 분석<.*추천종목1.*고득점/);
  expect(html).not.toContain('현재 전략 신호가 없습니다');
  mockData('', true, true);
  expect(renderToStaticMarkup(await Page())).toMatch(/현재 전략 신호가 없습니다.*신호 대기 종목 보기/);
});

it('모든 카드는 출처와 무관하게 상세로 이동하고, 중복 선정 종목은 해당하는 모든 출처 필터에 나온다', async () => {
  mockData();
  vi.stubGlobal('IntersectionObserver', class { observe() {} disconnect() {} });
  const host = document.createElement('div');
  const root = createRoot(host);
  const page = await Page();
  const rows = () => [...host.querySelectorAll<HTMLElement>('.ticker-card')];
  const select = (label: string) => host.querySelector<HTMLSelectElement>(`select[aria-label="${label}"]`)!;
  const choose = (label: string, value: string) => {
    select(label).value = value;
    flushSync(() => { select(label).dispatchEvent(new Event('change', { bubbles: true })); });
  };
  try {
    flushSync(() => root.render(page));
    expect(new Set(rows().map(row => row.parentElement)).size).toBe(1);
    expect([0, 1, 10].map(i => rows()[i].querySelector('a')!.getAttribute('href')))
      .toEqual(['/signals/Ab1', '/signals/ab2', '/signals/' + encodeURIComponent('고득점')]);
    choose('정렬', 'price');
    expect(rows()).toHaveLength(11);
    expect(rows()[10].textContent).toContain('신호주식');

    for (const [source, count] of [['전략 신호', 1], ['AI 추천', 10], ['스크리너', 2]] as const) {
      choose('출처', source);
      expect(rows()).toHaveLength(count);
      expect(host.textContent).toContain('신호주식');
      expect(select('출처').value).toBe(source);
    }
    choose('출처', 'ALL');
    expect(rows()).toHaveLength(11);

    // 주식 전용 출처를 모두 포함한다.
    choose('자산', '주식');
    expect(rows().map(row => row.textContent)).toContainEqual(expect.stringMatching(/AI 분석.*기술 분석.*제외 사유 있음.*신호주식/));
    expect(rows()).toHaveLength(11);
    expect([...select('자산').options].map(o => [o.text, o.disabled]))
      .toEqual([['모든 자산', false], ['주식', false], ['ETF', true]]);
  } finally {
    root.unmount();
  }
});

it('데이터가 없는 출처와 자산은 남겨 두되 고를 수 없고, 기본값은 서로 다른 문구로 표시한다', async () => {
  mockData('muse-results', false, true);
  const host = document.createElement('div');
  host.innerHTML = renderToStaticMarkup(await Page());
  const options = [...host.querySelectorAll('select')].map(s => [...s.options].map(o => [o.text, o.disabled]));
  expect(options[0]).toEqual([['전체 출처', false], ['전략 신호', true], ['AI 분석', true], ['기술 분석', false]]);
  expect(options[1]).toEqual([['모든 자산', false], ['주식', false], ['ETF', true]]);
  expect([...host.querySelectorAll('select')].map(s => s.selectedOptions[0].text))
    .toEqual(['전체 출처', '모든 자산', '추천순']);
});

it.each(['signals', 'stale'])('전략 신호 오류나 지연에도 다른 목록을 표시한다 (%s)', async failure => {
  mockData(failure);
  const html = renderToStaticMarkup(await Page());
  expect(html).toMatch(/<a href="\/"[^>]*>SIG-BORA<\/a>/);
  expect(html).not.toContain('aria-current="page"');
  expect(html).toContain(failure === 'signals' ? '전략 신호를 불러오지 못했습니다' : '데이터 갱신 중');
  expect(html).toContain('추천종목1');
  expect(html).toContain('고득점');
  expect(html).not.toContain('>전략 신호</span>');
});

it('스크리너 조회 실패 시 신호와 AI 추천을 유지한다', async () => {
  mockData('judge-screen');
  const html = renderToStaticMarkup(await Page());
  expect(html).toContain('기술 분석을 불러오지 못했습니다');
  expect(html).toContain('신호주식');
  expect(html).toContain('추천종목2');
});

it('AI 조회 실패 시에도 스크리너를 표시한다', async () => {
  mockData('muse-results');
  const html = renderToStaticMarkup(await Page());
  expect(html).toContain('AI 분석을 불러오지 못했습니다');
  expect(html).toContain('고득점');
});

it('후보 메뉴를 활성화하고 요약과 확정 종목을 제외한 목록을 표시한다', async () => {
  mockData();
  const html = renderToStaticMarkup(await CandidatesPage());
  expect(html).toMatch(/href="\/candidates" aria-current="page"[^>]*>신호 대기</);
  expect(html).toContain('전체 확정 1');
  expect(html).toContain('기술 분석에서 조건으로 찾기');
  expect(html).toContain('신호 임박');
  expect(html).toContain('고득점');
  expect(html).not.toContain('종목1');
  expect(html).toContain('href="/signals/' + encodeURIComponent('고득점'));
});

it.each(['signals', 'judge-screen', 'stale'])('후보 조회 실패 또는 스캔 지연 시 안내만 표시한다 (%s)', async failure => {
  mockData(failure);
  const html = renderToStaticMarkup(await CandidatesPage());
  expect(html).toContain('후보를 불러오지 못했습니다');
  expect(html).toMatch(/<h1[^>]*>신호 대기<\/h1>/);
  expect(html).toContain('아직 매수 신호가 아닌 종목입니다.');
  expect(html).not.toMatch(/단계별 관찰 후보|<table/);
});

it('판정 배치 미실행을 점수 미달과 구분한다', async () => {
  mockData('unrun');
  const html = renderToStaticMarkup(await Page());
  expect(html).toContain('아직 배치가 실행되지 않았습니다');
  expect(html).not.toContain('60점 이상 종목 없음');
});

it('오래된 목록에는 마지막 갱신 시각과 경고를 표시한다', async () => {
  mockData();
  vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2027-01-06T17:00:00+09:00'));
  const html = renderToStaticMarkup(await Page());

  expect(html).toMatch(/role="alert".*AI 분석 · 오래된 데이터 · 마지막 갱신 .*14:30 KST/);
  expect(html).toMatch(/기술 분석 · 오래된 데이터 · 마지막 갱신 .*16:45 KST/);
});

it('전략 신호, AI 추천, 스크리너 카드는 같은 항목을 같은 순서로 표시하고 출처가 아니라 종목의 최종 가격을 쓴다', () => {
  const signal = {
    ticker: 'S', name: '신호', entry: 125000, stop: 119000, target1: 140000, signalStrength: 61.24, signalStatus: 'VALID',
    signalComponents: [{ key: 'rsi', label: 'RSI 과매도', status: 'ok', value: null }], strategyId: 'strategy_one_d_v2',
    strategyLabel: '과매도 반등', timeframe: '1D', rsi: 50, confirmationLevel: 'STRONG',
  } as unknown as CardProps;
  const cards = mergeCards([signal],
    homeMuse({ latest: { generated_at: '2026-12-28T14:30:00+09:00', picks: [picks[10]] } } as unknown as MuseResultsResponse),
    homeScreen({ ...example, stocks: [stock('Z', 90)] } as unknown as JudgeScreenResponse),
    { S: { code: 'S', status: 'valid', confidence: 70, price_confidence: null, price_source: 'final', entry: 124000, stop: 118000, target: 139000, judged_at: null, expires_at: null } });
  const host = document.createElement('div');
  const rows = cards.map((card, i) => {
    host.innerHTML = renderToStaticMarkup(<TickerCard card={card} index={i} />);
    // 이름표, 값, 설명 순서로 그린다
    return [...host.querySelectorAll('.ticker-card > :last-child > div > div')].map(m => [...m.children].map(c => c.textContent));
  });
  expect(rows).toHaveLength(3);
  for (const row of rows) {
    expect(row.map(([label]) => label)).toEqual(['진입가', '손절가', '목표가', '신뢰도', '점수', '상태', '근거']);
  }
  expect(rows.map(row => row.slice(0, 3).map(([, value]) => value))).toEqual([
    ['124,000', '118,000', '139,000'], ['—', '—', '—'], ['—', '—', '—'],
  ]);
  expect(rows.map(row => row[4][1])).toEqual(['61.2', '82.0', '90.0']);
  expect(rows[1][6][1]).toBe('추천 순위 1위');
});

it('차단된 계획을 제외하고 허용 및 이전 계획을 유지한다', () => {
  const plan = { ...example.stocks[0].plan, block_reasons: [] };
  const screen = homeScreen({ ...example, stocks: [
    { ...stock('차단', 90), exclusions: ['악재 공시'], plan: { ...plan, trade_allowed: false } }, { ...stock('허용', 80), plan: { ...plan, trade_allowed: true } },
    stock('이전', 75),
  ] } as unknown as JudgeScreenResponse);
  const rows = renderToStaticMarkup(<CatalogClient cards={[]} screen={screen} marketIndices={{}} generatedAtDisplay="" />)
    .split('class="ticker-card"').slice(1);
  expect(rows).toHaveLength(2);
  expect(rows.join('')).not.toContain('차단');
  const muse = homeMuse({ latest: { picks: [{ ...picks[10], code: '차단' }] } } as unknown as MuseResultsResponse);
  const merged = mergeCards([], muse, screen);
  expect(merged.find(c => c.ticker === '차단')?.sources).toEqual(['AI 추천']);
  expect(cardsForSource(merged, 'AI 추천')[0].excluded).toBe(true);
  const strategy = mergeCards([{ ticker: '차단' } as CardProps], null, screen);
  expect(strategy[0]).toMatchObject({ sources: ['전략 신호'], excluded: true });
  expect(cardsForSource(merged, '스크리너').map(c => c.ticker)).toEqual(['허용', '이전']);
});

it.each([null, 42, 82])('중복 카드는 AI 점수 %s에 스크리너 점수를 섞지 않고 하단 문구를 생략한다', async score => {
  mockData('', false, true, score);
  const row = renderToStaticMarkup(await Page()).split('class="ticker-card"')[1];
  expect(row).toMatch(new RegExp(`기술 분석.*추천종목1.*12,000.*>${score?.toFixed(1) ?? '—'}<.*상승`));
  expect(row).not.toContain('표시 기준');
  expect(row).not.toContain('>70.0<');
});

it('출처 필터를 고르면 중복 종목도 그 출처의 가격, 점수, 단계만 표시한다', () => {
  const pick = { ...picks[10], code: 'X', name: '중복', price: 200, score: 80, stage: 'AI단계', rank: 2 };
  const first = { ...pick, code: 'Y', name: '일위', rank: 1 };
  const item = { ...stock('x', 75), price: 300, stage_name: '스크리너단계' };
  const signal = { ticker: 'X', name: '전략이름', priceDisplay: '100', productType: 'STOCK',
    generatedAtDisplay: '16:40 KST', signalStrength: 50 } as CardProps;
  const merged = mergeCards([signal],
    homeMuse({ latest: { generated_at: '2026-12-28T14:30:00+09:00', picks: [pick, first] } } as unknown as MuseResultsResponse),
    homeScreen({ ...example, stocks: [item, { ...stock('Z', 90) }] } as unknown as JudgeScreenResponse));
  const find = (source: 'ALL' | Source) => cardsForSource(merged, source).find(c => c.ticker.toUpperCase() === 'X');
  expect(find('ALL')).toMatchObject({ source: '전략 신호', sourceTime: '16:40 KST', priceDisplay: '100' });
  expect(find('AI 추천')).toMatchObject({ source: 'AI 추천', priceDisplay: '200', score: 80, stage: 'AI단계', signalStrength: null });
  expect(find('스크리너')).toMatchObject({ source: '스크리너', priceDisplay: '300', score: 75, stage: '스크리너단계', signalStrength: null });
  // 종목 분류는 출처가 달라도 같아서 자산 필터가 일관되게 동작한다.
  expect(find('스크리너')).toMatchObject({ name: '전략이름', productType: 'STOCK', sources: ['전략 신호', 'AI 추천', '스크리너'] });

  const order = (source: Source) => cardsForSource(merged, source).sort(compareCards('composite')).map(c => c.ticker);
  expect(order('AI 추천')).toEqual(['Y', 'X']);
  expect(order('스크리너')).toEqual(['Z', 'x']);
});

it('다른 필터와 함께 쓰면 결과가 없는 선택지와 값이 모두 없는 정렬은 고를 수 없다', async () => {
  mockData();
  vi.stubGlobal('IntersectionObserver', class { observe() {} disconnect() {} });
  const host = document.createElement('div');
  const root = createRoot(host);
  const page = await Page();
  const select = (label: string) => host.querySelector<HTMLSelectElement>(`select[aria-label="${label}"]`)!;
  const disabled = (label: string) => [...select(label).options].filter(o => o.disabled).map(o => o.text);
  const choose = (label: string, value: string) => {
    select(label).value = value;
    flushSync(() => { select(label).dispatchEvent(new Event('change', { bubbles: true })); });
  };
  try {
    flushSync(() => root.render(page));
    expect(disabled('출처')).toEqual([]);
    expect(disabled('정렬')).toEqual(['신뢰도', '신호 강도', '잠재력 점수', '기회 점수']);
    choose('정렬', 'price');
    // 이 신호에는 현재가가 없어 가격 정렬도 의미가 없다. 필터를 풀면 고른 정렬로 돌아간다.
    choose('출처', '전략 신호');
    expect(disabled('정렬')).toContain('가격');
    expect(select('정렬').value).toBe('composite');
    choose('출처', 'ALL');
    expect(select('정렬').value).toBe('price');
  } finally {
    root.unmount();
  }
});

it('자산 필터를 고르면 그 자산이 없는 출처를, 출처를 고르면 그 출처에 없는 자산을 막는다', () => {
  vi.stubGlobal('IntersectionObserver', class { observe() {} disconnect() {} });
  const signal = { ticker: 'E', name: '지수', productType: 'ETF', signalComponents: [], strategyId: 'R1',
    strategyLabel: '전략', timeframe: '1d' } as unknown as CardProps;
  const muse = homeMuse({ latest: { generated_at: '2026-12-28T14:30:00+09:00', picks } } as unknown as MuseResultsResponse);
  const host = document.createElement('div');
  const root = createRoot(host);
  const select = (label: string) => host.querySelector<HTMLSelectElement>(`select[aria-label="${label}"]`)!;
  const disabled = (label: string) => [...select(label).options].filter(o => o.disabled).map(o => o.text);
  const choose = (label: string, value: string) => {
    select(label).value = value;
    flushSync(() => { select(label).dispatchEvent(new Event('change', { bubbles: true })); });
  };
  try {
    flushSync(() => root.render(<CatalogClient cards={[signal]} muse={muse} marketIndices={{}} generatedAtDisplay="" />));
    expect(disabled('출처')).toEqual(['기술 분석']);
    expect(disabled('자산')).toEqual([]);
    choose('자산', 'ETF');
    expect(disabled('출처')).toEqual(['AI 분석', '기술 분석']);
    choose('자산', 'ALL');
    choose('출처', 'AI 추천');
    expect(disabled('자산')).toEqual(['ETF']);
  } finally {
    root.unmount();
  }
});

it('카드가 많아도 외부 사진을 넣지 않고 외부 링크 이름에 종목명을 붙인다', () => {
  const screen = homeScreen({ ...example, stocks: Array.from({ length: 20 }, (_, i) => stock('종목' + i, 90)) } as unknown as JudgeScreenResponse);
  const html = renderToStaticMarkup(<CatalogClient cards={[]} screen={screen} marketIndices={{}} generatedAtDisplay="" />);
  expect(html.match(/class="ticker-card"/g)).toHaveLength(20);
  expect(html).not.toMatch(/<img|picsum/);
  expect(html).toContain('aria-label="종목0 네이버 금융에서 보기"');
  expect(html).toContain('aria-label="종목0 트레이딩뷰 차트 열기"');
});

it('최신 데이터에는 기준 시각과 경고를 표시하지 않는다', async () => {
  mockData();
  vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-12-28T17:00:00+09:00'));
  const header = renderToStaticMarkup(await Page()).split('class="ticker-card"')[0];
  expect(header).not.toMatch(/KST|기준|오래된 데이터|role="alert"/);
});
