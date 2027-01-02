import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import UnifiedDetail, { type UnifiedDetailProps } from '@/components/UnifiedDetail';
import type { Panel } from '@/lib/api';
import type { ScreenData, ScreenStock } from '@/types/judge-screen';
import type { MusePick } from '@/types/muse-results';

const NOW = Date.parse('2027-01-02T15:00:00+09:00');

function panel(): Panel {
  const opinions = (verdicts: string[]) =>
    verdicts.map((verdict, i) => ({ name: `위원${i + 1}`, verdict, reason: `${verdict} 근거 설명` }));
  return {
    generated_at: '2027-01-02T14:30:00+09:00',
    summary: '상승 추세가 유효합니다. 다만 과열 구간이라 추격은 피해야 합니다.',
    risks: '단기 과열',
    agreement: '추세 방향 일치',
    disagreement: '진입 시점 이견',
    masters: opinions([...Array(8).fill('매수'), ...Array(3).fill('중립'), '매도']),
    experts: opinions([...Array(6).fill('매수'), ...Array(4).fill('중립'), ...Array(2).fill('유보')]),
    fundamentalsInjected: false,
  };
}

function stock(code: string): ScreenStock {
  return {
    code, name: '테스트종목', market: 'KOSPI', price: 10000, pct_change: 1.2,
    volume_rank: 10, market_cap_rank: 20, score: 72, verdict: '매수 우세',
    stage: 3, stage_name: '상승', stage_sub: '추세 지속',
    matched: ['a1', 'a2'], unknown: ['a3'],
    core_parts: { a1: [{ label: '거래량 증가', ok: true }, { label: '돌파 확인', ok: null }] },
    votes24: { buy_dominant: true }, masters: { buy_dominant: true, representative: '매수' },
    plan: null, checklist: [{ label: '추세 확인', ok: true }],
    supports: [{ price: 9500, strength: 60 }], resistances: [{ price: 11000, strength: 40 }],
    metrics: { close: 10000, ma5: 9900, ma20: 9600, ma60: 9200, rsi: 61.5, volRatio: 1.4 },
    breakout_line: 9800, exclusions: [], judges: [], base_date: '2027-01-02',
    intraday_excluded: false, bars_source: 'chart', missing_inputs: [],
  };
}

function screen(code: string): ScreenData {
  const algo = (id: string, name: string) => ({
    id, kind: 'condition' as const, name, desc: `${name} 설명`, tag: '', group: '추세',
    computable: true, evidence: null, exit: null, matched_count: 1, unknown_count: 0, isCore: id === 'a1',
    axis: 'trend' as const,
  });
  return {
    status: 'ok', schema_version: '1', generated_at: '2027-01-02T14:00:00+09:00',
    universe: { definition: '테스트', count: 100, intersection_count: 90, excluded_count: 10, excluded: { etf: 5, preferred: 2, spac: 1, low_price: 2 }, partial: false },
    algorithms: [algo('a1', '거래량 돌파'), algo('a2', '이동평균 정배열'), algo('a3', '수급 확인'), algo('a4', '과열 회피')],
    stocks: [stock(code)], failed: [],
  };
}

function pick(code: string): MusePick {
  return {
    rank: 3, code, name: '테스트종목', reason: '추세와 수급이 함께 개선됐습니다.',
    counter: '단기 과열 가능성', price: 10000, pct_change: 1.2, score: 72,
    stage: '상승', core_matches: ['거래량 돌파'], filter_passed: true,
  };
}

const flow = {
  fetched_at: '2027-01-02T14:00:00+09:00',
  data: [1, 2, 3, 4, 5].map(day => ({
    date: `2026122${day}`, foreign: 100, institution: -50, individual: 20,
  })),
};
const saved = {
  chart: { fetched_at: '2027-01-02T14:00:00+09:00', data: [{ date: '20270102', close: 10000, volume: 12345 }] },
  flow,
  disclosure: { fetched_at: '2027-01-02T14:00:00+09:00', data: [{ title: '주요 공시', date: '2027-01-02', source: 'DART', url: null, original: true, clauses: ['공시 본문'] }] },
  news: { fetched_at: '2027-01-02T14:00:00+09:00', data: [{ title: '주요 뉴스', date: '2027-01-02', source: '언론', url: null, original: false, clauses: ['뉴스 본문'] }] },
};

