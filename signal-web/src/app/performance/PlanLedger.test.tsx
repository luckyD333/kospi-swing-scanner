import { renderToStaticMarkup as render } from 'react-dom/server';
import { expect, it } from 'vitest';
import type { PlanPerformanceResponse, PlanSummary } from '@/types/performance';
import Performance from './Performance';
import PlanLedger from './PlanLedger';

const none: PlanSummary = {
  trade_count: 0, win_rate_pct: null, avg_return_pct: null, avg_win_pct: null, avg_loss_pct: null,
  avg_holding_days: null, exit_counts: { stop: 0, target: 0, expiry: 0 },
  open_count: 0, pending_count: 0, unfilled_count: 0, fill_rate_pct: null, void_count: 0,
};
const allowed = { ...none, trade_count: 4, win_rate_pct: 75, avg_return_pct: 2.345, avg_win_pct: 5, avg_loss_pct: -4.1 };
const data: PlanPerformanceResponse = {
  status: 'ok', started_at: '2026-06-01', last_run_date: '2026-06-05', cost_pct: 0.3, holding_limit: 10,
  missing_dates: [], summary: { allowed, blocked: none, all: allowed },
  recent_trades: [{ code: '000010', name: '가나', signal_date: '2026-06-01', trade_allowed: false,
    fill_date: '2026-06-02', exit_date: '2026-06-04', reason: 'stop', return_pct: -5.3 }],
};

it('허용과 차단 계획의 거래 수·승률·평균 수익률과 원장 규칙을 표시한다', () => {
  const html = render(<PlanLedger data={data} />);
  expect(html).toMatch(/매매 허용<\/td><td>4<\/td><td>75\.00%<\/td>.*2\.3[45]%.*-4\.10%/);
  expect(html).toMatch(/매매 차단\(참고용\)<\/td><td>0<\/td><td>—</);
  expect(html).toContain('왕복 비용 0.3%');
  expect(html).toContain('10거래일 만기');
  expect(html).toMatch(/가나.*차단.*-5\.30%.*손절/);
  expect(html).not.toContain('빠진 날');
  expect(render(<PlanLedger data={{ ...data, missing_dates: ['2026-06-02'] }} />)).toContain('빠진 날 1일');
});

it('LLM 판정별 성과는 판정이 있을 때만 매매 허용 계획 기준으로 표시한다', () => {
  expect(render(<PlanLedger data={data} />)).not.toContain('LLM');
  const split = { approve: allowed, reduce: none, reject: none, none };
  const html = render(<PlanLedger data={{ ...data, decision_status: 'ok',
    decision_summary: { all: split, allowed: split, blocked: { ...split, approve: none } } }} />);
  expect(html).toMatch(/승인<\/td><td>4<\/td>.*축소<\/td><td>0<\/td>.*거부<\/td><td>0<\/td>.*무판정<\/td><td>0<\/td>/);
  expect(html).toContain('주문에 반영하지 않으며');
  expect(render(<PlanLedger data={{ ...data, decision_status: 'malformed', decision_summary: null }} />))
    .toContain('LLM 판정 기록을 읽지 못해');
});

it('첫 정산 전과 조회 실패를 구분하고, 계좌 성과를 못 불러와도 계획 성과는 표시한다', () => {
  expect(render(<PlanLedger data={{
    ...data, status: 'empty', started_at: null, last_run_date: null, summary: null, recent_trades: [],
  }} />)).toContain('첫 마감 정산 후');
  expect(render(<PlanLedger data={null} />)).toContain('role="alert"');
  const html = render(<Performance data={null}><PlanLedger data={data} /></Performance>);
  expect(html).toContain('성과를 불러오지 못했습니다');
  expect(html).toContain('기술 분석 계획 성과');
});

it('체결도 대기도 없으면 0으로 채운 표 대신 한 문장으로 안내한다', () => {
  const zero = { ...data, summary: { allowed: none, blocked: none, all: none }, recent_trades: [] };
  const html = render(<PlanLedger data={zero} />);
  expect(html).toContain('아직 체결되거나 대기 중인 계획이 없습니다');
  expect(html).toContain('마지막 정산일 2026-06-05');
  expect(html).not.toContain('<table');
  expect(render(<PlanLedger data={{ ...zero, decision_status: 'malformed' }} />))
    .toContain('LLM 판정 기록을 읽지 못해');
  const pending = { ...none, pending_count: 1 };
  expect(render(<PlanLedger data={{ ...zero, summary: { allowed: pending, blocked: none, all: pending } }} />))
    .toContain('<table');
});
