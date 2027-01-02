// @vitest-environment jsdom
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, expect, it, vi } from 'vitest';
import Page from '@/app/signals/[ticker]/page';
import type { DiscussionTurn } from '@/types/muse-results';
import example from './fixtures/judge-screen.json';

vi.mock('next/navigation', () => ({
  useRouter: () => ({}),
  notFound: () => { throw new Error('NOT_FOUND'); },
}));

const code = '000010';
const strategy = { id: 'strategy_one_d_v2', label: '', timeframe: '1D' };
const trade_plan = { entry: 1111, stop: 1050, target_1: 1250, target_2: null };
const components = [{ key: 'rsi', label: 'RSI 과매도', status: 'ok', value: '28' }];
const pick = {
  rank: 3, code, name: '가나', price: 2000, pct_change: 1.5, score: 82, stage: '상승', core_matches: [],
  filter_passed: true, win_prob: 55, expert1_votes: null, expert2_votes: null, judges24: null,
  entry: 2222, stop: 2100, target: 2500, reason: '거래량을 동반한 돌파', counter: '',
};

interface Options {
  signal?: boolean;
  expired?: boolean;
  second?: boolean;
  staleScan?: boolean;
  ai?: boolean;
  score?: number | null;
  candidate?: boolean;
  fail?: string[];
  discussion?: DiscussionTurn[];
  expertVotes?: number | null;
  judged?: boolean;
  judgedHash?: string;
  etf?: boolean;
}

function mockData({ signal, expired, second, staleScan, ai, score, candidate, fail = [], discussion, expertVotes = null, judged, judgedHash, etf }: Options) {
  const additional = second ? [{ ticker: code, strategy: { ...strategy, id: 'strategy_two' },
    trade_plan: { ...trade_plan, entry: 3333 }, ranking: { rank: 2 } }] : [];
  const freshness = { bars_since_trigger: 3, price_drift_pct: 0, plan_expired: !!expired };
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const key = url.split('/api/')[1];
    if (fail.includes(key)) return new Response(null, { status: 503 });
    if (key.endsWith('/analysis')) return Response.json(null);
    if (key.endsWith('/snapshot')) return Response.json({
      chart: { fetched_at: '2026-12-28T16:45:00+09:00', data: [{ date: '20261228', close: 33000, volume: 500 }] },
    });
    if (key.startsWith('llm-judgments/')) return Response.json({
      status: 'empty', code, name: null, representativeJudgment: null, finalValue: null,
      referencePlan: null, judgments: [],
      disclosureObservation: { status: 'empty', observedAt: null, held: false, heldAt: null, expired: false, hasDataError: false, disclosureStatus: 'unknown' },
      quoteSnapshot: { price: null, changePct: null, asOf: null, session: 'regular', source: null, timeBasis: null, afterHours: null, nxt: null },
      validity: { status: 'pending', resultStatus: 'pending', blocked: false, hasDataError: false, held: false, expired: false, delayed: false, representativeLinked: false, snapshotValid: false, planEnabled: false },
    });
    if (key.startsWith('stocks/')) {
      if (!signal && !ai && score === undefined && !etf) return new Response(null, { status: 404 });
      return Response.json({
        code, name: '가나', judgment: null,
        quoteSnapshot: { price: 12345, changePct: 0.5, asOf: '2026-12-28T16:40:00+09:00', session: 'after_close', source: 'confirmed_close', timeBasis: 'confirmed_close', afterHours: null, nxt: null },
      });
    }
    if (key.startsWith('signals/')) {
      return signal ? Response.json({
        ticker: code, name: '가나', live_quote: { current_price: 1100, change_pct: 0 }, fundamentals: { per: 9 },
        matches: [{ strategy, trade_plan, signal_strength: 70, signal_components: components, signal_freshness: freshness }, ...additional],
      }) : new Response(null, { status: 404 });
    }
    if (key === 'signals') return Response.json({
      market_indices: {}, generated_at_display: '16:40 KST', scan_freshness_warning: staleScan,
      signals: signal ? [{ ticker: code, name: '가나', strategy, trade_plan, signal_freshness: freshness }, ...additional] : [],
    });
    if (key === 'muse-results') return Response.json({
      status: 'ok', latest: { generated_at: '2026-12-28T14:30:00+09:00', picks: ai ? [{ ...pick, expert1_votes: expertVotes }] : [], discussion }, history: [],
    });
    if (key === 'plan-judgments') return Response.json({
      status: 'ok', shadow: true, date: example.stocks[0].base_date, dates: [], judgments: judged ? [{
        code, decision: 'reject', reason: '저항이 가까움', judged_at: '2026-12-28T16:50:00+09:00',
        model: 'test-model', prompt_version: 'plan-v1', input_hash: judgedHash ?? example.stocks[0].input_hash, received_at: '',
      }] : [],
    });
    return Response.json({ ...example, stocks: score === undefined ? [] : [{
      ...example.stocks[0], score,
      judges: Array.from({ length: 24 }, (_, i) => ({
        ...example.stocks[0].judges[0], no: i + 1, name: '위원' + (i + 1),
      })),
      core_parts: { R1: [{ label: '거래량 1.5배↑', ok: candidate ? false : null }] },
    }] });
  }));
}

