import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import FearGreedGauge from '@/components/FearGreedGauge';
import TopNav from '@/components/TopNav';
import MarketPhaseIndicator, { WeeklyActionBanner } from '@/components/MarketPhaseIndicator';
import VKospiIndicator from '@/components/VKospiIndicator';
import type { FearGreedSnapshot, MarketPhaseSnapshot, VKospiSnapshot } from '@/types/signal';

const PHASE: MarketPhaseSnapshot = {
  asof: '2026-12-11',
  cycle: {
    label: '하락', start: '2026-07-08', days: 107,
    history_count: 31, history_median_days: 67, percentile: 74.2, progress: '후반',
  },
  stage: {
    label: '지속하락장', start: '2026-12-01', days: 9,
    history_count: 56, history_median_days: 30, percentile: 16.1, progress: '초입',
  },
  weekly: {
    label: '지속하락장', prev_label: '지속하락장', week_start: '2026-12-07', asof: '2026-12-11', weeks: 2,
    action: { rest: true, label: '신규 매수 쉬기', basis: '지난주 지속하락장' },
    next_week: { action: { rest: true, label: '신규 매수 쉬기', basis: '이번 주 지속하락장' }, up_ratio: 48.0, mean_return_pct: -0.29, samples: 400, base_up_ratio: 55.8, bias: '하락 우위' },
  },
  signals: [
    { code: 'rebound_attempt', label: '반등 시도 신호', detail: '종가가 20일선 위이고 20일 수익률 +4.0%' },
  ],
  metrics: { close: 5064.32, return_20d_pct: -4.28, drawdown_1y_pct: -44.44, ma20: 5101.32, ma60: 5758.57 },
  history_from: '2000-01-04',
  status: 'informational',
};

