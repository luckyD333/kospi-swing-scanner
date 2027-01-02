// @vitest-environment jsdom
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, expect, it, vi } from 'vitest';
import Page from '@/app/signals/[ticker]/page';
import { fetchLlmJudgments } from '@/lib/api';
import type { LlmJudgment, LlmPrices, LlmRepresentative } from '@/types/llm-judgment';
import example from './fixtures/judge-screen.json';

vi.mock('next/navigation', () => ({
  useRouter: () => ({}),
  notFound: () => { throw new Error('NOT_FOUND'); },
}));

const code = '000010';
// API 는 판정 이력의 승률과 가격도 보내지만 화면은 최종 값만 표시한다.
type ReceivedJudgment = LlmJudgment & { win_prob: number; prices: LlmPrices | null };
const final: ReceivedJudgment = {
  source: 'final', strategy: null, timeframe: null, style: 'swing', passed: true, reject_reasons: [],
  prices: { entry: 10000, stop: 9600, target: 10800, chaseLimit: 10100 }, win_prob: 55, action: 'limit_pullback',
  excludeCode: null, reason: '거래량을 동반한 돌파', state_summary: '20일선 위에서 수급 개선',
  judged_at: '2026-06-01T10:05:00+09:00',
};
const skipped: ReceivedJudgment = {
  ...final, source: 'strategy', strategy: 'strategy_one_1h_v2', timeframe: '1h', style: 'day', passed: false,
  reject_reasons: ['filter_skip'], prices: null, win_prob: 30, action: 'skip', excludeCode: 'market_headwind',
  reason: '하락 추세가 이어짐', state_summary: null, judged_at: '2026-06-01T11:05:00+09:00',
};

interface Options {
  judgments?: ReceivedJudgment[];
  representative?: LlmRepresentative;
  name?: string | null;
  llmStatus?: number;
  ai?: boolean;
}

