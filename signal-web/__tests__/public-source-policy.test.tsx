// @vitest-environment jsdom
import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it, vi } from 'vitest';
import CatalogClient from '@/components/CatalogClient';
import type { CardProps } from '@/lib/adapt';
import { homeMuse, homeScreen } from '@/lib/home-grid';
import { matches } from '@/lib/judge-screen';
import type { ScreenData } from '@/types/judge-screen';
import example from './fixtures/judge-screen.json';

vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

const data = example as ScreenData;
const stock = {
  ...data.stocks[0], score: 90, exclusions: [], plan: null,
  votes24: { buy_dominant: true },
  masters: { buy_dominant: false, representative: '의견 갈림' },
};

it('집계 숫자 없이도 판정단과 거장의 매수 우세 필터를 구분한다', () => {
  expect(matches(stock, { ids: [], mode: 'and', preset: 'votes24' })).toBe(true);
  expect(matches(stock, { ids: [], mode: 'and', preset: 'masters' })).toBe(false);
});

it('목표 도달 전략만 제외하고 AI 추천과 스크리너 배지를 유지한다', () => {
  const card = {
    ticker: stock.code, name: '도달 전략', strategyId: 'R1', signalStatus: 'TARGET_REACHED', productType: 'STOCK',
  } as CardProps;
  const muse = homeMuse({ latest: { generated_at: data.generated_at, picks: [{
    code: stock.code, name: '독립 추천', price: 71000, pct_change: 1, entry: null, stop: null, target: null, score: 90, stage: '상승', rank: 1,
  }] } });
  const screen = homeScreen({ ...data, stocks: [stock] });
  const html = renderToStaticMarkup(<CatalogClient cards={[card]} marketIndices={{}} generatedAtDisplay=""
    muse={muse} screen={screen} />);
  const host = document.createElement('div');
  host.innerHTML = html;
  const rows = host.querySelectorAll('.ticker-card');
  expect(rows).toHaveLength(1);
  expect(rows[0].textContent).toMatch(/AI 추천.*스크리너.*독립 추천/);
  expect(rows[0].textContent).not.toMatch(/전략 신호|도달 전략/);
});
