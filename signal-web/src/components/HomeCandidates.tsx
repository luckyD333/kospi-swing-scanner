import Link from 'next/link';
import type { Candidate, homeCandidates } from '@/lib/home-candidates';
import { isBatchStale } from '@/lib/judge-screen';
import { expandTerms } from '@/lib/labels';
import { timestamp, formatKST, formatChange, formatPrice } from '@/lib/judge';
import styles from './HomeCandidates.module.css';

function Group({ title, color, items }: { title: string; color: string; items: Candidate[] }) {
  if (!items.length) return null;
  return (
    <section>
      <h2 style={{ color }}>{title}</h2>
      <ul>
        {items.map(({ stock, combination, remaining }) => {
          const change = stock.pct_change ?? 0;
          const tone = change > 0 ? 'var(--gain)' : change < 0 ? 'var(--loss)' : 'var(--flat)';
          return (
            <li key={stock.code}>
              <div className={styles.row}>
                <strong>{stock.name} <small>{stock.code}</small></strong>
                <span style={{ color: tone }}>{formatPrice(stock.price)} {formatChange(stock.pct_change)}</span>
              </div>
              <p>점수 {stock.score ?? '—'} · {combination?.name ?? stock.verdict}</p>
              {remaining.length > 0 && <p className={styles.remaining}>남은 조건: {remaining.map(expandTerms).join(' · ')}</p>}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

type Candidates = ReturnType<typeof homeCandidates>;

export function HomeSummary({ data: { counts } }: { data: Candidates }) {
  return (
    <section className={styles.panel} aria-label="전체 신호 현황">
      <p>{counts.analyzed.toLocaleString('ko-KR')}종목 분석 · 전체 확정 {counts.confirmed} · 핵심조합 충족 {counts.met} · 임박 {counts.imminent} · 준비 {counts.preparing}</p>
    </section>
  );
}

export default function HomeCandidates({ data }: { data: Candidates | null }) {
  const link = <Link href="/screen">스크리너에서 조건으로 탐색</Link>;
  if (!data) return (
    <section className={styles.panel}>
      <p role="status">후보를 불러오지 못했습니다</p>
    </section>
  );

  const { counts, generatedAt, met, imminent, preparing, interest } = data;
  return (
    <section className={styles.panel} aria-label="단계별 관찰 후보">
      <div className={styles.row}>
        <p>전일 마감 기준 · 판정 시각 {formatKST(generatedAt)}</p>
        {link}
      </div>
      {isBatchStale(timestamp(generatedAt), Date.now()) && (
        <p role="alert" style={{ color: 'var(--quality-warn)' }}>오래된 데이터 · 최근 갱신 누락</p>
      )}
      {counts.confirmed === 0 && (
        <p role="status">
          현재 확정 신호가 없습니다.
          {(imminent.length > 0 || preparing.length > 0) && ' 아래에서 신호에 근접한 종목을 확인하세요.'}
        </p>
      )}
      <Group title="핵심조합 충족" color="var(--ink)" items={met} />
      <Group title="신호 임박" color="var(--quality-warn)" items={imminent} />
      <Group title="준비 후보" color="var(--link)" items={preparing} />
      <Group title="일반 관심 종목 · 매매 신호 아님" color="var(--body)" items={interest} />
    </section>
  );
}
