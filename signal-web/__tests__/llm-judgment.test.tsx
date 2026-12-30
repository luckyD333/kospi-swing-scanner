// @vitest-environment jsdom
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, expect, it, vi } from 'vitest';
import Page from '@/app/signals/[ticker]/page';
import { fetchLlmJudgments } from '@/lib/api';
import type { LlmJudgment } from '@/types/llm-judgment';
import example from './fixtures/judge-screen.json';

vi.mock('next/navigation', () => ({
  useRouter: () => ({}),
  notFound: () => { throw new Error('NOT_FOUND'); },
}));

const code = '000010';
const final: LlmJudgment = {
  source: 'final', strategy: null, timeframe: null, style: 'swing', passed: true, reject_reasons: [],
  prices: { entry: 10000, stop: 9600, target: 10800, chaseLimit: 10100 }, win_prob: 55, action: 'limit_pullback',
  excludeCode: null, reason: '거래량을 동반한 돌파', state_summary: '20일선 위에서 수급 개선',
  judged_at: '2026-06-01T10:05:00+09:00',
};
const skipped: LlmJudgment = {
  ...final, source: 'strategy', strategy: 'strategy_one_1h_v2', timeframe: '1h', style: 'day', passed: false,
  reject_reasons: ['filter_skip'], prices: null, win_prob: 30, action: 'skip', excludeCode: 'market_headwind',
  reason: '하락 추세가 이어짐', state_summary: null, judged_at: '2026-06-01T11:05:00+09:00',
};

interface Options {
  judgments?: LlmJudgment[];
  name?: string | null;
  llmStatus?: number;
  ai?: boolean;
}

function mockData({ judgments = [], name = '가나', llmStatus = 200, ai }: Options) {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const key = url.split('/api/')[1];
    if (key.startsWith('llm-judgments/')) {
      return llmStatus !== 200 ? new Response(null, { status: llmStatus }) : Response.json({
        status: judgments.length ? 'ok' : 'empty', code, name: judgments.length ? name : null, judgments,
      });
    }
    if (key.startsWith('signals/')) return new Response(null, { status: 404 });
    if (key === 'signals') return Response.json({ market_indices: {}, generated_at_display: '16:40 KST', signals: [] });
    if (key === 'muse-results') return Response.json({
      status: 'ok', history: [], latest: { generated_at: '2026-06-01T09:45:00+09:00', picks: ai ? [{
        rank: 1, code, name: '가나', price: 2000, pct_change: 1.5, score: 82, stage: '상승', core_matches: [],
        filter_passed: true, win_prob: 61, expert1_votes: null, expert2_votes: null, judges24: null,
        entry: 2222, stop: 2100, target: 2500, reason: '추천 이유', counter: '',
      }] : [] },
    });
    if (key === 'plan-judgments') return Response.json({
      status: 'empty', shadow: true, date: null, dates: [], judgments: [],
    });
    return Response.json({ ...example, stocks: [] });
  }));
}

async function render(options: Options, ticker = code) {
  mockData(options);
  const host = document.createElement('div');
  host.innerHTML = renderToStaticMarkup(await Page({ params: Promise.resolve({ ticker }) }));
  return {
    host,
    text: host.textContent!,
    section: host.querySelector('#source-llm'),
    articles: [...host.querySelectorAll('#source-llm article')].map(a => a.textContent!),
    sources: [...host.querySelectorAll('nav[aria-label="선정 출처"] a')].map(a => a.textContent),
  };
}

afterEach(() => { vi.unstubAllGlobals(); });

it('LLM 판정만 있는 종목도 상세를 열고 판정 가격을 현재가로 쓰지 않는다', async () => {
  const { host, text, articles, sources } = await render({ judgments: [final] });
  expect(host.querySelector('h1')!.textContent).toBe('가나');
  expect(sources).toEqual(['LLM 판정']);
  expect(articles).toHaveLength(1);
  expect(articles[0]).toMatch(/최종 추천.*스윙.*통과.*55%.*눌림 대기/);
  expect(articles[0]).toMatch(/진입가10,000원.*손절가9,600원.*목표가10,800원.*추격 한도10,100원/);
  expect(articles[0]).toMatch(/근거 · 거래량을 동반한 돌파.*상태 요약 · 20일선 위에서 수급 개선.*2026-06-01 10:05 KST/);
  expect(host.querySelector('header')!.textContent).not.toContain('10,000');
  expect(text).not.toContain('가격 기준');
  expect(host.querySelector('a[target="_blank"]')!.getAttribute('href')).toContain(code);
});

it('종목명이 없으면 종목 코드를 제목으로 쓴다', async () => {
  const { host } = await render({ judgments: [final], name: null });
  expect(host.querySelector('h1')!.textContent).toBe(code);
});

it('출처와 시간봉별로 나누고 최종 추천을 먼저 표시한다', async () => {
  const { articles } = await render({ judgments: [final, skipped, { ...skipped, timeframe: '1D', strategy: 'strategy_one_d_v2' }] });
  expect(articles).toHaveLength(3);
  expect(articles[0]).toContain('최종 추천');
  expect(articles[1]).toMatch(/전략 신호 · 과매도 반등.*1시간봉.*단타/);
  expect(articles[2]).toMatch(/전략 신호 · 과매도 반등.*일봉/);
});

