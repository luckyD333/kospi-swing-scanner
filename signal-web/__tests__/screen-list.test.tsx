// @vitest-environment jsdom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import JudgeScreen from '@/app/screen/JudgeScreen';
import ScreenPage from '@/app/screen/page';
import type { ScreenListResponse } from '@/types/judge-screen';
import { listStock, screenData, screenList } from './fixtures/screen-list';

// 주소가 바뀌면 Next.js 처럼 useSearchParams 를 쓰는 화면을 다시 그린다.
vi.mock('next/navigation', async () => {
  const { useSyncExternalStore } = await import('react');
  return {
    useRouter: () => ({ refresh: () => {} }),
    useSearchParams: () => new URLSearchParams(useSyncExternalStore(
      notify => { window.addEventListener('popstate', notify); return () => window.removeEventListener('popstate', notify); },
      () => window.location.search, () => window.location.search,
    )),
  };
});

const algorithms = ['X1', 'X2'].map(id => ({ ...screenData.algorithms[0], id, kind: 'core' as const, name: '조건' + id }));
const list = (name: string, rest = {}) =>
  screenList([{ ...listStock(screenData.stocks[0]), name }], { algorithms, ...rest });

type Call = { url: URL; signal: AbortSignal; reply: (response: Response) => Promise<void> };
let calls: Call[];
let root: ReturnType<typeof createRoot>;
const host = document.createElement('div');
const render = (data: ScreenListResponse | null, query = '') =>
  act(async () => root.render(<JudgeScreen data={data} query={query} now={0} />));
const button = (text: string) => [...host.querySelectorAll('button')].find(b => b.textContent!.includes(text))!;
const click = (text: string) => act(async () => button(text).click());
const alerts = () => [...host.querySelectorAll('[role=alert]')].map(p => p.textContent).join();
const asked = (call: Call) => call.url.pathname + call.url.search;
const error = () => new Response(null, { status: 503 });

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  calls = [];
  vi.stubGlobal('fetch', vi.fn((url: string, { signal }: { signal: AbortSignal }) => new Promise((resolve, reject) => {
    signal.addEventListener('abort', () => reject(signal.reason));
    calls.push({ url: new URL(url), signal, reply: response => act(async () => resolve(response)) });
  })));
  const push = window.history.pushState.bind(window.history);
  vi.spyOn(window.history, 'pushState').mockImplementation((...args) => {
    push(...args);
    window.dispatchEvent(new PopStateEvent('popstate'));
  });
  window.history.replaceState(null, '', '/screen');
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it('조건을 연달아 누르면 마지막 조건의 결과만 남는다', async () => {
  await render(list('처음'));
  expect(calls).toHaveLength(0);
  await click('조건X1');
  await click('조건X2');
  expect(calls.map(asked)).toEqual([
    '/api/judge-screen?view=list&a=X1', '/api/judge-screen?view=list&a=X1%2CX2',
  ]);
  expect(calls[0].signal.aborted).toBe(true);
  await calls[1].reply(Response.json(list('마지막')));
  await calls[0].reply(Response.json(list('늦은응답')));
  expect(host.textContent).toContain('마지막');
  expect(host.textContent).not.toMatch(/늦은응답|처음/);
  expect(alerts()).toBe('');
});

it('조회가 실패하면 직전 목록과 안내를 보여 주고 다시 시도하면 바뀐다', async () => {
  await render(list('처음'));
  await click('조건X1');
  await calls[0].reply(error());
  expect(host.textContent).toContain('처음');
  expect(alerts()).toContain('다시 시도해 주세요');
  await click('다시 시도');
  expect(asked(calls[1])).toBe(asked(calls[0]));
  await calls[1].reply(Response.json(list('나중')));
  expect(host.textContent).toContain('나중');
  expect(alerts()).toBe('');
});

it('실패한 뒤 조건을 되돌리면 안내 없이 그 조건의 목록을 보여 준다', async () => {
  await render(list('처음'));
  await click('조건X1');
  await calls[0].reply(error());
  await click('초기화');
  expect(host.textContent).toContain('처음');
  expect(alerts()).toBe('');
});

