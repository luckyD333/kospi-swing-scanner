import Link from 'next/link';
import { candidateStages, type homeCandidates, type StagedCandidate } from '@/lib/home-candidates';
import { directionOf } from '@/lib/home-grid';
import { isBatchStale } from '@/lib/judge-screen';
import { expandTerms } from '@/lib/labels';
import { timestamp, formatKST, formatChange } from '@/lib/judge';
import { ts } from '@/lib/typography';
import page from './Page.module.css';
import styles from './HomeCandidates.module.css';

type Candidates = ReturnType<typeof homeCandidates>;

const CHANGE_COLOR = { up: 'var(--gain)', down: 'var(--loss)', flat: 'var(--flat)' };

function CandidateTable({ label, items, showRemaining }: { label: string; items: StagedCandidate[]; showRemaining: boolean }) {
  return (
    <table className={`${page.table} ${styles.list}`} aria-label={label}>
      <thead>
        <tr>
          <th>종목</th>
          <th className={page.num}>현재가</th>
          <th className={page.num}>등락률</th>
          <th className={page.num}>점수</th>
          <th>단계</th>
          <th>판정</th>
          {showRemaining && <><th>남은 조건</th><th>핵심조합</th></>}
        </tr>
      </thead>
      <tbody>
        {items.map(({ stock, combination, remaining }) => (
          <tr key={stock.code}>
            <td className={styles.name}>
              <Link href={`/signals/${encodeURIComponent(stock.code)}`} prefetch={false}>{stock.name}</Link>
              {' '}<span style={ts('caption', 'var(--muted)')}>{stock.code}</span>
            </td>
            <td className={page.num}>{stock.price.toLocaleString('ko-KR')}</td>
            <td className={page.num} style={{ color: CHANGE_COLOR[directionOf(stock.pct_change)] }}>{formatChange(stock.pct_change)}</td>
            <td className={`${page.num} ${styles.extra}`} data-label="점수">{stock.score ?? '—'}</td>
            <td className={styles.extra} data-label="단계">{stock.stage_name || '—'}</td>
            <td className={styles.extra} data-label="판정">{stock.verdict || '—'}</td>
            {showRemaining && <>
              <td className={styles.remaining} data-label="남은 조건">{remaining.map(expandTerms).join(' · ') || '없음'}</td>
              <td className={styles.extra} data-label="핵심조합">{combination?.name ?? '—'}</td>
            </>}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

// 화면 제목 아래 meta 의 <p> 안에 들어가므로 태그 없이 글만 돌려준다.
export function HomeSummary({ data: { counts, baseDates, generatedAt } }: { data: Candidates }) {
  return [
    `${counts.analyzed.toLocaleString('ko-KR')}종목 분석`,
    `전체 확정 ${counts.confirmed}`,
    counts.met > 0 && `핵심조합 충족 ${counts.met}`,
    counts.imminent > 0 && `임박 ${counts.imminent}`,
    counts.preparing > 0 && `준비 ${counts.preparing}`,
    counts.interest > 0 && `일반 관심 ${counts.interest}`,
    baseDates.length > 0 && `종가 기준일 ${baseDates[0]}${baseDates.length > 1 ? ' ~ ' + baseDates.at(-1) : ''}`,
    `판정 생성 ${formatKST(generatedAt)}`,
  ].filter(Boolean).join(' · ');
}

export default function HomeCandidates({ data }: { data: Candidates | null }) {
  if (!data) return <p role="status" className={styles.warn}>후보를 불러오지 못했습니다</p>;

  const { counts, generatedAt, imminent, preparing } = data;
  const stages = candidateStages(data);
  return (
    <section aria-label="단계별 관찰 후보">
      {isBatchStale(timestamp(generatedAt), Date.now()) && (
        <p role="alert" className={styles.warn}>오래된 데이터 · 최근 갱신 누락</p>
      )}
      {counts.confirmed === 0 && (
        <p role="status">
          현재 확정 신호가 없습니다.
          {(imminent.length > 0 || preparing.length > 0) && ' 아래에서 신호에 근접한 종목을 확인하세요.'}
        </p>
      )}
      {stages.length === 0 && <p role="status">표시할 후보가 없습니다</p>}
      {stages.map(({ key, label, items }) => (
        <section key={key} className={page.section}>
          <h2>
            {label}{' '}
            <span style={ts('caption', 'var(--muted)')}>{`${counts[key]}종목 중 점수순 ${items.length}종목`}</span>
          </h2>
          <CandidateTable label={label} items={items} showRemaining={key !== 'interest'} />
        </section>
      ))}
    </section>
  );
}
