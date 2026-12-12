import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import FearGreedGauge from '@/components/FearGreedGauge';
import TopNav from '@/components/TopNav';
import MarketPhaseIndicator, { WeeklyActionBanner, marketBrief } from '@/components/MarketPhaseIndicator';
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

  it('장세와 시황 설명은 시장 지표 줄 아래 별도 줄에 둔다', () => {
    const html = renderToStaticMarkup(createElement(TopNav, {
      marketIndices: {
        KOSPI: { label: '코스피', value_display: '5,064.32', change_display: '-5.36%', direction: 'down' },
      },
      generatedAtDisplay: '',
      marketPhase: PHASE,
    }));

    const navEnd = html.indexOf('</nav>');
    expect(html.indexOf('코스피')).toBeLessThan(navEnd);
    expect(html.indexOf('하락 국면')).toBeGreaterThan(navEnd);
    expect(html).toContain('aria-label="KOSPI 장세와 시황"');
    expect(html).toContain('주간 판단');
  });

  it('장세 값으로 지수 위치, 장세 흐름, 주간 판단 시황 문장을 만든다', () => {
    const lines = marketBrief(PHASE);

    expect(lines.map((l) => l.label)).toEqual(['지수 위치', '장세 흐름', '주간 판단']);
    expect(lines[0].text).toBe(
      'KOSPI는 1년 고점보다 44.4% 낮은 5,064.32 수준이에요. '
      + '최근 20거래일 동안 4.3% 내렸고, 20일선(5,101)과 60일선(5,759) 아래에 있어요.',
    );
    expect(lines[1].text).toContain('7월 8일부터 107거래일째 하락 국면이에요.');
    expect(lines[1].text).toContain('과거 하락 국면 31번은 보통 67거래일 이어졌고, 지금은 그중 74%보다 길어서 후반으로 봐요.');
    expect(lines[1].text).toContain('세부 장세는 12월 1일부터 9거래일째 지속하락장이에요.');
    expect(lines[1].text).toContain('전환 신호: 반등 시도 신호 (종가가 20일선 위이고 20일 수익률 +4.0%).');
    // 2026-12-11 은 금요일이라 이번 주 주봉이 확정된 것으로 쓴다
    expect(lines[2].text).toBe(
      '지난주 KOSPI 주봉이 지속하락장으로 끝나서 이번 주는 신규 매수를 쉬는 주예요. '
      + '이번 주 주봉은 지속하락장으로 끝나서 다음 주는 신규 매수를 쉬어요. '
      + '과거 같은 주봉 장세였던 400주 가운데 다음 주에 오른 주는 48%로, 전체 평균 56%보다 낮았어요.',
    );
  });

  it('주 중간에는 이번 주 주봉을 잠정으로 쓰고 받침에 맞춰 조사를 고른다', () => {
    const buy = { rest: false, label: '매수 가능' as const, basis: '' };
    const data: MarketPhaseSnapshot = {
      ...PHASE,
      asof: '2027-01-06',
      cycle: { ...PHASE.cycle, label: '상승', start: '2026-12-20' },
      stage: { ...PHASE.stage, label: '횡보', progress: null, history_median_days: null },
      signals: [],
      metrics: { close: 5200, return_20d_pct: 2.5, drawdown_1y_pct: -0.2, ma20: 5100, ma60: 5300 },
      weekly: {
        ...PHASE.weekly!,
        label: '횡보', prev_label: '급락장', asof: '2027-01-06',
        action: buy,
        next_week: { ...PHASE.weekly!.next_week, action: buy, bias: '평균 수준', up_ratio: 55.0 },
      },
    };

    const [pos, flow, week] = marketBrief(data);

    expect(pos.text).toBe(
      'KOSPI는 1년 고점 근처인 5,200.00 수준이에요. '
      + '최근 20거래일 동안 2.5% 올랐고, 20일선(5,100) 위, 60일선(5,300) 아래에 있어요.',
    );
    expect(flow.text).toContain('2026년 12월 20일부터');
    expect(flow.text).toContain('세부 장세는 2026년 12월 1일부터 9거래일째 횡보예요. 횡보는 급등락도 뚜렷한 추세도 없는 구간이에요.');
    expect(flow.text).not.toContain('과거 횡보');
    expect(week.text).toContain('지난주 KOSPI 주봉은 급락장이었지만, 쉬기 규칙은 지속하락장 다음 주에만 적용해서 이번 주는 매수 가능한 주예요.');
    expect(week.text).toContain('이번 주 주봉은 지금까지 횡보라, 이대로 끝나면 다음 주는 매수 가능한 주예요.');
    expect(week.text).toContain('전체 평균 56%와 비슷했어요.');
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
