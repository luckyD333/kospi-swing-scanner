'use client';

import { useState } from 'react';
import { accountLabel } from '@/lib/strategy';
import type { Account, PerformanceResponse } from '@/types/performance';
import EquityChart from './EquityChart';
import { formatValue, money, pct } from './format';
import styles from './performance.module.css';

const reasons = { stop: '손절', target: '목표 도달', breakout: '돌파선 이탈', expiry: '만기' };
const colors = ['#2997ff', '#ff7268', '#34d399', '#f59e0b', '#c4b5fd', '#f472b6', '#bef264', '#22d3ee'];

function Change({ value, unit }: { value: number; unit: '%' | '원' }) {
  const { amount, text } = formatValue(value, unit);
  const color = amount > 0 ? 'var(--gain)' : amount < 0 ? 'var(--loss)' : undefined;
  return <span style={{ color }}>{text}</span>;
}

function Table({ title, headers, rows }: { title: string; headers: string[]; rows: React.ReactNode[][] }) {
  if (!rows.length) return <p>{title} 없음</p>;
  return (
    <div className={styles.scroll}>
      <table aria-label={title}>
        <thead><tr>{headers.map(h => <th key={h}>{h}</th>)}</tr></thead>
        <tbody>{rows.map((row, i) => (
          <tr key={i}>{row.map((cell, j) => <td key={headers[j]}>{cell}</td>)}</tr>
        ))}</tbody>
      </table>
    </div>
  );
}

export function Details({ account }: { account: Account }) {
  const stock = (order: Account['pending_orders'][number]) => <>{order.name} <small>{order.ticker}</small></>;
  return (
    <section>
      <h2>{account.label} 상세</h2>
      <h3>현재 보유</h3>
      <Table title="보유 종목" headers={['종목', '수량', '평균단가', '현재가', '평가손익', '손절가', '목표가', '보유일수']}
        rows={account.positions.map(p => [
          stock(p), p.quantity.toLocaleString('ko-KR'), money(p.avg_price), money(p.current_price),
          <Change key="unrealized" value={p.unrealized_pnl} unit="원" />, money(p.stop), money(p.target), p.holding_days + '일',
        ])} />
      <h3>대기 주문</h3>
      <Table title="대기 주문" headers={['종목', '신호일', '기준가', '손절가', '목표가', '보유 기한']}
        rows={account.pending_orders.map(o => [
          stock(o), o.signal_date, money(o.entry), money(o.stop), money(o.target), o.holding_limit + '거래일',
        ])} />
      <h3>거래 내역</h3>
      <Table title="청산 거래" headers={['매수일', '매도일', '종목', '수익률', '실현손익', '청산 사유']}
        rows={[...account.trades].reverse().map(t => [
          t.entry_date, t.exit_date, stock(t),
          <Change key="rate" value={100 * t.pnl / (t.avg_price * t.quantity)} unit="%" />,
          <Change key="pnl" value={t.pnl} unit="원" />, reasons[t.reason],
        ])} />
    </section>
  );
}

export default function Performance({ data }: { data: PerformanceResponse | null }) {
  const [sorted, setSorted] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const accounts = (data?.accounts ?? []).map(a => ({ ...a, label: accountLabel(a.id, a.label) }));
  const active = accounts.find(a => a.id === selected);
  const ordered = sorted ? [...accounts].sort((a, b) => b.return_pct - a.return_pct) : accounts;
  const color = (a: Account) => colors[accounts.indexOf(a)];

  return (
    <main className={styles.main}>
      <h1>가상 매매 성과</h1>
      <p>계좌당 5,000만원 · 종목당 초기 자본의 20% · 최대 5종목 · 신호 다음 거래일 시가 매수 · 매수·매도 비용 각각 0.1%</p>
      <strong>기계적 규칙으로 계산한 가상 매매 결과이며 실제 수익이 아닙니다.</strong>
      {!data ? <p role="alert">성과를 불러오지 못했습니다. 잠시 후 <a href="/performance">다시 시도</a>해 주세요.</p>
        : data.status === 'empty' ? <p>아직 가상 매매를 시작하지 않았습니다. 첫 정산 후 성과가 표시됩니다.</p>
        : <>
          <p>시작일 {data.started_at} · 마지막 정산일 {data.last_run_date}</p>
          <section>
            <div className={styles.row}>
              <h2>계좌 요약</h2>
              <button aria-pressed={!sorted} onClick={() => setSorted(false)}>계좌 순</button>
              <button aria-pressed={sorted} onClick={() => setSorted(true)}>수익률 높은 순</button>
            </div>
            <p>계좌명을 선택하면 해당 계좌의 곡선과 상세 내역을 볼 수 있습니다.</p>
            <Table title="계좌 요약" headers={['계좌', '평가액', '누적 수익률', '최대 낙폭(MDD)', '승률', '거래 수', '보유 수']}
              rows={ordered.map(a => [
                <button key={a.id} aria-pressed={active === a} onClick={() => setSelected(active === a ? null : a.id)}>
                  <span style={{ color: color(a) }}>● </span>{a.label}
                </button>,
                money(a.equity),
                <strong key="return"><Change value={a.return_pct} unit="%" /></strong>,
                <Change key="mdd" value={a.mdd_pct} unit="%" />, pct(a.win_rate_pct), a.trade_count, a.positions.length,
              ])} />
          </section>
          <section>
            <div className={styles.row}>
              <h2>자산 곡선</h2>
              <button aria-pressed={!active} onClick={() => setSelected(null)}>전체 계좌</button>
              {active && <strong style={{ color: color(active) }}>{active.label}</strong>}
            </div>
            <EquityChart accounts={active ? [active] : accounts} color={color}
              benchmark={data.benchmark_curve} end={data.last_run_date} />
          </section>
          {active && <Details account={active} />}
        </>}
    </main>
  );
}