async function render(options: Options, ticker = code) {
  mockData(options);
  const host = document.createElement('div');
  host.innerHTML = renderToStaticMarkup(await Page({ params: Promise.resolve({ ticker }) }));
  const badges = [...host.querySelectorAll('nav[aria-label="선정 출처"] a')];
  // 배지가 가리키는 구역이 항상 있어야 한다.
  for (const badge of badges) expect(host.querySelector(badge.getAttribute('href')!)).not.toBeNull();
  return { host, text: host.textContent!, sources: badges.map(b => b.textContent) };
}

afterEach(() => { vi.unstubAllGlobals(); });

it('중복 선정 종목은 출처별 이유를 각각 표시하고 응답에 섞인 수식 가격은 표시하지 않는다', async () => {
  const { host, text, sources } = await render({ signal: true, ai: true, score: 75 });
  expect(sources).toEqual(['전략 신호', 'AI 분석', '기술 분석']);
  expect(host.querySelector('#deep-analysis')!.textContent).toMatch(/저장본.*33,000원/);
  // 전략 선정 근거는 기술 분석 영역 안에 통합돼 있다.
  expect(host.querySelector('#source-screen #strategy-reason')!.textContent).toMatch(/전략 선정 근거.*과매도 반등.*충족.*28/);
  expect(host.querySelector('#source-ai')!.textContent).toMatch(/3위.*거래량을 동반한 돌파/);
  expect(host.querySelector('#source-screen')!.textContent).toMatch(/75.*기술 점수 60점 이상/);
  expect(text).not.toMatch(/1,111|1,050|1,250|2,222|2,100|2,500|9,700|10,600|매매 파라미터/);
});

it('전략 상세에도 선정 점수 미만의 기술 분석 분석을 표시한다', async () => {
  const { sources, text, host } = await render({ signal: true, score: 40 });
  const report = host.querySelector('#source-screen')!;
  const masters = report.querySelector('[aria-label="거장"]')!;
  expect(masters.querySelectorAll('article')).toHaveLength(12);
  expect(masters.textContent).toMatch(/위원8.*위원19/);
  expect(report.querySelectorAll('[aria-label="판정단"] article')).toHaveLength(12);
  expect(report.textContent).not.toContain('회의 내용');
  expect(sources).toEqual(['전략 신호', '기술 분석']);
  expect(text).toContain('기술 점수 60점 미만');
  expect(text).toContain('규칙 판정');
  expect(text).not.toContain('24명');
});

it.each([
  ['AI 분석', { ai: true }, '거래량을 동반한 돌파'],
  ['기술 분석', { score: 91 }, '기술 점수 60점 이상'],
] as const)('신호가 없어도 %s 데이터가 있으면 상세를 표시한다', async (label, options, reason) => {
  const { host, sources, text } = await render(options);
  expect(sources).toEqual([label]);
  expect(host.querySelector('h1')!.textContent).toBe('가나');
  expect(text).toContain(reason);
  expect(text).not.toMatch(/매매 파라미터|잠재력 점수|주가 참고 지표/);
});

it('후보는 점수가 60점 미만이어도 단계와 남은 조건을 표시한다', async () => {
  const { sources, text } = await render({ ai: true, score: 52, candidate: true });
  expect(sources).toEqual(['AI 분석', '기술 분석']);
  expect(text).toMatch(/60점 미만.*후보 단계 · 신호 임박 · 저점 급락 반전 · 남은 조건: 거래량 1.5배↑/);
});

it('만료되거나 스캔이 지연된 전략 신호는 단독이어도 안내로 대신한다', async () => {
  const expired = await render({ signal: true, expired: true, ai: true });
  expect(expired.sources).toEqual(['AI 분석']);
  expect(expired.text).toContain('전략 신호는 만료되었거나');
  const stale = await render({ signal: true, staleScan: true, ai: true });
  expect(stale.sources).toEqual(['AI 분석']);
  expect(stale.text).toContain('스캔이 지연되어');
  const only = await render({ signal: true, expired: true });
  expect(only.sources).toEqual([]);
  expect(only.text).toContain("전략 신호는 만료되었거나");
  expect(only.text).not.toContain("매매 파라미터");
});

it('헤더 가격은 출처와 무관하게 단일 스냅샷에서만 온다', async () => {
  for (const options of [{ expired: true }, { staleScan: true }, {}]) {
    const { text } = await render({ signal: true, ai: true, score: 75, ...options });
    expect(text).toContain('12,345원');
    expect(text).toContain('시간외 미제공');
    expect(text).toContain('NXT 미제공');
    expect(text).not.toContain('가격 기준');
    // 선정 당시 가격과 신호 가격은 헤더 현재가가 아니다.
    expect(text).not.toContain('1,100');
  }
  const screenOnly = await render({ signal: true, expired: true, score: 75 });
  expect(screenOnly.text).toContain('12,345원');
});

