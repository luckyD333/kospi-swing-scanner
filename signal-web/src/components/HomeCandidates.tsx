import Link from 'next/link';
import { candidateStages, type homeCandidates, type StagedCandidate } from '@/lib/home-candidates';
import { directionOf } from '@/lib/home-grid';
import { isBatchStale } from '@/lib/judge-screen';
import { expandTerms } from '@/lib/labels';
import { timestamp, formatKST, formatChange } from '@/lib/judge';
import CardShell, { MetricRow } from './CardShell';
import cardStyles from './Card.module.css';
import styles from './HomeCandidates.module.css';

function CandidateCard({ candidate, index }: { candidate: StagedCandidate; index: number }) {
  const { stock, combination, remaining, label, tone } = candidate;
  return (
    <CardShell
      name={stock.name} ticker={stock.code} index={index} badges={[{ label, tone }]}
      priceDisplay={stock.price.toLocaleString('ko-KR')} changeDisplay={formatChange(stock.pct_change)}
      direction={directionOf(stock.pct_change)}
    >
      <MetricRow items={[
        { label: '점수', value: stock.score ?? '—' },
        { label: '단계', value: stock.stage_name || '—' },
        { label: '판정', value: stock.verdict || '—' },
      ]} />
      {combination && <p className={cardStyles.note}>핵심조합: {combination.name}</p>}
      {remaining.length > 0 && <p className={cardStyles.note}>남은 조건: {remaining.map(expandTerms).join(' · ')}</p>}
    </CardShell>
  );
}

type Candidates = ReturnType<typeof homeCandidates>;

export function HomeSummary({ data: { counts } }: { data: Candidates }) {
  return (
    <section className={styles.panel} aria-label="전체 신호 현황">
      <p>{counts.analyzed.toLocaleString('ko-KR')}종목 분석 · 전체 확정 {counts.confirmed} · 핵심조합 충족 {counts.met} · 임박 {counts.imminent} · 준비 {counts.preparing} · 일반 관심 {counts.interest}</p>
    </section>
  );
}

export default function HomeCandidates({ data }: { data: Candidates | null }) {
  if (!data) return (
    <section className={styles.panel}>
      <p role="status">후보를 불러오지 못했습니다</p>
    </section>
  );

  const { counts, generatedAt, baseDates, imminent, preparing } = data;
  const stages = candidateStages(data);
  return (
    <section aria-label="단계별 관찰 후보">
      <div className={styles.panel}>
        <div className={styles.row}>
          <p>{baseDates.length > 0 && `종가 기준일 ${baseDates[0]}${baseDates.length > 1 ? ' ~ ' + baseDates.at(-1) : ''} · `}
            판정 생성 {formatKST(generatedAt)} · 2분마다 조회</p>
          <Link href="/screen">스크리너에서 조건으로 탐색</Link>
        </div>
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
      </div>
      {stages.map(({ key, label, items }) => (
        <section key={key} aria-labelledby={'stage-' + key}>
          <h2 id={'stage-' + key} className={styles.stage}>{label} · 전체 {counts[key]}종목 중 {items.length}종목 표시</h2>
          <ul className="card-grid">
            {items.map((candidate, i) => (
              <li key={candidate.stock.code}><CandidateCard candidate={candidate} index={i} /></li>
            ))}
          </ul>
        </section>
      ))}
    </section>
  );
}
