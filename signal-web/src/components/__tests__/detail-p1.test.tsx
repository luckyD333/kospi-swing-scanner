// @vitest-environment jsdom
import { act, createElement, type ReactElement } from 'react';
import { createRoot } from 'react-dom/client';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, describe, expect, it, vi } from 'vitest';

import BullBearSection from '@/components/BullBearSection';
import ConditionSection from '@/components/ConditionSection';
import DetailPriceChart, { movingAverage } from '@/components/DetailPriceChart';
import { DocumentsSection } from '@/components/DeepAnalysis';
import JudgmentSection, { stanceOf } from '@/components/JudgmentSection';
import PlanCalculator from '@/components/PlanCalculator';
import { axisRates, conditionsFor } from '@/lib/detail-view';
import type { Algorithm, ScreenStock } from '@/types/judge-screen';

vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);

let root: ReturnType<typeof createRoot> | undefined;
let host: HTMLDivElement | undefined;
function mount(element: ReactElement) {
  host = document.createElement('div');
  document.body.append(host);
  root = createRoot(host);
  act(() => root!.render(element));
  return host;
}
function rerender(element: ReactElement) {
  act(() => root!.render(element));
}
afterEach(() => {
  act(() => root?.unmount());
  host?.remove();
  root = undefined; host = undefined;
});
const click = (node: Element) => act(() => {
  node.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
});
const button = (text: string) =>
  [...host!.querySelectorAll('button')].find(b => b.textContent?.trim() === text)!;

const algo = (id: string, over: Partial<Algorithm> = {}): Algorithm => ({
  id, kind: 'condition', name: `${id} 조건`, desc: `${id} 설명`, tag: '', group: '추세',
  computable: true, evidence: null, exit: null, matched_count: 0, unknown_count: 0,
  isCore: false, axis: 'trend', ...over,
});
const stock = (over: Partial<ScreenStock> = {}): ScreenStock => ({
  code: '000010', name: '가나', market: 'KOSPI', price: 10000, pct_change: 1,
  volume_rank: 1, market_cap_rank: 1, score: 72, verdict: '매수', stage: 3,
  stage_name: '상승', stage_sub: '', matched: [], unknown: [], core_parts: {},
  votes24: { buy_dominant: true }, masters: { buy_dominant: true, representative: '매수' },
  plan: null, checklist: [], supports: [], resistances: [], exclusions: [], judges: [],
  base_date: '2027-01-02', intraday_excluded: false, bars_source: 'chart', missing_inputs: [],
  ...over,
});

describe('5축 충족률', () => {
  it('unknown은 분모에서 빼고 분모 0이면 확인 불가다', () => {
    const algorithms = [
      algo('R1', { axis: 'trend' }), algo('P01', { axis: 'trend' }), algo('K01', { axis: 'trend' }),
      algo('K23', { axis: 'flow' }), algo('K50', { axis: 'risk' }),
    ];
    const conditions = conditionsFor(
      stock({ matched: ['R1', 'K50'], unknown: ['K01', 'K23'] }), algorithms);
    const rates = Object.fromEntries(axisRates(conditions).map(r => [r.axis, r.rate]));
    expect(rates.trend).toBe(50);       // 충족 1 / (충족 1 + 미충족 1), unknown 제외
    expect(rates.flow).toBeNull();      // 분모 0
    expect(rates.risk).toBe(100);
    expect(rates.momentum).toBeNull();
    expect(axisRates([]).every(r => r.rate === null)).toBe(true);
  });
});

describe('실측 차트', () => {
  const bars = Array.from({ length: 119 }, (_, i) => ({
    date: `2026${String(1 + Math.floor(i / 28)).padStart(2, '0')}${String(1 + i % 28).padStart(2, '0')}`,
    close: 10000 + i * 10,
    volume: i === 118 ? null : i === 117 ? 0 : 1000 + i,
  }));

  it('MA60은 선행 봉을 써서 60일 화면 첫 지점부터 그려진다', () => {
    const ma60 = movingAverage(bars, 60);
    expect(ma60).toHaveLength(119);
    expect(ma60[58]).toBeNull();
    expect(ma60[59]).not.toBeNull();
    // 표시 구간(마지막 60봉) 전체에 MA60 값이 있다.
    expect(ma60.slice(-60).every(v => v != null)).toBe(true);
    expect(movingAverage(bars.slice(0, 30), 60).every(v => v === null)).toBe(true);
  });

  it('종가선·거래량·MA 토글·기간·계획선·지지선과 결측 구분', () => {
    mount(<DetailPriceChart bars={bars}
      prices={{ entry: 11000, stop: 10500, target: 12000, chaseLimit: null }}
      support={10200} planEnabled={false} referenceLabel="참고 구간(만료)" />);
    const text = host!.textContent!;
    expect(text).toContain('참고선');
    expect(text).toContain('지지');
    expect(text).toContain('진입');
    // 마지막 봉 거래량 결측은 미제공, 실제 0과 구분한다.
    expect(text).toContain('거래량 미제공');
    expect(host!.querySelectorAll('[data-volume="0"]')).toHaveLength(1);
    expect(host!.querySelectorAll('[data-volume]')).toHaveLength(59); // 60봉 중 결측 1봉 제외
    // MA 토글을 끄면 선이 사라진다.
    expect(host!.querySelector('[data-ma="60"]')).not.toBeNull();
    click(button('MA60'));
    expect(host!.querySelector('[data-ma="60"]')).toBeNull();
    // 기간 전환
    click(button('20일'));
    expect(host!.querySelectorAll('[data-volume]').length).toBeLessThanOrEqual(20);
    click(button('5일'));
    expect(text).not.toContain('추세선');
  });

  it('봉이 없으면 확인 불가 사유를 표시한다', () => {
    const html = renderToStaticMarkup(<DetailPriceChart bars={[]} reason="일봉 데이터 없음" />);
    expect(html).toContain('확인 불가');
    expect(html).toContain('일봉 데이터 없음');
  });
});

