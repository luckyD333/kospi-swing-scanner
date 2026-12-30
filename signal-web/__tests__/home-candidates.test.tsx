import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it, vi } from 'vitest';
import HomeCandidates, { HomeSummary } from '@/components/HomeCandidates';
import { confirmedTickers } from '@/lib/catalog';
import type { CardProps } from '@/lib/adapt';
import { readHomeCandidates, homeCandidates } from '@/lib/home-candidates';
import type { ScreenData, ScreenStock } from '@/types/judge-screen';
import example from './fixtures/judge-screen.json';

const data = example as ScreenData;
const parts = (...values: (boolean | null)[]) =>
  values.map((ok, i) => ({ label: ['거래량 1.5배↑', '돌파', '반전'][i], ok }));
function stock(code: string, changes: Partial<ScreenStock> = {}): ScreenStock {
  return { ...data.stocks[0], matched: [], exclusions: [], code, name: code,
    core_parts: { R1: parts(false) }, ...changes };
}
const select = (stocks: ScreenStock[], codes: string[] = []) =>
  homeCandidates({ ...data, stocks }, codes);

it('확인 불가 조합은 건너뛰고 최소 부족 수와 고정 순서로 한 번만 배치한다', () => {
  const result = select([
    stock('a', { core_parts: { R4: parts(false), R3: parts(false), R5: parts(false, true), R1: parts(false, false) } }),
    stock('b', { core_parts: { R1: parts(false, null), R3: parts(false, false, true) } }),
    stock('c', { core_parts: { R1: parts(null, false) } }),
  ]);
  expect(result.imminent.map(c => c.combination?.id)).toEqual(['R5']);
  expect(result.imminent[0].remaining).toEqual(['거래량 1.5배↑']);
  expect(result.preparing.map(c => c.remaining)).toEqual([['거래량 1.5배↑', '돌파']]);
  expect(result.interest).toEqual([]);
});

it('제외 종목과 확정 종목은 일반 관심에도 포함하지 않는다', () => {
  const result = select([
    stock('a', { exclusions: ['제외'] }), stock('b', { matched: ['R4'] }),
    stock('c'), stock('d', { core_parts: { R1: parts(false), R5: parts(true) } }),
  ], ['c']);
  expect(result).toMatchObject({ imminent: [], preparing: [], interest: [], counts: { confirmed: 1 } });
});

it('점수 내림차순, 동점 이름순, null 마지막', () => {
  expect(select([stock('가', { score: null }), stock('다', { score: 0 }),
    stock('나', { score: 0 }), stock('라', { score: 80 })]).imminent.map(c => c.stock.name))
    .toEqual(['라', '나', '다', '가']);
});

it('각 단계 5개 제한 전 전체 건수와 분석 성공 수, 고유 확정 수를 집계한다', () => {
  const result = select(Array.from({ length: 13 }, (_, i) => stock(String(i), {
    score: i, core_parts: { R1: i < 6 ? parts(false) : parts(false, false, true) },
  })), ['x', 'x']);
  expect(result.counts).toEqual({ analyzed: 13, confirmed: 1, met: 0, imminent: 6, preparing: 7, interest: 0 });
  expect(result.imminent.map(c => c.stock.score)).toEqual([5, 4, 3, 2, 1]);
  expect(result.preparing).toHaveLength(5);
});

it('구 배치와 3개 부족 종목은 단계 후보가 없을 때만 일반 관심으로 표시한다', () => {
  const result = select(Array.from({ length: 6 }, (_, i) => stock(String(i), {
    score: i, core_parts: i === 5 ? { R1: parts(false, false, false) } : undefined, verdict: '관망',
  })));
  expect(result.interest.map(c => c.stock.score)).toEqual([5, 4, 3, 2, 1]);
  const html = renderToStaticMarkup(<HomeCandidates data={result} />);
  expect(html).toContain('일반 관심 종목 · 매매 신호 아님');
  expect(html).toContain('관망');
  expect(html).not.toContain('남은 조건');
  expect(html).not.toContain('신호에 근접한');
});