it('전략 목록 조회에 실패하면 전략을 선정 출처로 보지 않고 AI 분석을 유지한다', async () => {
  const notice = '전략 신호 목록을 불러오지 못해 전략 선정 여부를 확인할 수 없습니다';
  const withAi = await render({ signal: true, expired: true, ai: true, fail: ['signals'] });
  expect(withAi.sources).toEqual(['AI 분석']);
  expect(withAi.text).toContain(notice);
  expect(withAi.text).toContain('거래량을 동반한 돌파');
  expect(withAi.text).toContain('전략 선정 근거현재 확인된 전략 신호가 없습니다.');
  const alone = await render({ signal: true, expired: true, fail: ['signals'] });
  expect(alone.sources).toEqual([]);
  expect(alone.text).toContain(notice);
  expect(alone.text).toContain('전략 선정 근거현재 확인된 전략 신호가 없습니다.');
});

it('목록 복귀는 방문 기록과 무관하게 홈으로 이동하고 외부 링크 이름에 종목명을 붙인다', async () => {
  const { host } = await render({ ai: true });
  const back = host.querySelector('.menu-back')!;
  expect([back.tagName, back.getAttribute('href')]).toEqual(['A', '/']);
  expect([...host.querySelectorAll('a[target="_blank"]')].map(a => a.getAttribute('aria-label')))
    .toEqual(['가나 네이버 금융에서 보기', '가나 트레이딩뷰 차트 보기']);
});

it('상세의 전문가 회의에 공통 의장 결론을 섞지 않는다', async () => {
  const { host } = await render({ ai: true, expertVotes: 1, discussion: [
    { speaker: '가', role: '전문가', code, stance: 'for', text: '수급 개선' },
    { speaker: '의장', role: '의장', code, stance: 'final', text: '돌파를 근거로 선정' },
  ] });
  const dialog = host.querySelector('#source-ai dialog')!;
  expect(dialog.textContent).toMatch(/전문가 회의 내용.*수급 개선/);
  expect(host.querySelector('#source-ai [aria-label="의장 최종 결론"]')?.textContent).toContain('돌파를 근거로 선정');
  expect(dialog.textContent).not.toContain('돌파를 근거로 선정');
});

it('상세의 기술 분석 구역에 LLM 판정을 표시하고, 판정이 없거나 조회에 실패하면 생략한다', async () => {
  const { host } = await render({ score: 75, judged: true });
  expect(host.querySelector('#source-screen')!.textContent).toMatch(/LLM 판정 · 거부 — 저항이 가까움.*주문과 매매 허용 여부에 반영하지 않습니다/);
  expect((await render({ score: 75 })).text).not.toContain('LLM 판정');
  expect((await render({ score: 75, judged: true, fail: ['plan-judgments'] })).text).not.toContain('LLM 판정');
  const other = await render({ score: 75, judged: true, judgedHash: '1'.repeat(64) });
  expect(other.text, '다른 계획을 보고 한 판정').not.toContain('LLM 판정');
});

it('일부 조회가 실패해도 남은 출처를 표시하고 실패를 알린다', async () => {
  const { sources, text } = await render({ ai: true, fail: ['signals', 'signals/' + code, 'judge-screen'] });
  expect(sources).toEqual(['AI 분석']);
  expect(text).toContain('전략 신호를 불러오지 못했습니다');
  expect(text).toContain('기술 분석을 불러오지 못했습니다');
});

it('어디에도 없는 종목만 404로 처리하고 조회 실패는 오류로 구분한다', async () => {
  await expect(render({})).rejects.toThrow('NOT_FOUND');
  await expect(render({ fail: ['muse-results'] })).rejects.toThrow('종목 데이터를 불러오지 못했습니다');
});

it('만료 전략과 유효 전략이 함께 있으면 유효한 전략만 보여 준다', async () => {
  const { sources, text } = await render({ signal: true, expired: true, second: true });
  expect(sources).toEqual(['전략 신호']);
  expect(text).toMatch(/전략 선정 근거.*알 수 없는 전략/);
  expect(text).not.toContain('과매도 반등');
});

it('AI 분석만 있어도 낮은 점수의 기술 분석 분석을 붙이고 없는 논의는 생략한다', async () => {
  const { host, sources } = await render({ ai: true, score: 40 });
  expect(sources).toEqual(['AI 분석', '기술 분석']);
  expect(host.querySelector('#source-screen')!.textContent).toMatch(/40.*체크리스트/);
  expect(host.querySelector('#source-ai dialog')).toBeNull();
});

it('기술 판정이 없는 ETF도 상세 응답이 있으면 같은 항목으로 연다', async () => {
  const { host, text } = await render({ etf: true });
  expect(host.querySelector('h1')!.textContent).toBe('가나');
  expect(text).toContain('12,345원');
  expect(text).toContain('판정 유효 상태');
  expect(host.querySelectorAll('[data-card]')).toHaveLength(4);
});
