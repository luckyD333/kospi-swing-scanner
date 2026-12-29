import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import FearGreedGauge from '@/components/FearGreedGauge';
import TopNav from '@/components/TopNav';
import MarketPhaseIndicator from '@/components/MarketPhaseIndicator';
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
  it('공포·탐욕 지수 상세에는 추이 차트와 다른 지수 비교만 표시한다', () => {
    const data: FearGreedSnapshot = {
      score: 42,
      label: 'Fear',
      components: { momentum: 40, breadth: 35, volatility: 51, trend: 21.2 },
      history: [
        { date: '2026-12-28', score: 49.2 },
        { date: '2026-12-29', score: 42 },
      ],
      peers: [
        { key: '10bagger', name: '10Bagger', url: 'https://10bagger.net/kospi-fear-and-greed', score: 50.6, label: '중립', asof: '2026-12-28' },
      ],
      status: 'informational',
    };

    const html = renderToStaticMarkup(createElement(FearGreedGauge, { data }));

    expect(html).toContain('최저 42, 최고 49.2');
    expect(html).toMatch(/SIG-BORA.*42.*공포.*12\/29.*href="https:\/\/10bagger\.net\/kospi-fear-and-greed".*10Bagger.*50\.6.*중립.*12\/28/);
    expect(html).not.toMatch(/시장 국면|변동성 역순위|매수 판단/);
  });

  it('코스피 변동성 지수를 공포·탐욕 지수와 분리하고 방향성 지표가 아님을 표시한다', () => {
    const data: VKospiSnapshot = {
      value: 35.2,
      change_pct: 2.1,
      asof: '2026-07-15',
      percentile_90d: 88.9,
      status: 'informational',
    };

    const html = renderToStaticMarkup(createElement(VKospiIndicator, { data }));

    expect(html).toContain('코스피 변동성 지수(VKOSPI)');
    expect(html).toContain('35.20');
    expect(html).toContain('+2.10%');
    expect(html).toContain('var(--gain)');
    expect(html).toContain('90일 88.9%');
    expect(html).toContain('방향성 지표가 아님');
    expect(html).toContain('매수 판단 미반영');
  });

  it('상단에 1D/1H HMM 국면 대신 코스피 장세를 공포·탐욕 지수와 함께 표시한다', () => {
    const fearGreed: FearGreedSnapshot = {
      score: 55.4,
      label: 'Greed',
      components: { momentum: 60, breadth: 55, volatility: 51.2 },
      history: [
        { date: '2026-12-10', score: 45 },
        { date: '2026-12-11', score: 55.4 },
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
    expect(html).toContain('55.4');
    expect(html).toContain('12/11');
    expect(html).toContain('하락 국면');
    expect(html).toContain('지속하락장');
    expect(html).not.toContain('NEUTRAL');
  });

  it('가격, 장세, 공포·탐욕 지수는 한 줄에 한 번만 표시하고 국고채는 제외한다', () => {
    const fearGreed: FearGreedSnapshot = {
      score: 33, label: 'Fear', components: { momentum: 40, breadth: 35, volatility: 51 }, history: [], status: 'informational',
    };
    const vKospi: VKospiSnapshot = { value: 49.54, change_pct: 5.2, asof: '2026-12-11', percentile_90d: 42.2, status: 'informational' };
    const html = renderToStaticMarkup(createElement(TopNav, {
      marketIndices: {
        kr_treasury_3y: { label: '국고채3Y', value_display: '3.55%', change_display: '-0.02', direction: 'down' },
        KOSPI: { label: '코스피', value_display: '5,064.32', change_display: '-5.36%', direction: 'down' },
      },
      generatedAtDisplay: '',
      marketPhase: PHASE,
      fearGreed,
      vKospi,
    }));

    expect(html).not.toContain('국고채3Y');
    expect(html.match(/>코스피</g)).toHaveLength(1);
    expect(html).toContain('popover="auto"');
    const row = html.replace(/<div [^>]*popover="auto"[\s\S]*?<\/div>/g, '');
    expect(row).toMatch(/<nav .*class="topnav-strip".*공포·탐욕 지수.*33.*지속하락장.*이번 주 매수 쉬기.*>코스피<.*코스피 변동성 지수\(VKOSPI\).*<\/nav>/);
    expect(row).not.toMatch(/후반|거래일|다음 주|SIG-BORA<\/strong>/);
  });

  it('변동성 경고는 좁은 화면에서 밀려나지 않도록 가격 지표보다 앞에 표시한다', () => {
    const html = renderToStaticMarkup(createElement(TopNav, {
      marketIndices: {
        KOSPI: { label: '코스피', value_display: '5,064.32', change_display: '-5.36%', direction: 'down' },
      },
      marketAxes: { '1d': { trend_score: 30, volatility_regime: 'CRISIS' } },
    }));

    expect(html).toMatch(/이벤트 장세.*코스피/);
  });

  it('코스피 장세의 큰 흐름, 세부 장세, 진행도와 전환 신호를 표시한다', () => {
    const html = renderToStaticMarkup(createElement(MarketPhaseIndicator, { data: PHASE }));

    expect(html).toContain('코스피 장세');
    expect(html).not.toContain('KOSPI');
    expect(html).toContain('하락 국면');
    expect(html).toContain('107거래일');
    expect(html).toContain('후반');
    expect(html).toContain('지속하락장');
    expect(html).toContain('9거래일');
    expect(html).toContain('초입');
    expect(html).toContain('과거 지속 기간');
    expect(html).toContain('반등 시도 신호');
    expect(html).toContain('종목 신호 점수에는 반영하지 않습니다');
  });

  it('이번 주 주봉 장세와 다음 주 과거 통계를 표시한다', () => {
    const html = renderToStaticMarkup(createElement(MarketPhaseIndicator, { data: PHASE }));

    expect(html).toContain('이번 주');
    expect(html).toContain('다음 주');
    expect(html).not.toContain('하락 우위');
    expect(html).toContain('과거 같은 장세 400주 중 다음 주 상승 48% · 전체 55.8%');
  });

  it('지난주 주봉으로 이번 주 매수 판단을, 이번 주 주봉으로 다음 주 예상을 표시한다', () => {
    const html = renderToStaticMarkup(createElement(MarketPhaseIndicator, { data: PHASE }));

    expect(html).toContain('신규 매수 쉬기');
    expect(html).toContain('주봉 지속하락장');
    expect(html).toContain('유지 시 다음 주 쉬기');
    expect(html).toContain('이번 주 신규 매수 쉬기 (지난주 지속하락장)');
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
    expect(html).toContain('유지 시 다음 주 매수 가능');
    expect(html).not.toContain('신규 매수 쉬기');
  });

  it('주간 표본이 부족하면 과거 상승 빈도를 생략한다', () => {
    const data: MarketPhaseSnapshot = {
      ...PHASE,
      weekly: { ...PHASE.weekly!, next_week: { ...PHASE.weekly!.next_week, bias: null } },
    };

    const html = renderToStaticMarkup(createElement(MarketPhaseIndicator, { data }));

    expect(html).toContain('이번 주');
    expect(html).not.toContain('과거 같은 장세');
  });

  it('진행도를 판정할 이력이 없으면 진행도 표시를 생략한다', () => {
    const data: MarketPhaseSnapshot = {
      ...PHASE,
      cycle: { ...PHASE.cycle, progress: null, percentile: null },
      signals: [],
    };

    const html = renderToStaticMarkup(createElement(MarketPhaseIndicator, { data }));

    expect(html).toContain('107거래일');
    expect(html).not.toContain('후반');
    expect(html).not.toContain('반등 시도 신호');
  });
});