describe('계산기', () => {
  const prices = { entry: 10000, stop: 9500, target: 11000, chaseLimit: null };
  it('빈 입력에서 시작하고 기본 시드가 없다', () => {
    mount(<PlanCalculator prices={prices} enabled validityLabel="유효" />);
    const input = host!.querySelector('input')!;
    expect(input.value).toBe('');
    expect(host!.textContent).not.toContain('예상 손실액');
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, '1000000');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(host!.textContent).toContain('100주');
    expect(host!.textContent).toContain('50,000원');   // 예상 손실 100 × 500
    expect(host!.textContent).toContain('100,000원');  // 예상 이익 100 × 1000
    expect(host!.textContent).toContain('수수료·세금 제외');
  });

  it('만료·차단·보류로 바뀌면 입력이 꺼지고 이전 결과가 제거된다', () => {
    mount(<PlanCalculator prices={prices} enabled validityLabel="유효" />);
    const input = host!.querySelector('input')!;
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, '1000000');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(host!.textContent).toContain('예상 손실액');
    rerender(<PlanCalculator prices={prices} enabled={false} validityLabel="신규 공시 미검토" />);
    expect(host!.querySelector('input')!.disabled).toBe(true);
    expect(host!.textContent).not.toContain('예상 손실액');
    expect(host!.textContent).toContain('신규 공시 미검토');
  });
});

describe('Bulls/Bears', () => {
  it('3슬롯을 유지하고 부족하면 추가 근거 없음을 정직하게 표시한다', () => {
    const html = renderToStaticMarkup(
      <BullBearSection bulls={['필수 조건 충족 · R1']} bears={[]} />);
    expect(html).toContain('Bulls');
    expect(html).toContain('Bears');
    expect(html.match(/확인 가능한 추가 근거 없음/g)).toHaveLength(5);
  });
  it('조회 실패는 빈 근거와 구분한다', () => {
    const html = renderToStaticMarkup(<BullBearSection reason="찬반 근거 조회 실패" />);
    expect(html).toContain('확인 불가');
    expect(html).toContain('찬반 근거 조회 실패');
  });
});

describe('조건 탐색', () => {
  const algorithms = [
    algo('R1', { isCore: true, name: '저점 반전', group: '핵심 조합' }),
    algo('R5', { isCore: true, name: '신저가 반등', group: '핵심 조합' }),
    algo('K23', { name: '외국인 5일 연속 순매수', group: '수급', axis: 'flow' }),
    algo('K30', { name: 'RSI 눌림', group: '지표', axis: 'momentum' }),
  ];
  const conditions = conditionsFor(stock({ matched: ['R1', 'K23'], unknown: ['K30'] }), algorithms);

  it('기본은 필수 조건이며 충족·미충족을 동시에 보여 준다', () => {
    mount(<ConditionSection conditions={conditions} stock={stock()} />);
    expect(host!.textContent).toContain('저점 급락 반전');
    expect(host!.textContent).toContain('신저가 반등');
    expect(host!.textContent).not.toContain('외국인 5일 연속 순매수');
    // 카테고리 탭과 전체·검색으로 80개 전체에 접근한다. 탭에 개수는 없다.
    click(button('전체'));
    expect(host!.textContent).toContain('외국인 5일 연속 순매수');
    expect(host!.textContent).toContain('확인 불가');
    click(button('수급'));
    expect(host!.textContent).toContain('외국인 5일 연속 순매수');
    expect(host!.textContent).not.toContain('저점 급락 반전');
    const search = host!.querySelector('input[type="search"]')!;
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(search, 'K30');
      search.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(host!.textContent).not.toContain('외국인 5일 연속 순매수');
    click(button('전체'));
    expect(host!.textContent).toContain('상대강도지수(RSI) 40~65');
    expect(host!.textContent).not.toMatch(/\d+\/\d+ 충족|필터 \d/);
  });
});