const representative = {
  source: 'universe' as const, timeframe: '1d', style: 'swing' as const, passed: true,
  rejectReasons: [], confidence: 68, priceConfidence: 62, reason: '추세 유효', stateSummary: '상태',
  prices: { entry: 9900, stop: 9400, target: 11200, chaseLimit: 10300 },
  inputPrice: 9800, inputAsOf: '2027-01-02T14:20:00+09:00',
  judgedAt: '2027-01-02T14:30:00+09:00', expiresAt: '2027-01-05T15:30:00+09:00',
  resultStatus: 'valid' as const, hasDataError: false, expired: false, delayed: false,
  held: false, heldAt: null, unreviewedDisclosures: [],
  disclosureStatus: 'reflected' as const, fundamentalsInjected: false,
};
const finalValue = {
  version: 1, passed: true, confidence: 68, score: null,
  prices: { entry: 9900, stop: 9400, target: 11200, chaseLimit: 10300 },
  priceOrigin: 'llm' as const, priceAsOf: '2027-01-02T14:30:00+09:00', valueOrigin: 'llm',
  representativeLinked: true, reason: '추세 유효',
  judgedAt: '2027-01-02T14:30:00+09:00', expiresAt: '2027-01-05T15:30:00+09:00',
  expired: false, pricesValid: true,
};
const quoteSnapshot = (price: number) => ({
  price, changePct: 1.2, asOf: '2027-01-02T14:59:00+09:00', session: 'regular' as const,
  source: 'live_quote' as const, timeBasis: 'observed' as const, afterHours: null, nxt: null,
});

// ETF: panel 대기, 최종10 아님, 기술 분석 결과 없음, 전략 없음
const etf: UnifiedDetailProps = {
  quoteSnapshot: quoteSnapshot(15230),
  ai: { panel: null, pick: null, pickReason: 'AI 최종 10에 선정되지 않음', llmJudgments: [], llmReason: 'LLM 전략별 판정 없음', now: NOW },
  technical: { stock: null, screen: null, stockReason: '현재 기술 분석 결과에 없음', matches: [], showStrategy: false, strategyReason: '현재 확인된 전략 신호 없음', now: NOW },
  sections: {}, saved, bullBearReason: '찬반 근거 조회 실패',
};

// 일반 종목: 전략 신호 + 기술 분석 있음, panel 조회 실패, 최종10 아님
const general: UnifiedDetailProps = {
  quoteSnapshot: quoteSnapshot(10000),
  ai: {
    panel: undefined, pick: null, pickReason: 'AI 최종 10에 선정되지 않음',
    representative, finalValue,
    llmJudgments: [{
      source: 'strategy', strategy: 'breakout', timeframe: '1d', style: 'swing', passed: true,
      rejectReasons: [], prices: null, winProb: 60, action: 'enter_now', excludeCode: null,
      reason: '돌파 확인', stateSummary: '추세 상승',
      inputPrice: 9800, inputAsOf: '2027-01-02T14:20:00+09:00',
      judgedAt: '2027-01-02T14:30:00+09:00', expiresAt: '2027-01-05T15:30:00+09:00',
      resultStatus: 'valid', hasDataError: false, expired: false, delayed: false,
      held: false, heldAt: null, unreviewedDisclosures: [],
      disclosureStatus: 'unknown', fundamentalsInjected: false,
    }],
    now: NOW,
  },
  technical: {
    stock: stock('078600'), screen: screen('078600'),
    matches: [{
      strategy: { id: 'breakout', label: '돌파 전략', timeframe: '1d' },
      signalStrength: 81.5, opportunityScore: null, opportunityFactors: null,
      signalComponents: [
        { key: 'vol', label: '거래량', status: 'ok', value: '1.4배' },
        { key: 'rsi', label: 'RSI', status: 'warn', value: '61.5' },
      ],
      signalStatus: 'VALID',
    }],
    showStrategy: true, now: NOW,
  },
  sections: {}, saved,
  bulls: ['필수 조건 충족 · 거래량 돌파'], bears: ['필수 조건 미충족 · 수급 확인'],
};

// AI 최종 10: 전부 있음, 전략 신호 없음
const final10: UnifiedDetailProps = {
  quoteSnapshot: quoteSnapshot(10000),
  ai: { panel: panel(), pick: pick('089590'), pickGeneratedAt: '2027-01-02T14:30:00+09:00', representative, finalValue, llmJudgments: general.ai.llmJudgments, now: NOW },
  technical: { stock: stock('089590'), screen: screen('089590'), matches: [], showStrategy: false, strategyReason: '현재 확인된 전략 신호 없음', now: NOW },
  sections: {}, saved,
  bulls: ['필수 조건 충족 · 거래량 돌파'], bears: [],
};

const render = (props: UnifiedDetailProps) => renderToStaticMarkup(createElement(UnifiedDetail, props));
const attr = (html: string, name: string) => [...html.matchAll(new RegExp(`${name}="([^"]+)"`, 'g'))].map(m => m[1]);
const headings = (html: string, tag: string) =>
  [...html.matchAll(new RegExp(`<${tag}[^>]*>([^<]+)</${tag}>`, 'g'))].map(m => m[1].trim());

const fixtures = [['ETF 462900', etf], ['일반 078600', general], ['최종10 089590', final10]] as const;