it('새 목록을 받기 전까지만 받는 중이라고 표시하고, 실패하면 안내로 바꾼다', async () => {
  await render(list('처음'));
  const before = host.innerHTML;
  expect(host.querySelector('h2')!.textContent).toBe('결과 1종목');
  await click('조건X1');
  expect(host.querySelector('h2')!.textContent).toBe('결과 1종목 · 새 목록을 받는 중');
  expect(host.textContent).toContain('처음');
  await calls[0].reply(error());
  expect(host.textContent).not.toContain('받는 중');
  expect(alerts()).toContain('다시 시도해 주세요');
  await click('조건X2');
  expect(host.textContent).toContain('받는 중');
  expect(alerts()).toBe('');
  await calls[1].reply(Response.json(list('나중')));
  expect(host.querySelector('h2')!.textContent).toBe('결과 1종목');
  await click('초기화');
  expect(host.innerHTML).toBe(before);
});

it('새 배치의 목록을 본 뒤 처음 조건으로 돌아가면 이전 배치의 목록을 쓰지 않고 다시 받는다', async () => {
  const generated_at = '2027-01-04T16:45:00+09:00';
  await render(list('이전배치'));
  await click('조건X1');
  await calls[0].reply(Response.json(list('새배치조건', { generated_at })));
  await click('초기화');
  expect(asked(calls[1])).toBe('/api/judge-screen?view=list');
  expect(host.textContent).not.toContain('이전배치');
  await calls[1].reply(Response.json(list('새배치전체', { generated_at })));
  expect(host.textContent).toContain('새배치전체');
  expect(host.textContent).toContain('2027-01-04');
  expect(calls).toHaveLength(2);
});

it('AbortSignal.any 가 없는 브라우저에서도 목록과 상세를 받는다', async () => {
  vi.spyOn(AbortSignal, 'any').mockImplementation(() => { throw new TypeError('AbortSignal.any is not a function'); });
  await render(list('처음'));
  await click('조건X1');
  await calls[0].reply(error());
  await click('다시 시도');
  await calls[1].reply(Response.json(list('나중')));
  await click('나중');
  await calls[2].reply(Response.json({ judgment: screenData.stocks[0] }));
  expect(host.textContent).toContain('체크리스트');
  expect(alerts()).toBe('');
});

it('목록과 상세는 5초 안에 응답이 없으면 실패로 안내한다', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
  await render(list('처음'));
  await click('처음');
  await click('조건X1');
  await act(async () => { vi.advanceTimersByTime(4999); });
  expect(alerts()).toBe('');
  await act(async () => { vi.advanceTimersByTime(1); });
  expect(alerts()).toContain('목록을 불러오지 못해');
  expect(alerts()).toContain('상세를 불러오지 못했습니다');
});

it('조건을 바꾸거나 행을 접으면 이전 조회를 취소하고 타이머를 남기지 않는다', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
  await render(list('처음'));
  // React 가 쓰는 짧은 타이머를 먼저 끝내고 조회가 만든 타이머만 센다.
  const timers = () => { vi.advanceTimersByTime(100); return vi.getTimerCount(); };
  for (const [start, cancel] of [['처음', '처음'], ['조건X1', '초기화']]) {
    await click(start);
    expect(timers()).toBe(1);
    await click(cancel);
    expect(calls.at(-1)!.signal.aborted).toBe(true);
    expect(timers()).toBe(0);
  }
  expect(calls).toHaveLength(2);
});

it('새로 고침하면 지금 고른 조건과 정렬로 다시 받고, 서버 렌더가 실패해도 목록을 유지한다', async () => {
  await render(list('처음'));
  await click('등락률');
  await calls[0].reply(Response.json(list('정렬결과')));
  await render(list('새기본목록'));
  expect(asked(calls[1])).toBe('/api/judge-screen?view=list&sort=pct_change');
  await calls[1].reply(Response.json(list('새정렬결과')));
  expect(host.textContent).toContain('새정렬결과');
  await render(null);
  await calls[2].reply(error());
  expect(host.textContent).toContain('새정렬결과');
  expect(alerts()).toContain('다시 시도해 주세요');
});

it('주소로 처음 열면 받은 목록을 쓰고, 뒤로 가면 그 주소의 조건으로 받는다', async () => {
  window.history.replaceState(null, '', '/screen?a=X1&mode=or');
  await render(list('주소목록'), 'a=X1&mode=or');
  expect(calls).toHaveLength(0);
  expect(host.textContent).toContain('주소목록');
  await act(async () => {
    window.history.replaceState(null, '', '/screen?preset=score');
    window.dispatchEvent(new PopStateEvent('popstate'));
  });
  expect(asked(calls[0])).toBe('/api/judge-screen?view=list&preset=score');
});

