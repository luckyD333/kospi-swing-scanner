'use client';

import { useEffect, useRef, useState, type ReactNode } from 'react';
import Link from 'next/link';
import { NaverIconLink, TradingViewIconLink } from '@/components/ExternalLinkButtons';
import styles from './Card.module.css';

export interface Badge {
  label: string;
  tone?: string;
}

interface Props {
  name: string;
  ticker: string;
  productLabel?: string | null;
  priceDisplay: string;
  changeDisplay: string;
  direction: 'up' | 'down' | 'flat';
  badges: Badge[];
  dimmed?: boolean;
  index: number;
  children: ReactNode;
}

// 한국 주식 관례: 상승=빨강 / 하락=파랑 / 보합=화이트
const DIRECTIONS = {
  up: { glyph: '▲', color: 'var(--gain)' },
  down: { glyph: '▼', color: 'var(--loss)' },
  flat: { glyph: '─', color: 'var(--flat)' },
};

// 홈과 후보가 함께 쓰는 카드 외형. 본문만 children으로 받는다.
export default function CardShell({
  name, ticker, productLabel, priceDisplay, changeDisplay, direction, badges, dimmed, index, children,
}: Props) {
  const [visible, setVisible] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const mountedAt = Date.now();
    const obs = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return;
      // 페이지 로드 직후(1초 이내) → stagger 유지, 이후 스크롤 진입 → 즉시
      const delay = Date.now() - mountedAt < 1000 ? Math.min(index * 50, 400) : 0;
      setTimeout(() => setVisible(true), delay);
      obs.disconnect();
    }, { threshold: 0.05 });
    obs.observe(el);
    return () => obs.disconnect();
  }, [index]);

  const { glyph, color } = DIRECTIONS[direction] ?? DIRECTIONS.flat;

  return (
    <div ref={ref} className="ticker-card" style={{
      opacity: visible ? (dimmed ? 0.55 : 1) : 0,
      transform: visible ? 'none' : 'translateY(16px)',
    }}>
      <div className={styles.heading}>
        {badges.length > 0 && (
          <div className={styles.badges}>
            {badges.map(({ label, tone }) => (
              <span key={label} style={tone ? { color: tone } : undefined}>{label}</span>
            ))}
          </div>
        )}

        {/* 링크 영역이 카드 전체를 덮는다. 외부 서비스 아이콘만 그 위에 둔다. */}
        <Link href={`/signals/${encodeURIComponent(ticker)}`} prefetch={false} className={styles.name}
          style={name.length > 12 ? { fontSize: Math.max(18, Math.round(27 * 12 / name.length)) } : undefined}>
          {name}
        </Link>

        <div className={styles.code}>
          <span>{ticker}</span>
          {productLabel && <span>{productLabel}</span>}
          <span className={styles.external}>
            <NaverIconLink ticker={ticker} name={name} />
            <TradingViewIconLink ticker={ticker} name={name} />
          </span>
        </div>

        <div className={styles.price} style={{ color }}>
          <span>{priceDisplay}</span>
          <small>{changeDisplay !== '—' && glyph} {changeDisplay}</small>
        </div>

      </div>
      <div className={styles.body}>{children}</div>
    </div>
  );
}

export interface Metric {
  label: string;
  value: ReactNode;
  tone?: string;
  sub?: ReactNode;
}

export function MetricRow({ items, compact }: { items: Metric[]; compact?: boolean }) {
  return (
    <div className={styles.metrics} data-compact={compact || undefined}>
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
