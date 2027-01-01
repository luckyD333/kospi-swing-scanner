// @vitest-environment jsdom
import { createRoot } from 'react-dom/client';
import { flushSync } from 'react-dom';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, expect, it, vi } from 'vitest';
import CatalogClient from '@/components/CatalogClient';
import ExternalInformation from '@/components/ExternalInformation';
import HomeCandidates from '@/components/HomeCandidates';
import { homeCandidates } from '@/lib/home-candidates';
import type { CardProps } from '@/lib/adapt';
import type { ScreenData, ScreenStock } from '@/types/judge-screen';
import type { ExternalInformation as Item } from '@/types/external-information';
import example from './fixtures/judge-screen.json';

vi.mock('next/navigation', () => ({ useRouter: () => ({}) }));

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

const tick = () => new Promise(resolve => setTimeout(resolve, 0));

function card(ticker: string, name: string): CardProps {
  return {
    ticker, name, priceDisplay: '10,000', changeDisplay: '+1.00%', direction: 'up',
    reward1Pct: null, currentPrice: 10000, signalComponents: [],
    strategyId: 'strategy_one_d_v2', strategyLabel: '전략', timeframe: '1D', rsi: null,
    generatedAtDisplay: '', signalDate: null, decisionScore: null, signalStrength: 80,
    decisionRegretScore: null, rank: 1, signalStatus: 'VALID', productType: 'STOCK',
    pool: 'STOCK', confirmationLevel: null, perTickerRegime: null, atrBucket: null,
    recommendedHoldingBars: null, holdingConfidence: null, holdingStatus: null,
  };
}

it('홈 필터·정렬은 서버 카탈로그 API를 요청하고 그 순서를 적용한다', async () => {
  vi.stubGlobal('IntersectionObserver', class { observe() {} disconnect() {} });
  const fetchMock = vi.fn(async (url: string) => {
    expect(url).toContain('/api/catalog');
    return Response.json({
      items: [
        { ticker: '000002', source: '전략 신호', sources: ['전략 신호'] },
        { ticker: '000001', source: '전략 신호', sources: ['전략 신호'] },
      ],
    });
  });
  vi.stubGlobal('fetch', fetchMock);
  const host = document.createElement('div');
  const root = createRoot(host);
  try {
    flushSync(() => root.render(
      <CatalogClient cards={[card('000001', '가종목'), card('000002', '나종목')]}
        marketIndices={{}} generatedAtDisplay="" />,
    ));
    await tick();
    flushSync(() => {});
    expect(fetchMock).toHaveBeenCalled();
    const rows = [...host.querySelectorAll('.ticker-card')].map(row => row.textContent);
    expect(rows[0]).toContain('나종목');
    expect(rows[1]).toContain('가종목');
  } finally {
    root.unmount();
  }
});

it('후보 AI 통과 필터는 서버 후보 API를 요청한다', async () => {
  const data = example as ScreenData;
  const stock = (code: string): ScreenStock => ({
    ...data.stocks[0], matched: [], exclusions: [], code, name: code,
    core_parts: { R1: [{ label: '거래량', ok: false }] },
  });
  const candidates = homeCandidates({ ...data, stocks: [stock('000001'), stock('000002')] }, []);
  const fetchMock = vi.fn(async (url: string) => {
    expect(url).toContain('/api/candidates');
    expect(url).toContain('ai_pass=true');
    return Response.json({
      status: 'ok', stages: { met: [], imminent: [{ stock: { code: '000002' } }],
        preparing: [], interest: [] },
    });
  });
  vi.stubGlobal('fetch', fetchMock);
  const llm = {
    '000001': { code: '000001', status: 'valid', confidence: 80, entry: null, judged_at: null, expires_at: null },
    '000002': { code: '000002', status: 'valid', confidence: 90, entry: null, judged_at: null, expires_at: null },
  } as never;
  const host = document.createElement('div');
  const root = createRoot(host);
  try {
    flushSync(() => root.render(<HomeCandidates data={candidates} llm={llm} />));
    const button = [...host.querySelectorAll('button')]
      .find(b => b.textContent === '통과 종목만')!;
    flushSync(() => { button.dispatchEvent(new MouseEvent('click', { bubbles: true })); });
    await tick();
    flushSync(() => {});
    expect(fetchMock).toHaveBeenCalled();
    expect(host.textContent).toContain('000002');
    expect(host.textContent).not.toContain('000001');
  } finally {
    root.unmount();
  }
});

it('외부 추가 정보는 종류·출처·기준 시각과 함께 표시한다', () => {
  const items: Item[] = [
    {
      service_id: 'svc_1', source: 'Muse', external_id: 'a', version: 1,
      ticker: '005930', kind: 'recommendation', as_of: '2026-12-31T15:30:00+09:00',
      expires_at: null, received_at: '2026-12-31T15:31:00+09:00',
      payload: { grade: '관심', score: 82, confidence: 0.85, reason: '거래량 증가' },
    },
    {
      service_id: 'svc_1', source: 'Muse', external_id: 'b', version: 1,
      ticker: '005930', kind: 'trade_plan', as_of: '2026-12-31T15:30:00+09:00',
      expires_at: null, received_at: '2026-12-31T15:31:00+09:00',
      payload: { entry: 70000, stop: 67000, target: 76000, holding_days: 10, reason: '추세' },
    },
  ];
  const html = renderToStaticMarkup(<ExternalInformation items={items} />);
  expect(html).toContain('외부 추천');
  expect(html).toContain('출처 Muse');
  expect(html).toContain('기준');
  expect(html).toContain('거래량 증가');
  expect(html).toContain('외부 매매 계획');
  expect(html).toContain('70,000');
  expect(html).toContain('판정과 주문에는 반영하지 않습니다');
});
