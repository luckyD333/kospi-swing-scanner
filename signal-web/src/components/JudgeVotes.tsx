'use client';

import { useEffect, useId, useState } from 'react';
import { ts } from '@/lib/typography';
import type { MusePick, MuseVotesDetail } from '@/types/muse-results';

type Member = NonNullable<MuseVotesDetail[keyof MuseVotesDetail]>[number];
const periods = { short: '단기', mid: '중기', long: '장기' };
const labels = { for: '찬성', against: '반대', buy: '매수', sell: '매도', neutral: '중립', hold: '유보' };
const colors = {
  for: 'var(--gain)', buy: 'var(--gain)', against: 'var(--loss)', sell: 'var(--loss)',
  neutral: 'var(--muted)', hold: 'var(--quality-warn)',
};
const line = '1px solid var(--hairline)';
const row = { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 6 } as const;
const caption = ts('caption', 'var(--muted)');

function nameOf(member: Member) {
  return 'style' in member ? periods[member.style] + ' · ' + member.name : member.name;
}

function Avatar({ member }: { member: Member }) {
  return (
    <span aria-hidden style={{
      ...ts('caption', 'var(--ink)'), display: 'grid', placeItems: 'center', flex: '0 0 24px',
      height: 24, borderRadius: '50%', border: '1px solid ' + colors[member.stance],
      background: 'var(--hairline)',
    }}>{Array.from(member.name)[0]}</span>
  );
}

function Supporters({ members }: { members: Member[] }) {
  const id = useId();
  const [active, setActive] = useState<number | null>(null);
  const supporters = members.filter(m => m.stance === 'for' || m.stance === 'buy');
  const current = active == null ? undefined : supporters[active];
  const open = current != null;
  useEffect(() => {
    if (!open) return;
    function dismiss(event: KeyboardEvent) {
      if (event.key === 'Escape') setActive(null);
    }
    window.addEventListener('keydown', dismiss);
    return () => window.removeEventListener('keydown', dismiss);
  }, [open]);

  if (!supporters.length) return null;
  return (
    <div style={{ ...row, position: 'relative', margin: '6px 0 12px' }}
      onPointerLeave={event => { if (event.pointerType === 'mouse') setActive(null); }} onBlur={() => setActive(null)}>
      {supporters.map((member, i) => (
        <button key={i} type="button" aria-label={nameOf(member) + ' · ' + labels[member.stance]}
          aria-describedby={active === i ? id : undefined}
          onPointerEnter={event => { if (event.pointerType === 'mouse') setActive(i); }}
          onFocus={() => setActive(i)}
          onClick={event => { event.currentTarget.focus(); setActive(i); }}
          style={{
            ...ts('caption', 'var(--body-strong)'), display: 'flex', alignItems: 'center', gap: 6,
            overflowWrap: 'anywhere', cursor: 'pointer', border: line, borderRadius: 'var(--radius-pill)', maxWidth: '100%',
            background: active === i ? 'var(--hairline)' : 'transparent', padding: '4px 10px 4px 4px',
          }}>
          <Avatar member={member} /><span>{nameOf(member)}</span>
        </button>
      ))}
      {current && (
        <div id={id} role="tooltip" style={{
          ...ts('caption', 'var(--ink)'), position: 'absolute', top: '100%', left: 0, zIndex: 1,
          background: 'var(--hairline)', padding: '9px 12px', borderRadius: '2px 14px 14px',
          maxHeight: 'min(16rem, 35vh)', overflowY: 'auto', overflowWrap: 'anywhere',
          maxWidth: '100%', lineHeight: 1.6, boxShadow: '0 4px 14px #0006',
        }}>
          {nameOf(current)} · {labels[current.stance]}{current.reason && ' — ' + current.reason}
        </div>
      )}
    </div>
  );
}

