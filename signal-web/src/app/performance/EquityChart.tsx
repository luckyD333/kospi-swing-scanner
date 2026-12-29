import { pct } from './format';
import { useState } from 'react';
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
  color: (account: Account) => string;
  end: string;
}

export default function EquityChart({ accounts, benchmark, color, end }: Props) {
  const [months, setMonths] = useState(0);
  const start = rangeStart(end, months);
  const dates = accounts[0].equity_curve.map(p => p.date).filter(d => d >= start);
  const index = new Map(dates.map((date, i) => [date, i]));
  const kospi = benchmark.filter(p => index.has(p.date));
  const series = accounts.map(a => ({
    label: a.label, stroke: color(a), dashed: false,
    points: a.equity_curve.filter(p => index.has(p.date)).map(p => ({
      date: p.date, value: (p.equity / a.initial_capital - 1) * 100,
    })),
  }));
  if (kospi.length) series.push({
    label: 'KOSPI', stroke: 'var(--ink)', dashed: true,
    points: kospi.map(p => ({ date: p.date, value: p.normalized - 100 })),
  });
  const values = series.flatMap(s => s.points.map(p => p.value));
  const high = Math.max(0.01, ...values);
  const low = Math.min(-0.01, ...values);
  const y = (value: number) => 5 + 90 * (high - value) / (high - low);
  const x = (date: string) => dates.length === 1 ? 50 : 1 + 98 * index.get(date)! / (dates.length - 1);

  return (
    <>
      <div className={styles.row} role="group" aria-label="차트 기간">
        {[1, 3, 0].map(m => <button key={m} aria-pressed={months === m} onClick={() => setMonths(m)}>
          {m ? m + '개월' : '전체'}
        </button>)}
        <span>{kospi.length ? '┄ KOSPI' : 'KOSPI 자료 없음'}</span>
      </div>
      <p>초기 자본 대비 마감 수익률 · KOSPI는 첫 유효 종가 기준입니다. 장중 평가액과 차이가 있을 수 있습니다.</p>
      <div className={styles.plot}>
        {[high, (high + low) / 2, low].map(v => (
          <div className={styles.grid} key={v} style={{ top: y(v) + '%' }}>
            <span>{pct(v)}</span>
          </div>
        ))}
        {series.map(s => (
          <svg key={s.label} role="img" aria-label={s.label + ' 누적 수익률'} viewBox="0 0 100 100" preserveAspectRatio="none">
            <polyline fill="none" stroke={s.stroke} strokeWidth="2" strokeDasharray={s.dashed ? '6 5' : undefined}
              vectorEffect="non-scaling-stroke" points={s.points.map(p => x(p.date) + ',' + y(p.value)).join(' ')} />
            {s.points.length === 1 && <circle cx={x(s.points[0].date)} cy={y(s.points[0].value)} r="1" fill={s.stroke} />}
          </svg>
        ))}
      </div>
      <div className={styles.dates}>{dates[0]}{dates.length > 1 && <span>{end}</span>}</div>
    </>
  );
}
