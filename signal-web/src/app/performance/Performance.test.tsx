// @vitest-environment jsdom
import { flushSync } from 'react-dom';
import { createRoot } from 'react-dom/client';
import { renderToStaticMarkup as render } from 'react-dom/server';
import { afterEach, describe, expect, it } from 'vitest';
import type { Account, PerformanceResponse } from '@/types/performance';
import Performance, { Details } from './Performance';
import { rangeStart } from './EquityChart';

const order = { ticker: '000001', name: '테스트주', signal_date: '2026-01-02', holding_limit: 10 };
const holding = { ...order, quantity: 10, avg_price: 1000, entry_date: '2026-01-05', holding_days: 2 };
const account: Account = {
  id: 'strategy_one_d_v2', label: '전략 1', initial_capital: 50000000, equity: 50001000,
  return_pct: 0.002, mdd_pct: 0, trade_count: 1, win_rate_pct: 100,
  positions: [{ ...holding, current_price: 1100, unrealized_pnl: 1000 }],
  pending_orders: [{ ...order, name: '대기주' }],
  trades: [{ ...holding, exit_date: '2026-01-06', pnl: 800, reason: 'target' }],
  equity_curve: [{ date: '2026-01-02', equity: 50000000 }, { date: '2026-01-06', equity: 50001000 }],
};

describe('가상 매매 성과', () => {
  it('첫 정산 전과 요청 오류를 구분한다', () => {
    expect(render(<Performance data={{
      status: 'empty', started_at: null, last_run_date: null, accounts: [], benchmark_curve: [],
    }} />)).toContain('첫 정산 후');
    expect(render(<Performance data={null} />)).toContain('다시 시도');
  });

  it('기본 화면에 8계좌와 코스피 곡선을 표시하고 상세는 숨긴다', () => {
    const data: PerformanceResponse = {
      status: 'ok', started_at: '2026-01-02', last_run_date: '2026-01-06',
      accounts: Array.from({ length: 8 }, (_, i) => ({ ...account, id: String(i), label: '계좌' + i })),
      benchmark_curve: [{ date: '2026-01-06', normalized: 100 }],
    };
    const html = render(<Performance data={data} />);
    expect(html.match(/<polyline/g)).toHaveLength(9);
    expect(html).toContain('코스피 누적 수익률');
    expect(html).toContain('실제 수익이 아닙니다');
    expect(html).not.toContain('테스트주');
  });

  it('상세에 보유·주문·비용 반영 거래 수익률을 표시한다', () => {
    const html = render(<Details account={account} />);
    for (const value of ['평가액 50,001,000원', '1,100원', '대기주', '8.00%', '800원', '목표 도달']) {
      expect(html).toContain(value);
    }
  });

  it('응답에 수식 계획 가격이 섞여도 보유와 주문 표에 표시하지 않는다', () => {
    const formula = { entry: 4321, stop: 4111, target: 4777 };
    const html = render(<Details account={{
      ...account,
      positions: account.positions.map(p => ({ ...p, ...formula })),
      pending_orders: account.pending_orders.map(o => ({ ...o, ...formula })),
    }} />);
    expect(html).toContain('1,000원');
    expect(html).not.toMatch(/4,321|4,111|4,777|기준가|손절가|목표가/);
  });

  it('정산일에서 월 단위로 역산하고 월말을 보정한다', () => {
    expect(rangeStart('2024-03-31', 1)).toBe('2024-02-29');
    expect(rangeStart('2026-01-31', 3)).toBe('2025-10-31');
    expect(rangeStart('2026-01-31', 0)).toBe('');
  });
});

