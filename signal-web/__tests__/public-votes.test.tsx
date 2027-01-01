// @vitest-environment jsdom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it, vi } from 'vitest';
import Results from '@/app/screen/Results';
import { PickReport } from '@/components/JudgeList';
import type { MusePick } from '@/types/muse-results';
import { resultsProps, screenData, screenList } from './fixtures/screen-list';

const tally = /찬성\s*\d|\d+표|(?:매수|중립|매도|유보)\s*\d+\s*·|집계 기반/;

it.each([false, true])('과거 집계 포함 여부(%s)와 무관하게 추천 카드와 회의에서 의견만 표시한다', legacy => {
  const pick: MusePick = {
    rank: 1, code: '000010', name: '가나', price: 10000, pct_change: 1,
    score: 72, stage: '매집', core_matches: [], filter_passed: true,
    reason: '추세 전환', counter: '거래량 부족',
    ...(legacy && {
      expert1_votes: 5, expert2_votes: { short: 3, mid: 0, long: null },
      judges24: { buy: 15, neutral: 5, sell: 2, hold: 2 },
    }),
    votes_detail: {
      masters: [{ name: '박거장', style: 'short', stance: 'for', reason: '저항 돌파' }],
      judges24: [{ name: '최위원', stance: 'buy' }, { name: '박 거장', stance: 'buy' }],
    },
    group_conclusions: { expert: '수급 개선' },
  };
  const card = document.createElement('div');
  card.innerHTML = renderToStaticMarkup(<PickReport pick={pick} />);
  const master = card.querySelector('dialog[aria-label="가나 거장 회의 내용"]')!;
  const expert = card.querySelector('dialog[aria-label="가나 전문가 회의 내용"]')!;
  expect(master.textContent).toContain('저항 돌파');
  expect(master.textContent).not.toMatch(/최종 회의 결론|최위원/);
  expect(expert.textContent).toContain('수급 개선');
  expect(card.textContent).not.toMatch(tally);
  expect([...card.querySelectorAll('button[aria-label]')].map(b => b.getAttribute('aria-label')))
    .toEqual(['박거장 · 매수', '최위원 · 매수']);
});

it('기술 분석 상세 링크와 행 펼침을 구분하고 펼친 뒤에도 투표 집계를 숨긴다', async () => {
  const host = document.createElement('div');
  const root = createRoot(host);
  const stock = screenData.stocks[0];
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('fetch', async () => Response.json({ judgment: stock }));
  try {
    act(() => root.render(<Results data={screenList()} {...resultsProps} />));
    const table = host.querySelector('table')!;
    const headers = [...table.tHead!.rows[0].cells].map(cell => cell.textContent);
    const row = table.tBodies[0].rows[0];
    expect(row.cells.length).toBe(headers.length);
    expect(headers).not.toContain('규칙 판정 24 · 매수');
    expect(headers).not.toContain('거장 판정 12 · 매수');
    expect(row.cells[headers.indexOf('거장 판정')].textContent).toBe(stock.masters.representative);

    const link = row.querySelector('a')!;
    const toggle = row.querySelector('button')!;
    expect(link.getAttribute('href')).toBe('/signals/' + stock.code);
    expect(link.getAttribute('aria-label')).toBe(stock.name + ' 상세 보기');
    link.addEventListener('click', event => event.preventDefault());
    act(() => link.click());
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    await act(async () => toggle.click());
    expect(toggle.getAttribute('aria-expanded')).toBe('true');
    const detail = table.tBodies[0].rows[1].cells[0];
    expect(detail.colSpan).toBe(headers.length);
    expect(detail.querySelector('[aria-label="전문가"]')?.textContent).toContain(stock.judges[0].name);
    expect(table.textContent).not.toMatch(tally);
    act(() => toggle.click());
    expect(table.tBodies[0].rows.length).toBe(1);
  } finally {
    act(() => root.unmount());
    vi.unstubAllGlobals();
  }
});