function Roster({ title, members, total, judges }: { title: string; total: number; members: Member[]; judges: boolean }) {
  if (!members.length) return null;
  const basis = members.length < total
    ? `일부 명단 ${members.length}/${total}명 기준`
    : `상세 명단 ${members.length}명 기준`;
  const stances: Member['stance'][] = judges ? ['buy', 'sell', 'neutral', 'hold'] : ['for', 'against', 'neutral', 'hold'];
  const counts = stances.map(stance => ({
    stance, count: members.filter(m => m.stance === stance).length,
    label: judges && stance === 'hold' ? '보유' : labels[stance],
  }));
  return (
    <section style={{ borderTop: line, marginTop: 12, paddingTop: 12 }}>
      <h3 style={ts('button')}>{title} <span style={caption}>{basis}</span></h3>
      <div role="img" aria-label={title + ' 투표 분포 ' + counts.map(c => c.label + ' ' + c.count).join(', ') + ' · ' + basis}
        style={{ display: 'flex', height: 7, borderRadius: 4, overflow: 'hidden', margin: '8px 0' }}>
        {counts.map(({ stance, count }) => (
          <span key={stance} style={{ flex: count, background: colors[stance] }} />
        ))}
      </div>
      <div style={{ ...row, ...caption, gap: 10 }}>
        {counts.map(({ stance, label, count }) => (
          <span key={stance}><span style={{ color: colors[stance] }}>●</span> {label} {count}</span>
        ))}
      </div>
      {members.map((member, i) => (
        <div key={i} style={{ display: 'flex', gap: 8, marginTop: 12 }}>
          <Avatar member={member} />
          <div style={{ minWidth: 0 }}>
            {nameOf(member)}　<span style={ts('caption', colors[member.stance])}>
              {judges && member.stance === 'hold' ? '보유' : labels[member.stance]}
            </span>
            {member.reason && <p style={{
              ...ts('caption', 'var(--body)'), lineHeight: 1.6, marginTop: 4,
              padding: '6px 10px', border: line, borderRadius: '2px 12px 12px',
            }}>{member.reason}</p>}
          </div>
        </div>
      ))}
    </section>
  );
}

export default function JudgeVotes({ pick }: { pick: MusePick }) {
  const { expert1_votes: experts, expert2_votes: masters, judges24: votes, votes_detail: detail } = pick;
  const styles = Object.keys(periods) as (keyof typeof periods)[];
  const activeStyles = styles.filter(style => masters?.[style] != null);
  const groups = [
    {
      title: '전문가 판정1', total: 6, members: experts == null ? [] : detail?.expert1 ?? [],
      summary: experts != null ? '　' + experts + '/6' : ' 안건 아님',
    },
    {
      title: '거장', total: activeStyles.length * 4,
      members: detail?.masters?.filter(member => activeStyles.includes(member.style)) ?? [],
      summary: masters ? '　' + styles.map(style =>
        periods[style] + ' ' + (masters[style] == null ? '안건 아님' : masters[style] + '/4')
      ).join(' · ') : ' 안건 아님',
    },
    {
      title: '판정단', total: 24, members: votes ? detail?.judges24 ?? [] : [], judges: true,
      summary: votes ? ` 24명　매수 ${votes.buy} · 중립 ${votes.neutral} · 매도 ${votes.sell} · 유보 ${votes.hold}` : ' 안건 아님',
    },
  ];
  return (
    <div style={{ ...ts('button', 'var(--body-strong)'), lineHeight: 1.7, minWidth: 0 }}>
      {groups.map(group => (
        <div key={group.title}>
          <p>{group.title}{group.summary}</p>
          <Supporters members={group.members} />
        </div>
      ))}
      {groups.some(g => g.members.length) && (
        <details style={{ marginTop: 10 }}>
          <summary style={{ cursor: 'pointer', color: 'var(--link)', padding: '6px 0' }}>투표 상세</summary>
          {groups.map(group => <Roster key={group.title} {...group} judges={!!group.judges} />)}
        </details>
      )}
    </div>
  );
}
