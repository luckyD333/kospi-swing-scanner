import { notice } from './judgeNotice';
import JudgeVotes, { JudgeDiscussion } from './JudgeVotes';
import Link from 'next/link';
import type { CSSProperties } from 'react';
import { formatChange, formatKST, formatPrice, isStale, timestamp } from '@/lib/judge';
import { coreMatchLabel } from '@/lib/labels';
import { ts } from '@/lib/typography';
import type { DiscussionTurn, MusePick, MuseResultsResponse, MuseSummary } from '@/types/muse-results';

const line = '1px solid var(--hairline)';
const row: CSSProperties = { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '8px 14px' };
const muted = ts('caption', 'var(--muted)');
const chip = {
  ...ts('caption', 'var(--link)'), border: line, borderRadius: 'var(--radius-sm)', padding: '3px 8px',
};

function ranked<T extends { rank: number }>(picks: T[]) {
  return [...picks].sort((a, b) => a.rank - b.rank);
}

// AI 추천 목록과 종목 상세가 함께 쓰는 선정 근거
export function PickReport({ pick, discussion }: { pick: MusePick; discussion?: DiscussionTurn[] }) {
  const { filter_passed: passed } = pick;
  return (
    <>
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
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit,minmax(min(100%, 320px),1fr))', gap: 20 }}>
        <div style={{ whiteSpace: 'pre-line' }}>
          <p style={muted}>선정 이유</p>
          <p style={ts('body-md')}>{pick.reason || '—'}</p>
          {pick.counter && (
            <p style={{ ...ts('body-sm', 'var(--body)'), marginTop: 8 }}>
              <span style={ts('caption', 'var(--quality-warn)')}>반대 근거　</span>{pick.counter}
            </p>
          )}
        </div>
        <JudgeVotes pick={pick} discussion={discussion} />
      </div>
    </>
  );
}

function Recommendation({ pick, discussion }: { pick: MusePick; discussion?: DiscussionTurn[] }) {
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
      <PickReport pick={pick} discussion={discussion} />
      <div style={{ ...row, borderTop: line, paddingTop: 12 }}>
        <span>진입 {formatPrice(pick.entry)}</span>
        <span style={{ color: 'var(--quality-bad)' }}>손절 {formatPrice(pick.stop)}</span>
        <span style={{ color: 'var(--quality-good)' }}>목표 {formatPrice(pick.target)}</span>
      </div>
    </article>
  );
}

function History({ history, latest }: { history: MuseSummary[]; latest?: string }) {
  const seen = new Set<number | string>();
  function key(value: string) {
    const time = timestamp(value);
    return Number.isFinite(time) ? time : value;
  }
  if (latest !== undefined) seen.add(key(latest));
  const past = history.filter(({ generated_at }) => {
    const id = key(generated_at);
    if (seen.has(id)) return false;
    seen.add(id);
    return true;
  });
  if (!past.length) return null;
  return (
    <section style={{ marginTop: 40 }}>
      <h2 style={{ ...ts('title-md'), marginBottom: 16 }}>지난 추천</h2>
      {past.map(item => (
        <details key={item.generated_at} style={{ borderTop: line, padding: '16px 0' }}>
          <summary style={{ cursor: 'pointer', color: 'var(--link)' }}>{formatKST(item.generated_at)}</summary>
          <p style={{ ...muted, margin: '12px 0' }}>{item.market_summary}</p>
          {ranked(item.picks ?? []).map(pick => (
            <div key={pick.rank} style={{ ...row, padding: '6px 0' }}>
              {pick.rank}위 {pick.name} <span style={muted}>{pick.code}</span>
              <span style={{ marginLeft: 'auto' }}>{formatPrice(pick.price)}</span>
            </div>
          ))}
        </details>
      ))}
    </section>
  );
}

export default function JudgeList({ data, now }: { data: MuseResultsResponse | null; now: number }) {
  const latest = data?.status === 'ok' ? data.latest : null;
  return (
    <main style={{
      ...ts('body-sm', 'var(--body)'), maxWidth: 1040, margin: 'auto', padding: '40px clamp(16px, 5vw, 40px) 80px',
      overflowWrap: 'anywhere', fontVariantNumeric: 'tabular-nums',
    }}>
      <p style={{ ...muted, position: 'sticky', top: 44, zIndex: 2, background: 'var(--canvas)', padding: '10px 0' }}>{notice}</p>
      <header style={{ marginBottom: 24 }}>
        <div style={row}>
          <h1 style={ts('display-md')}>AI 추천{latest?.picks.length ? ` ${latest.picks.length}종목` : ''}</h1>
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
      </header>
      {!data ? (
        <p role="alert">추천을 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.</p>
      ) : latest?.picks?.length ? (
        ranked(latest.picks).map(pick => (
          <Recommendation key={pick.rank} pick={pick} discussion={latest.discussion} />
        ))
      ) : <p>아직 추천이 없습니다.</p>}
      <History history={data?.history ?? []} latest={latest?.generated_at} />
    </main>
  );
}