function mockData({ judgments = [], representative, name = '가나', llmStatus = 200, ai }: Options) {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const key = url.split('/api/')[1];
    if (key.endsWith('/analysis')) return Response.json(null);
    if (key.startsWith('llm-judgments/')) {
      return llmStatus !== 200 ? new Response(null, { status: llmStatus }) : Response.json({
        status: judgments.length || representative ? 'ok' : 'empty', code,
        name: judgments.length || representative ? name : null, representative, judgments,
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
    plan: host.querySelector('#ai-plan')?.textContent,
    section: host.querySelector('#source-llm'),
    articles: [...host.querySelectorAll('#source-llm article')].map(a => a.textContent!),
    sources: [...host.querySelectorAll('nav[aria-label="선정 출처"] a')].map(a => a.textContent),
  };
}

afterEach(() => { vi.unstubAllGlobals(); });

it('LLM 판정만 있는 종목도 상세를 열고 판정 이력의 승률과 가격은 표시하지 않는다', async () => {
  const { host, text, articles, sources } = await render({ judgments: [final] });
  expect(host.querySelector('h1')!.textContent).toBe('가나');
  expect(sources).toEqual(['LLM 판정']);
  expect(articles).toHaveLength(1);
  expect(articles[0]).toMatch(/최종 추천.*스윙.*통과.*눌림 대기/);
  expect(articles[0]).toMatch(/근거 · 거래량을 동반한 돌파.*상태 요약 · 20일선 위에서 수급 개선.*2026-06-01 10:05 KST/);
  expect(text).not.toMatch(/추정 승률|55%|10,000|9,600|10,800|10,100/);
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
  const invalid = {
    ...final, passed: false, reject_reasons: ['price_win_prob_low', 'rr_insufficient'], win_prob: 40,
    prices: { entry: 77770, stop: 66660, target: 88880, chaseLimit: 77770 },
  };
  const { articles, sources, text } = await render({ judgments: [invalid, skipped] });
  expect(sources).toEqual([]);
  expect(articles[0]).toMatch(/탈락.*제외 사유 · 가격 승률 50% 미만 · 손익비 1.5 미만/);
  expect(articles[1]).toMatch(/탈락.*진입 제외.*제외 사유 · 시장 역풍/);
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
  expect(articles[0]).toContain(`탈락진입 판단진입 제외제외 사유 · ${label}근거 · 저항이 가까움상태 요약 · 거래량 감소`);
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
  expect(text).toContain('LLM 전략별 판정');
  expect(text).not.toMatch(/비공개/);
});

it('응답에 보유 정보나 투표 수가 섞여도 표시하지 않는다', async () => {
  const leaked = { ...final, avg_price: 54321, holding: '보유 중', votes: '찬성 13명', judges24: { buy: 17 } };
  const { section } = await render({ judgments: [leaked] });
  expect(section!.textContent).toContain('통과');
  expect(section!.textContent).not.toMatch(/54,?321|보유|찬성|13명|17/);
});

it('AI 분석과 함께 있어도 판정 이력과 추천의 승률과 가격은 표시하지 않는다', async () => {
  const { sources, text } = await render({ judgments: [final], ai: true });
  expect(sources).toEqual(['AI 분석', 'LLM 판정']);
  expect(text).not.toMatch(/추정 승률|55%|61%|61\.0%|10,800|2,222|2,100|2,500/);
  expect(text).toContain('가격 기준: AI 분석');
});

const representative: LlmRepresentative = {
  status: 'valid', confidence: 72, price_confidence: 64, reason: '눌림 이후 거래량 회복',
  prices: { entry: 20000, stop: 19200, target: 21800, chaseLimit: 20300 }, price_source: 'final',
  judged_at: '2026-06-01T16:40:00+09:00', expires_at: '2026-06-02T15:30:00+09:00',
};

it('대표 판정은 AI 분석에 계획 전체를 표시하고 전략별 판정은 아래에 따로 둔다', async () => {
  const { host, text, plan, articles } = await render({ representative, judgments: [final], ai: true });
  expect(plan).toMatch(/AI 매매 계획.*신뢰도72%.*유효 상태통과.*가격 승률64%/);
  expect(plan).toMatch(/진입가20,000원.*추격 한도20,300원.*손절가19,200원.*목표가21,800원/);
  expect(plan).toMatch(/근거 · 눌림 이후 거래량 회복.*판정 2026-06-01 16:40 KST · 유효 기한 2026-06-02 15:30 KST/);
  expect(plan).toContain('모델이 추정한 값');
  expect(articles).toHaveLength(1);
  for (const label of ['AI 매매 계획신뢰도72%', '진입가', '손절가', '목표가']) {
    expect(text.split(label), label).toHaveLength(2);
  }
  // 영역 순서는 요약 → AI 분석 → 기술 분석 → 심층 분석으로 고정이다.
  expect([...host.querySelectorAll('section[id]')].map(s => s.id)).toEqual(['summary', 'source-ai', 'source-screen', 'deep-analysis']);
});

it('가격 없이 통과한 종목은 통과와 신뢰도를 표시하고 가격 칸은 숨긴다', async () => {
  const { text, plan } = await render({
    representative: { ...representative, price_confidence: null, prices: null }, judgments: [final], ai: true,
  });
  expect(plan).toMatch(/신뢰도72%.*유효 상태통과.*가격 승률—/);
  expect(text).not.toMatch(/진입가|추격 한도|손절가|목표가|null|undefined|NaN/);
});

it.each([
  ['excluded', '매매 제외', '제외 사유'],
  ['skip', '진입 보류', '보류 사유'],
  ['invalid', '안전 기준 미충족', '근거'],
  ['expired', '판정 만료', '근거'],
  ['delayed', '갱신 지연', '근거'],
  ['pending', '판정 대기 중', '근거'],
] as const)('대표 판정이 %s 이면 상태와 사유를 가격과 함께 표시한다', async (status, label, reason) => {
  const { plan } = await render({ representative: { ...representative, status } });
  expect(plan).toContain('유효 상태' + label);
  expect(plan).toContain(reason + ' · 눌림 이후 거래량 회복');
  expect(plan).toMatch(/진입가20,000원.*추격 한도20,300원.*손절가19,200원.*목표가21,800원/);
  expect(plan).not.toContain('가격 출처');
});

it('판정 없이 출처의 가격만 있으면 대기 중 상태와 가격 출처를 표시한다', async () => {
  const { plan } = await render({ representative: {
    status: 'pending', confidence: null, price_confidence: null, reason: null, judged_at: null, expires_at: null,
    prices: { entry: 20000, stop: 19200, target: 21800, chaseLimit: 20000 }, price_source: 'strategy',
  } });
  expect(plan).toMatch(/유효 상태판정 대기 중.*진입가20,000원.*가격 출처 · 전략 계산/);
  expect(plan).not.toMatch(/판정 \d|null|undefined|NaN/);
});

it('대표 판정만 있는 종목도 상세를 열고, 대표 판정이 없으면 대기 중으로 표시한다', async () => {
  const only = await render({ representative });
  expect(only.host.querySelector('h1')!.textContent).toBe('가나');
  // 전략별 판정이 없어도 항목은 확인 불가로 남는다.
  expect(only.section!.textContent).toContain('확인 불가 · LLM 전략별 판정 없음');
  expect(only.articles).toHaveLength(0);
  const pending = await render({ ai: true });
  expect(pending.plan).toMatch(/신뢰도—.*판정 대기 중/);
  const failed = await render({ ai: true, llmStatus: 503 });
  expect(failed.plan, '조회 실패를 대기 중으로 단정하지 않는다').toContain('확인 불가 · AI 매매 계획 조회 실패');
  expect(failed.plan).not.toContain('판정 대기 중');
});

it('판정이 없으면 항목에 확인 불가로 표시하고, 조회 실패는 알린다', async () => {
  const empty = await render({ ai: true });
  expect(empty.section!.textContent).toContain('확인 불가 · LLM 전략별 판정 없음');
  expect(empty.sources).not.toContain('LLM 판정');
  const failed = await render({ ai: true, llmStatus: 503 });
  expect(failed.section!.textContent).toContain('확인 불가 · LLM 전략별 판정 조회 실패');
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
