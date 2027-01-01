import { pct } from './format';
import { useState, type ReactNode } from 'react';
import page from '@/components/Page.module.css';
import { ts } from '@/lib/typography';
import type { Account, PerformanceResponse } from '@/types/performance';
import styles from './performance.module.css';

// 월말에는 대상 월의 마지막 날까지만 이동한다.
export function rangeStart(end: string, months: number) {
  if (!months) return '';
  const date = new Date(end);
  const day = date.getUTCDate();
  date.setUTCMonth(date.getUTCMonth() - months + 1, 0);
  date.setUTCDate(Math.min(day, date.getUTCDate()));
  return date.toISOString().slice(0, 10);
}

interface Props {
  accounts: Account[];
  benchmark: PerformanceResponse['benchmark_curve'];
  lead: Account;
  end: string;
  title: ReactNode;
}

export default function EquityChart({ accounts, benchmark, lead, end, title }: Props) {
  const [months, setMonths] = useState(0);
  const start = rangeStart(end, months);
  const dates = accounts[0].equity_curve.map(p => p.date).filter(d => d >= start);
  const index = new Map(dates.map((date, i) => [date, i]));
  const kospi = benchmark.filter(p => index.has(p.date));
  const series = accounts.map(a => ({
    label: a.label, stroke: a.id === lead.id ? 'var(--accent)' : 'var(--muted-soft)',
    width: a.id === lead.id ? 2 : 1, dashed: false,
    points: a.equity_curve.filter(p => index.has(p.date)).map(p => ({
      date: p.date, value: (p.equity / a.initial_capital - 1) * 100,
    })),
  }));
  if (kospi.length) series.push({
    label: '코스피', stroke: 'var(--ink)', width: 2, dashed: true,
    points: kospi.map(p => ({ date: p.date, value: p.normalized - 100 })),
  });
  const values = series.flatMap(s => s.points.map(p => p.value));
  const high = Math.max(0.01, ...values);
  const low = Math.min(-0.01, ...values);
  const y = (value: number) => 5 + 90 * (high - value) / (high - low);
  const x = (date: string) => dates.length === 1 ? 50 : 1 + 98 * index.get(date)! / (dates.length - 1);

  return (
    <>
      <div className={styles.row}>
        {title}
        <div role="group" aria-label="차트 기간" style={{ display: 'flex', gap: 8 }}>
          {[1, 3, 0].map(m => <button key={m} className={page.button} aria-pressed={months === m}
            onClick={() => setMonths(m)}>
            {m ? m + '개월' : '전체'}
          </button>)}
        </div>
      </div>
      <div className={styles.row} style={ts('caption', 'var(--muted)')}>
        <span><span aria-hidden style={{ color: 'var(--accent)' }}>━ </span>{lead.label}</span>
        <span>
          {kospi.length ? <><span aria-hidden style={{ color: 'var(--ink)' }}>┄ </span>코스피</> : '코스피 자료 없음'}
        </span>
        {accounts.length > 1 && <span>
          <span aria-hidden style={{ color: 'var(--muted-soft)' }}>─ </span>나머지 계좌
        </span>}
      </div>
      <div className={styles.plot}>
        {[high, 0, low].map(v => (
          <div className={styles.grid} key={v} style={{ top: y(v) + '%' }}>
            {/* 0% 이름표와 겹치는 최고·최저 이름표는 뺀다 */}
            {(v === 0 || Math.abs(y(v) - y(0)) >= 8) && <span data-axis>{pct(v)}</span>}
          </div>
        ))}
        {series.map(s => (
          // aria-label 순서를 지키려고 SVG 순서는 두고 대표 선만 위로 올린다.
          <svg key={s.label} role="img" aria-label={s.label + ' 누적 수익률'} viewBox="0 0 100 100" preserveAspectRatio="none"
            style={{ zIndex: s.stroke === 'var(--accent)' ? 1 : undefined }}>
            <polyline fill="none" stroke={s.stroke} strokeWidth={s.width} strokeDasharray={s.dashed ? '6 5' : undefined}
              vectorEffect="non-scaling-stroke" points={s.points.map(p => x(p.date) + ',' + y(p.value)).join(' ')} />
            {s.points.length === 1 && <circle cx={x(s.points[0].date)} cy={y(s.points[0].value)} r="1" fill={s.stroke} />}
          </svg>
        ))}
      </div>
      <div className={styles.dates}>{dates[0]}{dates.length > 1 && <span>{end}</span>}</div>
      <p>초기 자본 대비 마감 수익률 · 코스피는 첫 유효 종가 기준입니다. 장중 평가액과 차이가 있을 수 있습니다.</p>
    </>
  );
}
