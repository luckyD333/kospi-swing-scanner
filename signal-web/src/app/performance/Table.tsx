import { formatValue } from './format';
import styles from './performance.module.css';

export const reasons = { stop: '손절', target: '목표 도달', breakout: '돌파선 이탈', expiry: '만기' };

export function Change({ value, unit }: { value: number; unit: '%' | '원' }) {
  const { amount, text } = formatValue(value, unit);
  const color = amount > 0 ? 'var(--gain)' : amount < 0 ? 'var(--loss)' : undefined;
  return <span style={{ color }}>{text}</span>;
}

export function Table({ title, headers, rows }: { title: string; headers: string[]; rows: React.ReactNode[][] }) {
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