it('확정 0건 안내와 표 머리글, 조합명, 남은 조건을 표시한다', () => {
  const html = renderToStaticMarkup(<HomeCandidates data={select([stock('가', { score: 75 })])} />);
  expect(html).toContain('아래에서 신호에 근접한 종목을 확인하세요.');
  expect([...html.matchAll(/<th[^>]*>([^<]+)<\/th>/g)].map(m => m[1]))
    .toEqual(['종목', '현재가', '등락률', 'AI 매매 신뢰도', '점수', '단계', '판정', '남은 조건', '핵심조합']);
  for (const text of ['75', '매집', '분할매수', '저점 급락 반전', '거래량 1.5배↑']) expect(html).toContain(text);
});

it('단계마다 표 하나로 나누고 점수순으로 놓아 상세로 연결한다', () => {
  const html = renderToStaticMarkup(<HomeCandidates data={select([
    stock('준비', { score: 99, core_parts: { R1: parts(false, false, true) } }),
    stock('임박낮음', { score: 10 }), stock('임박높음', { score: 50 }),
    stock('충족', { score: 1, matched: ['R1'] }),
  ])} />);
  expect([...html.matchAll(/<table[^>]*aria-label="([^"]+)"/g)].map(m => m[1])).toEqual(['핵심조합 충족', '신호 임박', '준비 후보']);
  expect([...html.matchAll(/href="\/signals\/([^"]+)"/g)].map(m => decodeURIComponent(m[1])))
    .toEqual(['충족', '임박높음', '임박낮음', '준비']);
  expect(html.match(/신호 임박/g)).toHaveLength(2); // 제목과 표 이름에만 나온다
  expect(html).toContain('2종목 중 점수순 2종목');
});

it('좁은 화면에서 배치를 바꿔도 표로 읽히도록 역할을 적는다', () => {
  const html = renderToStaticMarkup(<HomeCandidates data={select([stock('가')])} />);
  for (const [tag, role] of [['table', 'table'], ['thead', 'rowgroup'], ['tbody', 'rowgroup'],
    ['tr', 'row'], ['th', 'columnheader'], ['td', 'cell']]) {
    const tags = html.match(new RegExp('<' + tag + '[ >][^>]*>?', 'g'))!;
    expect(tags.filter(t => !t.includes(`role="${role}"`))).toEqual([]);
  }
});

it('현황 요약에서 0건인 단계를 뺀다', () => {
  const html = renderToStaticMarkup(<HomeSummary data={select([stock('가')])} />);
  expect(html).toContain('임박 1');
  expect(html).not.toMatch(/준비 0|일반 관심 0|핵심조합 충족 0/);
});

it('대표 카드가 표시되는 종목만 확정하고 후보에서 제외한다', () => {
  const cards: Partial<CardProps>[] = [
    { ticker: 'a' }, { ticker: 'a' }, { ticker: 'b', strategyId: 'all' },
    { ticker: 'c', signalStatus: 'STOPPED_OUT' }, { ticker: 'd', signalStatus: 'STALE' },
    { ticker: 'e', rank: 1, signalFreshness: { bars_since_trigger: null, price_drift_pct: null, plan_expired: true } }, { ticker: 'e', rank: 2 },
    { ticker: 'f', reward1Pct: 3, signalFreshness: { bars_since_trigger: null, plan_expired: false, price_drift_pct: 3 } },
  ];
  const codes = confirmedTickers(cards as CardProps[]);
  expect(codes).toEqual(['a', 'e']);
  expect(select(['a', 'b', 'c', 'd', 'e', 'f'].map(c => stock(c)), codes).counts.imminent).toBe(4);
});

it('핵심조합 충족은 확정과 분리하고 임박 위에 점수순 5개와 기준 시각을 표시한다', () => {
  const result = select([stock('near'), ...Array.from({ length: 7 }, (_, i) =>
    stock(String(i), { score: i, matched: ['R4', 'R1'] }))], ['6']);
  expect(result.met.map(c => c.stock.score)).toEqual([5, 4, 3, 2, 1]);
  expect(result.counts).toMatchObject({ confirmed: 1, met: 6, imminent: 1 });
  expect(renderToStaticMarkup(<HomeSummary data={result} />)).toContain('확정 1 · 핵심조합 충족 6');
  const stale = { ...result, generatedAt: '2020-01-01T16:10:00' };
  const summary = renderToStaticMarkup(<HomeSummary data={stale} />);
  expect(summary).toContain('종가 기준일');
  expect(summary).toContain('16:10');
  const html = renderToStaticMarkup(<HomeCandidates data={stale} />);
  expect(html).toContain('오래된 데이터 · 최근 갱신 누락');
  expect(html.indexOf('핵심조합 충족')).toBeLessThan(html.indexOf('신호 임박'));
});

it('준비는 실제 충족 조건이 필요하며 동률인 다른 유효 조합도 확인한다', () => {
  const skipped = [...parts(false, false), { label: '외인·기관 순매수 (데이터 없으면 미적용)', ok: true }];
  const result = select([
    stock('a', { core_parts: { R1: parts(false, false) } }),
    stock('b', { core_parts: { R4: skipped } }),
    stock('c', { core_parts: { R3: skipped, R4: parts(false, false, true) } }),
  ]);
  expect(result.preparing.map(c => c.combination?.id)).toEqual(['R4']);
});

it('조회 실패, 빈 결과와 잘못된 배치는 후보 안내만으로 표시한다', () => {
  expect(readHomeCandidates({ ...data, stocks: [stock('a')] }, [])).toBeTruthy();
  for (const input of [null, { status: 'empty' }, { ...data, stocks: [] },
    { ...data, generated_at: 'bad' }, { ...data, stocks: [stock('a', { exclusions: undefined })] },
    { ...data, stocks: [null] }, { ...data, stocks: [stock('a', { matched: undefined })] }]) {
    const result = readHomeCandidates(input as ScreenData | null, []);
    const html = renderToStaticMarkup(<HomeCandidates data={result} />);
    expect(html).toContain('후보를 불러오지 못했습니다');
    expect(html).not.toContain('href="/screen"');
  }
});

it('판정 조회에만 5초 제한을 적용하고 실패해도 홈 카드를 유지한다', async () => {
  const timeout = vi.spyOn(AbortSignal, 'timeout');
  const fetchMock = vi.fn(async (url: string, _init?: RequestInit) => {
    if (url.endsWith('/api/judge-screen')) throw new Error('timeout');
    return Response.json({ signals: [{ ticker: 'abc', strategyId: 'R1' }] });
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.doMock('@/lib/adapt', () => ({ adaptSignal: (signal: CardProps) => signal }));
  try {
    const { default: Page } = await import('@/app/page');
    const page = await Page();
    expect(timeout).toHaveBeenCalledWith(5000);
    expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining('/api/judge-screen'),
      expect.objectContaining({ signal: expect.any(AbortSignal) }));
    expect(page.props.cards).toMatchObject([{ ticker: 'abc' }]);
    expect(page.props.screen).toBeNull();
  } finally {
    timeout.mockRestore();
    vi.unstubAllGlobals();
    vi.doUnmock('@/lib/adapt');
  }
});

it('충족과 일반 관심을 함께 표시하고 잘린 건수를 안내한다', () => {
  const result = select([stock('충족', { matched: ['R1'] }),
    ...Array.from({ length: 8 }, (_, i) => stock(String(i), { core_parts: undefined }))]);
  expect(result.counts).toMatchObject({ met: 1, interest: 8 });
  expect(renderToStaticMarkup(<HomeCandidates data={result} />)).toContain('8종목 중 점수순 5종목');
});