describe('종목 상세 통합 영역', () => {
  it.each(fixtures)('%s: 영역·카드·항목이 고정 순서로 모두 있다', (_label, props) => {
    const html = render(props);
    expect(attr(html, 'data-section')).toEqual(
      ['summary', 'chart', 'bull-bear', 'judgment', 'conditions', 'documents']);
    expect(headings(html, 'h2')).toEqual(
      ['요약', '차트·계산기', '찬반 근거', '통합 판정', '조건', '공시·뉴스']);
    expect(attr(html, 'data-card')).toEqual(['tech-score', 'price-range', 'flow-5d', 'axis-rates']);
    expect(attr(html, 'data-item')).toEqual([
      'price-chart', 'plan-calculator', 'flow',
      'bulls', 'bears',
      'judgment-conclusion', 'judgment-opinions', 'ai-plan', 'ai-pick', 'llm-judgments',
      'tech-stats', 'strategy-reason',
      'condition-explorer',
      'disclosure', 'news',
    ]);
    for (const chart of ['score-gauge', 'price-range', 'flow-bars']) {
      expect(attr(html, 'data-chart')).toContain(chart);
    }
    expect(attr(html, 'data-chart')).not.toContain('condition-heatmap');
    expect(attr(html, 'data-chart')).not.toContain('verdict-distribution');
    expect(attr(html, 'data-chart').filter(chart => chart === 'score-gauge')).toHaveLength(1);
    expect(attr(html, 'data-chart').filter(chart => chart === 'price-range')).toHaveLength(1);
    expect(attr(html, 'data-chart').filter(chart => chart === 'price-chart')).toHaveLength(1);
  });

  it('세 fixture의 항목 집합과 순서가 동일하다', () => {
    const structures = fixtures.map(([, props]) => {
      const html = render(props);
      return [attr(html, 'data-section'), attr(html, 'data-card'), attr(html, 'data-item'), headings(html, 'h2')];
    });
    expect(structures[1]).toEqual(structures[0]);
    expect(structures[2]).toEqual(structures[0]);
  });

  it('ETF: 없는 항목은 같은 틀에 확인 불가와 이유를 표시한다', () => {
    const html = render(etf);
    expect(html).toContain('확인 불가');
    expect(html).toContain('분석 대기 중');
    expect(html).toContain('AI 최종 10에 선정되지 않음');
    expect(html).toContain('현재 기술 분석 결과에 없음');
    expect(html).toContain('현재 확인된 전략 신호 없음');
    expect(html).toContain('거장 의견');
    expect(html).toContain('전문가 의견');
    expect(html).not.toContain('verdict-distribution');
  });

  it('panel 조회 실패도 항목 틀을 유지하고 이유를 구분한다', () => {
    const html = render(general);
    expect(html).toContain('조회 실패');
    expect(html).not.toContain('verdict-distribution');
  });

  it('최종10: 분포 없이 게이지·가격 구간·수급 합계 수치가 나온다', () => {
    const html = render(final10);
    expect(html).not.toMatch(/매수 8|중립 3|판정 분포/);
    expect(html).toContain('재무 미반영');
    expect(html).toContain('입력 기준가');
    expect(html).toContain('72');
    expect(html).toContain('손절');
    expect(html).toContain('9,400');
    expect(html).toContain('진입');
    expect(html).toContain('9,900');
    expect(html).toContain('목표');
    expect(html).toContain('11,200');
    // 수급 5일 합계: 외국인 +500, 기관 -250, 개인 +100
    expect(html).toContain('+500');
    expect(html).toContain('-250');
    expect(html).toContain('+100');
    // 결론 요약이 통합 판정 맨 앞에 온다. 상단 4칸에는 종합 판정 카드가 없다.
    expect(html).toContain('결론 요약');
    expect(html).toContain('상승 추세가 유효합니다. 다만 과열 구간이라 추격은 피해야 합니다.');
    expect(html.indexOf('결론 요약')).toBeLessThan(html.indexOf('거장 의견'));
    expect(html.indexOf('거장 의견')).toBeLessThan(html.indexOf('전문가 의견'));
    // 5축 충족률 카드
    expect(html).toContain('5축 조건 충족률');
    expect(html).toContain('추세');
    // 계산기는 빈 입력으로 시작한다.
    expect(html).toMatch(/투자금[^<]*<input[^>]*value=""/);
    // Bulls/Bears 슬롯
    expect(html).toContain('필수 조건 충족 · 거래량 돌파');
    expect(html).toContain('확인 가능한 추가 근거 없음');
  });

  it('전략 선정 근거는 통합 판정 규칙 탭 근거에, 조건은 조건 섹션에 있다', () => {
    const html = render(general);
    const judgment = html.slice(html.indexOf('data-section="judgment"'), html.indexOf('data-section="conditions"'));
    expect(judgment).toContain('전략 선정 근거');
    expect(judgment).toContain('돌파 전략');
    const conditions = html.slice(html.indexOf('data-section="conditions"'), html.indexOf('data-section="documents"'));
    expect(conditions).toContain('필수 조건');
    expect(conditions).toContain('거래량 돌파');
    expect(conditions).not.toMatch(/충족 2|확인 불가 1|미충족 1/);
    expect(html).not.toContain('condition-heatmap');
  });

  it.each(fixtures)('%s: 상세 텍스트는 전부 접혀 있다', (_label, props) => {
    const html = render(props);
    expect(html).not.toContain('<details open');
    expect(html).toContain('<details');
  });
});