it('통과 종목만은 서버에 요청하고, 0건이어도 끌 수 있다', async () => {
  const valid = { code: '000010', status: 'valid' as const, confidence: 60, price_confidence: null, price_source: 'final' as const, entry: 2, stop: 1, target: 3, judged_at: null, expires_at: null };
  await render(screenList([listStock(screenData.stocks[0], valid)]));
  await click('통과 종목만');
  expect(asked(calls[0])).toBe('/api/judge-screen?view=list&ai_pass=true');
  await calls[0].reply(Response.json(screenList([])));
  expect(host.textContent).toContain('AI 판정을 통과한 종목이 없습니다');
  await click('통과 종목만');
  expect(host.textContent).toContain('결과 1종목');
});

it('0건인 통과 종목만을 끄면 새 목록을 받기 전과 실패한 뒤에도 틀린 안내 없이 버튼을 유지한다', async () => {
  const valid = { code: '000010', status: 'valid' as const, confidence: 60, price_confidence: null, price_source: 'final' as const, entry: 2, stop: 1, target: 3, judged_at: null, expires_at: null };
  await render(screenList([listStock(screenData.stocks[0], valid)], { algorithms }));
  await click('조건X1');
  await calls[0].reply(Response.json(screenList([listStock(screenData.stocks[0], valid)], { algorithms })));
  await click('통과 종목만');
  await calls[1].reply(Response.json(screenList([], { algorithms, unknown_count: 3 })));
  await click('통과 종목만');
  for (const fail of [false, true]) {
    if (fail) await calls[2].reply(error());
    expect(host.textContent).not.toContain('선택한 조건을 충족하는 종목이 없습니다');
    expect(button('통과 종목만').getAttribute('aria-pressed')).toBe('false');
    expect(button('통과 종목만').disabled).toBe(false);
  }
  await click('다시 시도');
  await calls[3].reply(Response.json(screenList([], { algorithms, unknown_count: 3 })));
  expect(host.textContent).toContain('선택한 조건을 충족하는 종목이 없습니다');
});

it('판정 요약을 읽지 못하면 안내하고 목록은 유지한다', async () => {
  await render(list('처음', { llm_available: false }));
  expect(alerts()).toBe('AI 판정을 불러오지 못했습니다.');
  expect(host.textContent).toContain('판정 확인 불가');
});

it('행을 펼치면 그 종목의 상세만 받고, 실패하면 안내한 뒤 다시 펼칠 때 다시 받는다', async () => {
  await render(list('가나'));
  await click('가나');
  expect(calls.map(asked)).toEqual(['/api/stocks/000010']);
  await calls[0].reply(error());
  expect(alerts()).toContain('상세를 불러오지 못했습니다');
  await click('가나');
  await click('가나');
  expect(calls).toHaveLength(2);
  await calls[1].reply(Response.json({ judgment: screenData.stocks[0] }));
  expect(alerts()).toBe('');
  for (const text of ['체크리스트', '지지 ', '저항 ', '규칙 판정 24명', screenData.stocks[0].judges[0].reason]) {
    expect(host.textContent).toContain(text);
  }
  // 같은 배치 결과로 새로 고침하면 다시 받지 않고, 새 배치 결과면 다시 받는다.
  await render(list('가나'));
  expect(calls).toHaveLength(2);
  await render(list('가나', { generated_at: '2026-12-29T16:45:00+09:00' }));
  expect(calls.slice(2).map(asked)).toEqual(['/api/stocks/000010']);
});

it('화면은 주소의 조건으로 목록용 응답만 받는다', async () => {
  const paths: string[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    paths.push(url.replace(/^https?:\/\/[^/]+/, ''));
    return url.includes('judge-screen') ? Response.json(list('주소목록')) : error();
  }));
  const html = renderToStaticMarkup(await ScreenPage({
    searchParams: Promise.resolve({ a: 'X1,X1,X2', mode: 'x', preset: ['score', 'masters'], other: '1' }),
  }));
  expect(html).toContain('주소목록');
  expect(paths.filter(path => /judge-screen|summary/.test(path)))
    .toEqual(['/api/judge-screen?view=list&a=X1%2CX2&preset=score']);
});
