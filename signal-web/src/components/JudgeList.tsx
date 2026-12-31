import { notice } from './judgeNotice';
import JudgeVotes, { JudgeDiscussion } from './JudgeVotes';
import styles from './JudgeList.module.css';
import page from './Page.module.css';
import PageHeader from './PageHeader';
import Link from 'next/link';
import { formatChange, formatKST, formatPrice, isStale } from '@/lib/judge';
import { coreMatchLabel } from '@/lib/labels';
import { llmNotice, summaryFor } from '@/lib/llm-judgments';
import { ts } from '@/lib/typography';
import type { LlmSummaries, LlmSummary } from '@/types/llm-judgment';
import type { DiscussionTurn, MusePick, MuseResultsResponse } from '@/types/muse-results';
import { MetricRow } from './CardShell';
import { confidenceMetric } from './LlmVerdict';

const muted = ts('caption', 'var(--muted)');

function ranked<T extends { rank: number }>(picks: T[]) {
  return [...picks].sort((a, b) => a.rank - b.rank);
}

function PickReason({ pick, columns }: { pick: MusePick; columns?: boolean }) {
  const reasons = [['선정 이유', pick.reason || '—'], ['반대 근거', pick.counter]].filter(([, text]) => text);
  return (
    <dl className={columns ? `${styles.reasons} ${styles.columns}` : styles.reasons}>
      {reasons.map(([label, text]) => (
        <div key={label} data-reason>
          <dt style={muted}>{label}</dt>
          <dd style={{ ...ts('body-sm', 'var(--body)'), whiteSpace: 'pre-line' }}>{text}</dd>
        </div>
      ))}
    </dl>
  );
}

function TechnicalLine({ pick }: { pick: MusePick }) {
  const { filter_passed: passed } = pick;
  return (
    <div className={styles.technical}>
      <span style={ts('button')}>점수 {pick.score?.toFixed(1) ?? '—'} · 단계 {pick.stage || '—'}</span>
      {passed != null && <span style={muted}>50% 필터 {passed ? '통과' : '미통과'}</span>}
      <span style={muted}>추정 승률 {pick.win_prob == null ? '—' : pick.win_prob.toFixed(1) + '%'}</span>
      {pick.core_matches?.map((match, i) => <span key={i} style={muted}>{coreMatchLabel(match)}</span>)}
    </div>
  );
}

// 종목 상세가 쓰는 선정 근거. 목록과 달리 위아래로 쌓는다
export function PickReport({ pick, discussion }: { pick: MusePick; discussion?: DiscussionTurn[] }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
      <PickReason pick={pick} />
      <JudgeVotes pick={pick} discussion={discussion}>
        <section style={{ borderTop: '1px solid var(--hairline)', padding: '10px 0', display: 'grid', gap: 8 }}>
          <h3 style={ts('button')}>기술 분석 (조건식 분석)</h3>
          <TechnicalLine pick={pick} />
        </section>
      </JudgeVotes>
    </div>
  );
}

function Recommendation({ pick, discussion, llm }: { pick: MusePick; discussion?: DiscussionTurn[]; llm?: LlmSummary }) {
  const change = pick.pct_change ?? 0;
  const color = change > 0 ? 'var(--gain)' : change < 0 ? 'var(--loss)' : 'var(--flat)';
  return (
    <article className={styles.card}>
      <div className={styles.summary}>
        <div>
          <span className={styles.rank} style={ts('title-md', 'var(--muted)')}>{pick.rank}</span>
          <h2 className={styles.name} style={ts('title-md')}>
            <Link href={`/signals/${encodeURIComponent(pick.code)}`} prefetch={false}>{pick.name}</Link>
          </h2>
          {' '}<span style={muted}>{pick.code}</span>
        </div>
        <div>
          <strong style={ts('numeric-md')}>{formatPrice(pick.price)}</strong>
          {' '}<span style={ts('button', color)}>{formatChange(pick.pct_change)}</span>
        </div>
        <MetricRow items={[
          { label: '진입가', value: formatPrice(pick.entry), tone: 'var(--link)' },
          { label: '손절가', value: formatPrice(pick.stop), tone: 'var(--quality-bad)' },
          { label: '목표가', value: formatPrice(pick.target), tone: 'var(--quality-good)' },
          confidenceMetric(llm),
        ]} />
      </div>
      <PickReason pick={pick} columns />
      <TechnicalLine pick={pick} />
      <JudgeVotes pick={pick} discussion={discussion} columns />
    </article>
  );
}

export default function JudgeList({ data, now, llm }: {
  data: MuseResultsResponse | null; now: number; llm?: LlmSummaries | null;
}) {
  const latest = data?.status === 'ok' ? data.latest : null;
  return (
    <main className={page.page}>
      <PageHeader
        title={`AI 추천${latest?.picks.length ? ` ${latest.picks.length}종목` : ''}`}
        meta={<>
          {latest && `추천 생성 ${formatKST(latest.generated_at)} · `}
          {notice}
          {latest && isStale(latest.generated_at, now) && (
            <span style={{ color: 'var(--quality-warn)' }}> · 오래된 추천 · 생성 후 2시간 초과</span>
          )}
        </>}
        action={!!latest?.discussion?.length && (
          <JudgeDiscussion turns={latest.discussion} picks={latest.picks} />
        )}
      >
        {latest?.market_summary && <details>
          <summary style={{ cursor: 'pointer', color: 'var(--link)' }}>선정 과정과 제외 종목 보기</summary>
          <p style={{ marginTop: 8 }}>{latest.market_summary}</p>
        </details>}
        {!!latest?.picks.length && <p style={{ ...muted, marginTop: 8 }}>{llmNotice}</p>}
        {llm === null && <p role="alert" style={{ marginTop: 8 }}>AI 판정을 불러오지 못했습니다.</p>}
      </PageHeader>
      {!data ? (
        <p role="alert">추천을 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.</p>
      ) : latest?.picks?.length ? (
        ranked(latest.picks).map(pick => (
          <Recommendation key={pick.rank} pick={pick} discussion={latest.discussion}
            llm={summaryFor(llm, pick.code)} />
        ))
      ) : <p>아직 추천이 없습니다.</p>}
    </main>
  );
}