it('탈락한 판정은 사유만 표시하고 가격과 선정 배지를 붙이지 않는다', async () => {
  const invalid: LlmJudgment = {
    ...final, passed: false, reject_reasons: ['price_win_prob_low', 'rr_insufficient'], win_prob: 40,
    // 서버가 잘못 보내더라도 탈락한 가격은 표시하지 않는다
    prices: { entry: 77770, stop: 66660, target: 88880, chaseLimit: 77770 },
  };
  const { articles, sources, text } = await render({ judgments: [invalid, skipped] });
  expect(sources).toEqual([]);
  expect(articles[0]).toMatch(/탈락.*40%.*제외 사유 · 가격 승률 50% 미만 · 손익비 1.5 미만/);
  expect(articles[1]).toMatch(/탈락.*30%.*진입 제외.*제외 사유 · 시장 역풍/);
  expect(articles.join()).not.toContain('통과');
  expect(text).not.toMatch(/77,770|66,660|88,880/);
});

it.each([
  ['overheated_chase', '과열 추격'],
  ['market_headwind', '시장 역풍'],
  ['low_liquidity', '거래대금 부족'],
  ['disclosure_risk', '공시 위험'],
  ['rr_insufficient', '손익비 1.5 미만'],
  ['support_unclear', '지지선 불명확'],
  ['other', '기타'],
])('가격 판정의 제외 코드 %s 를 근거·상태 요약과 함께 표시한다', async (excludeCode, label) => {
  const { articles } = await render({ judgments: [{
    ...final, passed: false, reject_reasons: ['price_skip'], prices: null, win_prob: 35, action: 'skip', excludeCode,
    reason: '저항이 가까움', state_summary: '거래량 감소',
  }] });
  expect(articles[0]).toContain(`탈락추정 승률35%진입 판단진입 제외제외 사유 · ${label}근거 · 저항이 가까움상태 요약 · 거래량 감소`);
});

it('손익비 미달은 다른 탈락 사유와 함께 한 번만 표시한다', async () => {
  const { articles } = await render({ judgments: [{
    ...final, passed: false, reject_reasons: ['stop_cap_exceeded', 'rr_insufficient'], prices: null,
    action: 'skip', excludeCode: 'rr_insufficient',
  }] });
  expect(articles[0]).toContain('제외 사유 · 손익비 1.5 미만 · 손절폭 한도 초과근거');
});

it('응답에 입력 상태나 원문이 섞여도 표시하지 않는다', async () => {
  const leaked = { ...final, state: { stock: { name: '비공개상태' } }, filter: { reason: '비공개원문' } };
  const { text } = await render({ judgments: [leaked] });
  expect(text).toContain('LLM 필터·가격 판정');
  expect(text).not.toMatch(/비공개/);
});

it('응답에 보유 정보나 투표 수가 섞여도 표시하지 않는다', async () => {
  const leaked = { ...final, avg_price: 54321, holding: '보유 중', votes: '찬성 13명', judges24: { buy: 17 } };
  const { section } = await render({ judgments: [leaked] });
  expect(section!.textContent).toContain('통과');
  expect(section!.textContent).not.toMatch(/54,?321|보유|찬성|13명|17/);
});

it('AI 추천과 함께 있으면 두 출처의 가격을 각각 표시한다', async () => {
  const { host, sources, section, text } = await render({ judgments: [final], ai: true });
  expect(sources).toEqual(['AI 추천', 'LLM 판정']);
  expect(host.querySelector('#source-ai')!.textContent).toMatch(/2,222원.*2,100원.*2,500원/);
  expect(host.querySelector('#source-ai')!.textContent).not.toContain('10,800원');
  expect(section!.textContent).not.toContain('2,222원');
  expect(text).toContain('가격 기준: AI 추천');
});

it('판정이 없으면 구역을 생략하고, 조회 실패는 알린다', async () => {
  const empty = await render({ ai: true });
  expect(empty.section).toBeNull();
  expect(empty.text).not.toContain('LLM 판정');
  const failed = await render({ ai: true, llmStatus: 503 });
  expect(failed.section).toBeNull();
  expect(failed.text).toContain('LLM 판정을 불러오지 못했습니다');
});

it('판정도 없는 종목은 404, 판정 조회 실패는 오류로 구분한다', async () => {
  await expect(render({})).rejects.toThrow('NOT_FOUND');
  await expect(render({ llmStatus: 422 }, 'abc')).rejects.toThrow('NOT_FOUND');
  await expect(render({ llmStatus: 503 })).rejects.toThrow('종목 데이터를 불러오지 못했습니다');
});

it('종목 코드를 인코딩해 조회한다', async () => {
  mockData({ judgments: [final] });
  expect((await fetchLlmJudgments(code)).judgments).toEqual([final]);
  await fetchLlmJudgments('a/b');
  const urls = vi.mocked(fetch).mock.calls.map(([url]) => String(url).split('/api/')[1]);
  expect(urls).toEqual(['llm-judgments/000010', 'llm-judgments/a%2Fb']);
});