describe('성과 화면 조작', () => {
  const container = document.createElement('div');
  let root: ReturnType<typeof createRoot>;
  afterEach(() => root.unmount());

  function mount(accounts: Account[], benchmark: PerformanceResponse['benchmark_curve'] = []) {
    root = createRoot(container);
    flushSync(() => root.render(<Performance data={{
      status: 'ok', started_at: accounts[0].equity_curve[0].date,
      last_run_date: accounts[0].equity_curve.at(-1)!.date,
      accounts, benchmark_curve: benchmark,
    }} />));
  }

  function click(label: string) {
    const button = Array.from(container.querySelectorAll('button'))
      .find(b => b.textContent === label);
    expect(button, label).toBeDefined();
    flushSync(() => button!.click());
  }

  // label은 이전에 저장된 계좌 파일의 값이고 화면에는 id로 정한 새 이름이 나온다.
  const second = { ...account, id: 'strategy_core_r1', label: '핵심 R1', return_pct: 5 };
  const curves = () => Array.from(container.querySelectorAll('svg'), s => s.getAttribute('aria-label'));

  it('자산 곡선을 계좌 요약보다 먼저 두고 평가액은 계좌 상세에 표시한다', () => {
    mount([account, second]);
    const titles = Array.from(container.querySelectorAll('h2'), h => h.textContent);
    expect(titles).toEqual(['자산 곡선', '계좌 요약']);
    const headers = Array.from(container.querySelectorAll('table[aria-label="계좌 요약"] th'), h => h.textContent);
    expect(headers).toEqual(['계좌', '누적 수익률', '최대 낙폭(MDD)', '승률', '거래 수', '보유 수']);
    expect(container.textContent).not.toContain('50,001,000원');
    click('과매도 반등');
    expect(container.textContent).toContain('50,001,000원');
  });

  it('대표 계좌 이름만 강조하고 거래와 보유가 없는 계좌를 흐리게 표시한다', () => {
    mount([{ ...account, trade_count: 0, positions: [] }, second]);
    const names = () => Array.from(container.querySelectorAll<HTMLElement>('tbody button'));
    expect(names().map(b => b.style.color)).toEqual(['', 'var(--accent)']);
    expect(names().map(b => b.hasAttribute('data-idle'))).toEqual([true, false]);
    expect(Array.from(container.querySelectorAll('button'), b => b.textContent)).not.toContain('전체 계좌');
    click('과매도 반등');
    expect(names().map(b => b.style.color)).toEqual(['var(--accent)', '']);
    click('전체 계좌');
    expect(container.querySelector('h3')).toBeNull();
  });

  it('선택한 계좌와 코스피만 남기고 전체 복귀 또는 재선택 시 상세를 닫는다', () => {
    mount([account, second], [{ date: '2026-01-06', normalized: 101 }]);
    const all = ['과매도 반등 누적 수익률', '저점 급락 반전 누적 수익률', '코스피 누적 수익률'];
    for (const reset of ['전체 계좌', '저점 급락 반전']) {
      click('저점 급락 반전');
      expect(curves()).toEqual(all.slice(1));
      expect(container.textContent).toContain('저점 급락 반전 상세');
      click(reset);
      expect(curves()).toEqual(all);
      expect(container.querySelector('h3')).toBeNull();
    }
  });

  it('수익률 내림차순으로 정렬한 뒤 원래 순서를 복원한다', () => {
    mount([account, second, { ...account, id: 'muse_recommendation', label: '뮤즈 추천', return_pct: -1 }]);
    const labels = () => Array.from(container.querySelectorAll('tbody button'), b => b.textContent);
    click('수익률 높은 순');
    expect(labels()).toEqual(['저점 급락 반전', '과매도 반등', 'AI 분석']);
    click('계좌 순');
    expect(labels()).toEqual(['과매도 반등', '저점 급락 반전', 'AI 분석']);
  });

  it('1개월 경계일부터 초기 자본과 코스피 기준 100 대비 수익률을 그린다', () => {
    const dates = ['2024-02-28', '2024-02-29', '2024-03-31'];
    mount([{ ...account, initial_capital: 400, equity_curve: dates.map((date, i) =>
      ({ date, equity: [800, 300, 500][i] })) }],
    dates.map((date, i) => ({ date, normalized: [50, 100, 112.5][i] })));
    click('1개월');
    expect(container.textContent).toContain('2024-02-29');
    expect(container.textContent).toContain('-25.00%');
    expect(container.textContent).toContain('25.00%');
    // 축 범위 -25~25%에서 계좌는 -25→25%, 코스피는 0→12.5%.
    expect(Array.from(container.querySelectorAll('polyline'), p => p.getAttribute('points')))
      .toEqual(['1,95 99,5', '1,50 99,27.5']);
    click('전체');
    expect(container.querySelector('polyline')?.getAttribute('points')?.split(' ')).toHaveLength(3);
  });

  it('수익률이 가장 높은 계좌만 강조하고 0% 기준선을 표시한다', () => {
    mount([account, second], [{ date: '2026-01-06', normalized: 101 }]);
    const strokes = Array.from(container.querySelectorAll('polyline, circle'), n =>
      n.getAttribute('stroke') ?? n.getAttribute('fill'));
    expect(strokes.filter(s => s === 'var(--accent)')).toHaveLength(1);
    const labels = Array.from(container.querySelectorAll('[data-axis]'), n => n.textContent);
    expect(labels).toContain('0.00%');
    // 0%에 붙는 최저 이름표는 생략하고, 강조 선은 수익률이 가장 높은 계좌다.
    expect(labels).toEqual(['1.00%', '0.00%']);
    expect(container.querySelector('[stroke="var(--accent)"]')?.closest('svg')?.getAttribute('aria-label'))
      .toBe('저점 급락 반전 누적 수익률');
  });

  it('승률이 null이고 벤치마크가 비어도 계좌 곡선을 유지한다', () => {
    mount([{ ...account, win_rate_pct: null }]);
    expect(container.querySelector('tbody td:nth-child(4)')?.textContent).toBe('—');
    expect(container.textContent).toContain('코스피 자료 없음');
    expect(curves()).toEqual(['과매도 반등 누적 수익률']);
  });

  it.each([
    [1, 'var(--gain)'], [-1, 'var(--loss)'], [-0.0001, ''], [0.0001, ''],
  ] as const)('요약과 상세의 표시값에 따라 색상을 적용한다 (배율 %s)', (factor, color) => {
    mount([{ ...account, return_pct: 20 * factor, mdd_pct: 5 * factor,
      positions: [{ ...account.positions[0], unrealized_pnl: 1000 * factor }],
      trades: [{ ...account.trades[0], pnl: 800 * factor }],
    }]);
    click('과매도 반등');
    const check = (table: string, column: number, value: string) => {
      const node = container.querySelector<HTMLElement>(
        `table[aria-label="${table}"] tbody td:nth-child(${column}) span`);
      expect(node?.textContent).toBe(value);
      expect(node?.style.color).toBe(color);
    };
    const sign = factor === -1 ? '-' : '';
    check('계좌 요약', 2, color ? sign + '20.00%' : '0.00%');
    check('계좌 요약', 3, color ? sign + '5.00%' : '0.00%');
    check('보유 종목', 5, color ? sign + '1,000원' : '0원');
    check('청산 거래', 4, color ? sign + '8.00%' : '0.00%');
    check('청산 거래', 5, color ? sign + '800원' : '0원');
  });
});
