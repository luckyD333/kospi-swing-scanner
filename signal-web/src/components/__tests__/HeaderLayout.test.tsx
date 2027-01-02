import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import TopNav from '@/components/TopNav';
import FilterBar from '@/components/FilterBar';
import { llmNotice } from '@/lib/llm-judgments';

describe('헤더 배치', () => {
  it('첫 줄에 SIG-BORA 옆 메뉴, 둘째 줄에 시황 정보를 둔다', () => {
    const html = renderToStaticMarkup(createElement(TopNav, {
      current: '/screen',
      marketIndices: {
        KOSPI: { label: '코스피', value_display: '5,177.80', change_display: '+1.16%', direction: 'up' },
      },
    }));

    const mainRow = html.indexOf('topnav-main');
    const logo = html.indexOf('SIG-BORA');
    const menu = html.indexOf('menu-links');
    const marketRow = html.indexOf('topnav-market');
    const kospi = html.indexOf('코스피');
    expect(mainRow).toBeGreaterThan(-1);
    expect(logo).toBeGreaterThan(mainRow);
    expect(menu).toBeGreaterThan(logo);
    expect(marketRow).toBeGreaterThan(menu);
    expect(kospi).toBeGreaterThan(marketRow);
    for (const label of ['시황', 'AI 분석', '기술 분석', '신호 대기', '성과']) {
      expect(html.indexOf(label)).toBeGreaterThan(menu);
      expect(html.indexOf(label)).toBeLessThan(marketRow);
    }
    expect(html).toContain('href="/screen" aria-current="page"');
  });

  it('신뢰도 문구와 필터를 같은 줄 컨테이너에 둔다', () => {
    const html = renderToStaticMarkup(createElement(FilterBar, {
      source: 'ALL',
      assetGroup: 'ALL',
      sortBy: 'composite',
      availableSources: new Set<'전략 신호' | 'AI 추천' | '스크리너'>(),
      availableAssets: new Set<null>(),
      availableSorts: new Set<'composite'>(['composite']),
      onSource: () => {},
      onAssetGroup: () => {},
      onSort: () => {},
      notice: llmNotice,
      passedOnly: false,
      passedAvailable: false,
      onPassedOnly: () => {},
    }));

    expect(html).toMatch(/class="catalog-filters"><p class="catalog-notice">신뢰도는 AI 모델/);
    expect(html.indexOf('catalog-notice')).toBeLessThan(html.indexOf('class="filters"'));
  });
});