describe('통합 판정', () => {
  it('입장 분류는 미분류를 임의로 바꾸지 않는다', () => {
    expect(stanceOf('매수')).toBe('긍정');
    expect(stanceOf('매도')).toBe('부정');
    expect(stanceOf('중립')).toBe('중립');
    expect(stanceOf('유보')).toBe('유보');
    expect(stanceOf('알 수 없는 문구')).toBeNull();
  });

  it('결론 요약이 먼저, 거장·전문가 구분과 입장 필터(카운트 없음)', () => {
    const panel = {
      generated_at: '2027-01-02T14:30:00+09:00',
      summary: '결론은 분할 접근입니다.', risks: '과열', agreement: '추세 일치',
      disagreement: '시점 이견', fundamentalsInjected: true,
      masters: [{ name: '거장갑', verdict: '매수', reason: '저평가 근거' }],
      experts: [{ name: '전문가을', verdict: '매도', reason: '수급 약화 근거' }],
    };
    mount(<JudgmentSection
      ai={{ panel, pick: null, llmJudgments: [], now: Date.parse('2027-01-02T15:00:00+09:00') }}
      technical={{ stock: stock({
        judges: [{ no: 1, name: '규칙병', group: '판정단', verdict: '중립', confidence: 50, reason: '규칙 근거' }],
      }), screen: null, matches: [], showStrategy: false, now: Date.parse('2027-01-02T15:00:00+09:00') }}
      validity={{ status: 'pending', label: '판정 대기 중', tone: '', resultStatus: 'pending',
        blocked: false, hasDataError: false, held: false, expired: false,
        planEnabled: false, referenceLabel: '참고 구간 상단' }}
    />);
    const text = host!.textContent!;
    expect(text.indexOf('결론 요약')).toBeLessThan(text.indexOf('거장 의견'));
    expect(text).toContain('결론은 분할 접근입니다.');
    expect(text.indexOf('거장 의견')).toBeLessThan(text.indexOf('전문가 의견'));
    expect(text).toContain('거장갑');
    expect(text).toContain('전문가을');
    // 입장 필터에 카운트가 없다.
    for (const label of ['전체', '긍정', '중립', '부정', '유보']) expect(button(label)).toBeTruthy();
    click(button('부정'));
    expect(host!.textContent).not.toContain('거장갑');
    expect(host!.textContent).toContain('전문가을');
    click(button('전체'));
    // 규칙 탭
    click(button('규칙'));
    expect(host!.textContent).toContain('규칙병');
    // AI 탭 패널은 숨겨진다(앵커 대상은 유지).
    const aiPanel = [...host!.querySelectorAll('div[hidden]')];
    expect(aiPanel.some(node => node.textContent?.includes('거장갑'))).toBe(true);
  });
});

describe('공시·뉴스', () => {
  it('중요도·원문 미확인·금액 미제공과 evidence 병합', () => {
    const sections = {
      disclosure: { fetched_at: '2027-01-02T14:00:00+09:00', data: [{
        title: '유상증자결정', date: '2027-01-02', source: 'DART', url: 'https://example.com/a',
        original: false, clauses: [], importance: '자본조달', amount: null,
      }] },
      news: { fetched_at: '2027-01-02T14:00:00+09:00', data: [{
        title: '공급계약 체결', date: '2027-01-02', source: '언론', url: null,
        original: true, clauses: ['계약 본문'], sentiment: '긍정',
      }] },
    };
    const html = renderToStaticMarkup(<DocumentsSection sections={sections} evidence={[{
      kind: 'disclosure', title: '유상증자결정', url: 'https://example.com/a',
      published_at: '2027-01-02T09:00:00+09:00', source: 'DART',
      section: '발행', clause: '신주 발행 조항', impact: '희석 우려',
    }]} />);
    expect(html).toContain('중요 공시');
    expect(html).toContain('자본조달');
    expect(html).toContain('원문 미확인');
    expect(html).toContain('금액 미제공');
    expect(html).toContain('긍정');
    // 같은 문서는 한 번만, evidence 근거는 병합된다.
    expect(html.match(/유상증자결정/g)).toHaveLength(1);
    expect(html).toContain('신주 발행 조항');
    expect(html).toContain('희석 우려');
  });
});

describe('렌더 헬퍼', () => {
  it('createElement 경로도 동작한다', () => {
    expect(renderToStaticMarkup(createElement(BullBearSection, { bulls: [], bears: [] })))
      .toContain('확인 가능한 추가 근거 없음');
  });
});

it('전략 출처 앵커로 들어오면 규칙 탭을 연다', () => {
  window.history.replaceState(null, '', '#strategy-reason');
  try {
    mount(<JudgmentSection
      ai={{ panel: null, pick: null, llmJudgments: [], now: Date.parse('2027-01-02T15:00:00+09:00') }}
      technical={{ stock: stock(), screen: null, matches: [], showStrategy: true,
        now: Date.parse('2027-01-02T15:00:00+09:00') }}
      validity={{ status: 'pending', label: '판정 대기 중', tone: '', resultStatus: 'pending',
        blocked: false, hasDataError: false, held: false, expired: false,
        planEnabled: false, referenceLabel: '참고 구간 상단' }}
    />);
    const strategy = host!.querySelector('#strategy-reason')!;
    expect(strategy.closest('div[hidden]')).toBeNull();
  } finally {
    window.history.replaceState(null, '', '#');
  }
});
