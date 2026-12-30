import type { ReactNode } from 'react';
import { ts } from '@/lib/typography';
import styles from './Page.module.css';

export default function PageHeader({ title, meta, action, children }: {
  title: string;
  meta?: ReactNode;
  action?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <header className={styles.head}>
      <h1 style={ts('display-md')}>{title}</h1>
      {meta && <p style={ts('caption', 'var(--muted)')}>{meta}</p>}
      {action && <div className={styles.action}>{action}</div>}
      {children && <div className={styles.below}>{children}</div>}
    </header>
  );
}
