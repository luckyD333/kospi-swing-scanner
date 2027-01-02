import type { ReactNode } from 'react';
import styles from './Detail.module.css';

export const anchors = {
  summary: '요약', chart: '차트·계산기', 'bull-bear': '찬반 근거',
  judgment: '통합 판정', conditions: '조건', documents: '공시·뉴스',
};

export default function DetailSection({ id, section, children }: {
  id: keyof typeof anchors; section: string; children: ReactNode;
}) {
  return (
    <section id={id} data-section={section} className={styles.section}>
      <h2>{anchors[id]}</h2>
      {children}
    </section>
  );
}

export function DetailItem({ item, id, title, meta, children }: {
  item: string; id?: string; title: string; meta?: ReactNode; children: ReactNode;
}) {
  return (
    <div data-item={item} id={id} className={styles.item}>
      <header className={styles.head}>
        <h3>{title}</h3>
        {meta && <div className={styles.meta}>{meta}</div>}
      </header>
      {children}
    </div>
  );
}

interface Stat {
  label: string;
  value: ReactNode;
  tone?: string;
  sub?: ReactNode;
}

export function StatGrid({ items }: { items: Stat[] }) {
  return (
    <div className={styles.stats} data-count={items.length}>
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
