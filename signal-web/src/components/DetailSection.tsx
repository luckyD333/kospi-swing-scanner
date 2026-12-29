import type { ReactNode } from 'react';
import styles from './Detail.module.css';

// 종목 상세의 구역과 수치 표. 전략·AI 추천·스크리너 구역이 같은 외형을 쓴다.
export default function DetailSection({ id, title, meta, children }: {
  id?: string; title?: string; meta?: ReactNode; children: ReactNode;
}) {
  return (
    <section id={id} className={styles.section}>
      {title && (
        <header className={styles.head}>
          <h2>{title}</h2>
          {meta && <div>{meta}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

export interface Stat {
  label: string;
  value: ReactNode;
  tone?: string;
  sub?: ReactNode;
}

export function StatGrid({ items, dimmed }: { items: Stat[]; dimmed?: boolean }) {
  return (
    <div className={styles.stats} data-count={items.length} style={dimmed ? { opacity: 0.6 } : undefined}>
      {items.map(({ label, value, tone, sub }) => (
        <div key={label}>
          <div className={styles.label}>{label}</div>
          <div className={styles.value} style={tone ? { color: tone } : undefined}>{value}</div>
          {sub && <div className={styles.sub}>{sub}</div>}
        </div>
      ))}
    </div>
  );
}