describe('정보용 시장 심리 지표', () => {
  it('F&G가 매수 판단에 반영되지 않는 정보용 지표임을 표시한다', () => {
    const data: FearGreedSnapshot = {
      score: 42,
      label: 'Fear',
      components: { momentum: 40, breadth: 35, volatility: 51 },
      history: [],
      status: 'informational',
    };

    const html = renderToStaticMarkup(createElement(FearGreedGauge, { data }));

    expect(html).toContain('정보용');
    expect(html).toContain('매수 판단 미반영');
  });

  it('V-KOSPI를 F&G와 분리하고 방향성 지표가 아님을 표시한다', () => {
    const data: VKospiSnapshot = {
      value: 35.2,
      change_pct: 2.1,
      asof: '2026-07-15',
      percentile_90d: 88.9,
      status: 'informational',
    };

    const html = renderToStaticMarkup(createElement(VKospiIndicator, { data }));

    expect(html).toContain('V-KOSPI');
    expect(html).toContain('35.20');
    expect(html).toContain('+2.10%');
    expect(html).toContain('90일 88.9%');
    expect(html).toContain('방향성 지표가 아님');
    expect(html).toContain('매수 판단 미반영');
  });

  it('상단에 1D/1H HMM 국면 대신 KOSPI 장세를 F&G와 함께 표시한다', () => {
    const fearGreed: FearGreedSnapshot = {
      score: 42,
      label: 'Fear',
      components: { momentum: 40, breadth: 35, volatility: 51 },
      history: [
        { date: '2026-07-14', score: 45 },
        { date: '2026-07-15', score: 42 },
      ],
      status: 'informational',
    };

    const html = renderToStaticMarkup(createElement(TopNav, {
      marketIndices: {},
      generatedAtDisplay: '',
      fearGreed,
      marketPhase: PHASE,
    }));

    expect(html).toContain('<svg');
    expect(html).toContain('하락 국면');
    expect(html).toContain('지속하락장');
    expect(html).not.toContain('NEUTRAL');
  });

  it('첫 줄에는 가격 지표만 두고 장세, F&G, V-KOSPI는 아래 별도 줄에 둔다', () => {
    const fearGreed: FearGreedSnapshot = {
      score: 33, label: 'Fear', components: { momentum: 40, breadth: 35, volatility: 51 }, history: [], status: 'informational',
    };
    const vKospi: VKospiSnapshot = { value: 49.54, change_pct: 5.2, asof: '2026-12-11', percentile_90d: 42.2, status: 'informational' };
    const html = renderToStaticMarkup(createElement(TopNav, {
      marketIndices: {
        KOSPI: { label: '코스피', value_display: '5,064.32', change_display: '-5.36%', direction: 'down' },
      },
      generatedAtDisplay: '',
      marketPhase: PHASE,
      fearGreed,
      vKospi,
    }));

    const navEnd = html.indexOf('</nav>');
    expect(html.indexOf('코스피')).toBeLessThan(navEnd);
    expect(html.indexOf('하락 국면')).toBeGreaterThan(navEnd);
    expect(html.indexOf('F&amp;G')).toBeGreaterThan(navEnd);
    expect(html.indexOf('V-KOSPI')).toBeGreaterThan(navEnd);
    expect(html).toContain('aria-label="KOSPI 장세와 시장 심리"');
    expect(html).not.toContain('주간 판단');
  });

  it('KOSPI 장세의 큰 흐름, 세부 장세, 진행도와 전환 신호를 표시한다', () => {
    const html = renderToStaticMarkup(createElement(MarketPhaseIndicator, { data: PHASE }));

    expect(html).toContain('하락 국면');
    expect(html).toContain('107일');
    expect(html).toContain('후반');
    expect(html).toContain('지속하락장');
    expect(html).toContain('9일');
    expect(html).toContain('초입');
    expect(html).toContain('반등 시도 신호');
    expect(html).toContain('종목 신호 점수에는 반영하지 않음');
  });

  it('이번 주 주봉 장세와 다음 주 과거 통계를 표시한다', () => {
    const html = renderToStaticMarkup(createElement(MarketPhaseIndicator, { data: PHASE }));

    expect(html).toContain('이번 주');
    expect(html).toContain('다음 주');
    expect(html).toContain('하락 우위');
    expect(html).toContain('상승 48%');
    expect(html).toContain('과거 같은 장세 400주 중 다음 주 상승 48%');
  });

  it('지난주 주봉으로 이번 주 매수 판단을, 이번 주 주봉으로 다음 주 예상을 표시한다', () => {
    const html = renderToStaticMarkup(createElement(MarketPhaseIndicator, { data: PHASE }));

    expect(html).toContain('신규 매수 쉬기');
    expect(html).toContain('주봉 지속하락장');
    expect(html).toContain('쉬기 예상');
    expect(html).toContain('이번 주 신규 매수 쉬기 (지난주 지속하락장)');
  });

  it('신호 목록 위에 쉬는 주와 매수 가능한 주의 안내를 구분해 표시한다', () => {
    const rest = renderToStaticMarkup(createElement(WeeklyActionBanner, { data: PHASE }));
    expect(rest).toContain('이번 주는 신규 매수를 쉬는 주예요');
    expect(rest).toContain('지수 ETF도 현금으로');

    const data: MarketPhaseSnapshot = {
      ...PHASE,
      weekly: { ...PHASE.weekly!, action: { rest: false, label: '매수 가능', basis: '지난주 상승장' } },
    };
    const buy = renderToStaticMarkup(createElement(WeeklyActionBanner, { data }));
    expect(buy).toContain('이번 주는 매수 가능한 주예요');
    expect(buy).toContain('지수 ETF를 들고 있는 쪽이 나았어요');
    expect(buy).not.toContain('쉬는 주');

    expect(renderToStaticMarkup(createElement(WeeklyActionBanner, { data: null }))).toBe('');
  });

  it('주봉이 상승장이면 매수 가능으로 표시한다', () => {
    const buy = { rest: false, label: '매수 가능' as const, basis: '지난주 상승장' };
    const data: MarketPhaseSnapshot = {
      ...PHASE,
      weekly: {
        ...PHASE.weekly!,
        label: '상승장',
        action: buy,
        next_week: { ...PHASE.weekly!.next_week, action: { ...buy, basis: '이번 주 상승장' } },
      },
    };

    const html = renderToStaticMarkup(createElement(MarketPhaseIndicator, { data }));

    expect(html).toContain('매수 가능');
    expect(html).toContain('매수 가능 예상');
    expect(html).not.toContain('신규 매수 쉬기');
  });

  it('주간 표본이 부족해 판정이 없으면 다음 주 표시를 생략한다', () => {
    const data: MarketPhaseSnapshot = {
      ...PHASE,
      weekly: { ...PHASE.weekly!, next_week: { ...PHASE.weekly!.next_week, bias: null } },
    };

    const html = renderToStaticMarkup(createElement(MarketPhaseIndicator, { data }));

    expect(html).toContain('이번 주');
    expect(html).not.toContain('하락 우위');
  });

  it('진행도를 판정할 이력이 없으면 진행도 표시를 생략한다', () => {
    const data: MarketPhaseSnapshot = {
      ...PHASE,
      cycle: { ...PHASE.cycle, progress: null, percentile: null },
      signals: [],
    };

    const html = renderToStaticMarkup(createElement(MarketPhaseIndicator, { data }));

    expect(html).toContain('107일');
    expect(html).not.toContain('후반');
    expect(html).not.toContain('반등 시도 신호');
  });
});
