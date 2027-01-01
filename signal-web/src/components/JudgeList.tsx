import { notice } from './judgeNotice';
import JudgeVotes, { JudgeDiscussion } from './JudgeVotes';
import Link from 'next/link';
import type { CSSProperties } from 'react';
import { formatChange, formatKST, formatPrice, isStale } from '@/lib/judge';
import { coreMatchLabel } from '@/lib/labels';
import { llmNotice, summaryFor } from '@/lib/llm-judgments';
import { ts } from '@/lib/typography';
import type { LlmSummaries, LlmSummary } from '@/types/llm-judgment';
import type { DiscussionTurn, MusePick, MuseResultsResponse } from '@/types/muse-results';
import LlmVerdict from './LlmVerdict';

const line = '1px solid var(--hairline)';
const row: CSSProperties = { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '8px 14px' };
const muted = ts('caption', 'var(--muted)');
const chip = {
  ...ts('caption', 'var(--link)'), border: line, borderRadius: 'var(--radius-sm)', padding: '3px 8px',
};

function ranked<T extends { rank: number }>(picks: T[]) {
  return [...picks].sort((a, b) => a.rank - b.rank);
}

// AI 분석 목록과 종목 상세가 함께 쓰는 선정 근거
export function PickReport({ pick, discussion }: { pick: MusePick; discussion?: DiscussionTurn[] }) {
  const { filter_passed: passed } = pick;
  return (
    <>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
        <div style={{ whiteSpace: 'pre-line' }}>
          <p style={muted}>선정 이유</p>
          <p style={ts('body-md')}>{pick.reason || '—'}</p>
          {pick.counter && (
            <p style={{ ...ts('body-sm', 'var(--body)'), marginTop: 8 }}>
              <span style={ts('caption', 'var(--quality-warn)')}>반대 근거　</span>{pick.counter}
            </p>
          )}
        </div>
        <JudgeVotes pick={pick} discussion={discussion}>
          <section style={{ borderTop: line, paddingTop: 10 }}>
            <h3 style={ts('button')}>기술 분석 (조건식 분석)</h3>
            <div style={row}>
              <span style={ts('button')}>점수 {pick.score?.toFixed(1) ?? '—'} · 단계 {pick.stage || '—'}</span>
              {passed != null && (
                <span style={{ ...chip, color: passed ? 'var(--quality-good)' : 'var(--quality-warn)' }}>
                  50% 필터 {passed ? '통과' : '미통과'}
                </span>
              )}
              <span style={muted}>추정 승률 {pick.win_prob == null ? '—' : pick.win_prob.toFixed(1) + '%'}</span>
              {pick.core_matches?.map((match, i) => <span key={i} style={muted}>{coreMatchLabel(match)}</span>)}
            </div>
          </section>
        </JudgeVotes>
      </div>
    </>
  );
}

function Recommendation({ pick, discussion, llm }: { pick: MusePick; discussion?: DiscussionTurn[]; llm?: LlmSummary }) {
  const change = pick.pct_change ?? 0;
  const color = change > 0 ? 'var(--gain)' : change < 0 ? 'var(--loss)' : 'var(--flat)';
  return (
    <article style={{ borderTop: line, padding: '24px 0', display: 'grid', gap: 14 }}>
      <div style={row}>
        <span style={ts('title-md', 'var(--accent)')}>{pick.rank}위</span>
        <h2 style={ts('title-md')}>
          <Link href={`/signals/${encodeURIComponent(pick.code)}`} prefetch={false} style={{ color: 'inherit' }}>{pick.name}</Link>
        </h2>
        <span style={muted}>{pick.code}</span>
        <div style={{ ...row, marginLeft: 'auto' }}>
          <strong style={ts('numeric-md')}>{formatPrice(pick.price)}</strong>
          <span style={ts('button', color)}>{formatChange(pick.pct_change)}</span>
        </div>
      </div>
      <LlmVerdict summary={llm} />
      <PickReport pick={pick} discussion={discussion} />
    </article>
  );
}

export default function JudgeList({ data, now, llm }: {
  data: MuseResultsResponse | null; now: number; llm?: LlmSummaries | null;
}) {
  const latest = data?.status === 'ok' ? data.latest : null;
  return (
    <main style={{
      ...ts('body-sm', 'var(--body)'), maxWidth: 1040, margin: 'auto', padding: '40px clamp(16px, 5vw, 40px) 80px',
      overflowWrap: 'anywhere', fontVariantNumeric: 'tabular-nums',
    }}>
      <p style={{ ...muted, position: 'sticky', top: 44, zIndex: 2, background: 'var(--canvas)', padding: '10px 0' }}>{notice}</p>
      <header style={{ marginBottom: 24 }}>
        <div style={row}>
          <h1 style={ts('display-md')}>AI 분석{latest?.picks.length ? ` ${latest.picks.length}종목` : ''}</h1>
          {!!latest?.discussion?.length && (
            <JudgeDiscussion turns={latest.discussion} picks={latest.picks} />
          )}
          {latest && <span style={muted}>추천 생성 {formatKST(latest.generated_at)} · 2분마다 조회</span>}
          {latest && isStale(latest.generated_at, now) && (
            <span style={{ ...chip, color: 'var(--quality-warn)' }}>오래된 추천 · 생성 후 2시간 초과</span>
          )}
        </div>
        {latest?.market_summary && <details style={{ marginTop: 16 }}>
          <summary style={{ cursor: 'pointer', color: 'var(--link)' }}>선정 과정과 제외 종목 보기</summary>
          <p style={{ marginTop: 8 }}>{latest.market_summary}</p>
        </details>}
        {!!latest?.picks.length && <p style={{ ...muted, marginTop: 16 }}>{llmNotice}</p>}
        {llm === null && <p role="alert" style={{ marginTop: 8 }}>AI 판정을 불러오지 못했습니다.</p>}
      </header>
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
