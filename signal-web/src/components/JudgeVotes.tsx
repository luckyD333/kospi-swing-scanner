'use client';

import { useEffect, useId, useRef, useState } from 'react';
import { ts } from '@/lib/typography';
import styles from './JudgeVotes.module.css';
import { notice } from './judgeNotice';
import type { DiscussionTurn, MusePick, MuseVotesDetail } from '@/types/muse-results';

type Member = NonNullable<MuseVotesDetail[keyof MuseVotesDetail]>[number];
const periods = { short: '단기', mid: '중기', long: '장기' };
const labels = { for: '매수', against: '반대', buy: '매수', sell: '매도', neutral: '중립', hold: '유보' };
const colors = {
  for: 'var(--gain)', buy: 'var(--gain)', against: 'var(--loss)', sell: 'var(--loss)',
  neutral: 'var(--muted)', hold: 'var(--quality-warn)',
};
const line = '1px solid var(--hairline)';
const row = { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 6 } as const;
const caption = ts('caption', 'var(--muted)');


function Avatar({ member }: { member: Member }) {
  return (
    <span aria-hidden style={{
      ...ts('caption', 'var(--ink)'), display: 'grid', placeItems: 'center', flex: '0 0 24px',
      height: 24, borderRadius: '50%', border: '1px solid ' + colors[member.stance],
      background: 'var(--hairline)',
    }}>{Array.from(member.name)[0]}</span>
  );
}

function Supporters({ members: supporters }: { members: Member[] }) {
  const id = useId();
  const [active, setActive] = useState<number | null>(null);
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
        <button key={i} type="button" aria-label={member.name + ' · ' + labels[member.stance]}
          aria-describedby={active === i ? id : undefined}
          onPointerEnter={event => { if (event.pointerType === 'mouse') setActive(i); }}
          onFocus={() => setActive(i)}
          onClick={event => { event.currentTarget.focus(); setActive(i); }}
          style={{
            ...ts('caption', 'var(--body-strong)'), display: 'flex', alignItems: 'center', gap: 6,
            overflowWrap: 'anywhere', cursor: 'pointer', border: line, borderRadius: 'var(--radius-pill)', maxWidth: '100%',
            background: active === i ? 'var(--hairline)' : 'transparent', padding: '4px 10px 4px 4px',
          }}>
          <Avatar member={member} /><span>{member.name}</span>
        </button>
      ))}
      {current && (
        <div id={id} role="tooltip" style={{
          ...ts('caption', 'var(--ink)'), position: 'absolute', top: '100%', left: 0, zIndex: 1,
          background: 'var(--hairline)', padding: '9px 12px', borderRadius: '2px 14px 14px',
          maxHeight: 'min(16rem, 35vh)', overflowY: 'auto', overflowWrap: 'anywhere',
          maxWidth: '100%', lineHeight: 1.6, boxShadow: '0 4px 14px #0006',
        }}>
          {current.name} · {labels[current.stance]}{current.reason && ' — ' + current.reason}
        </div>
      )}
    </div>
  );
}


function Roster({ title, members, total, judges }: {
  title: string; total: number; members: Member[]; judges?: boolean;
}) {
  if (!members.length) return null;
  return (
    <section>
      <h3 className={styles.divider}>{title}
        {members.length < total && <span style={caption}>일부 명단 {members.length}/{total}명 기준</span>}
      </h3>
      <ul style={{ listStyle: 'none' }}>
        {members.map((member, i) => (
          <li key={i} style={{ display: 'flex', gap: 8, marginBottom: 12 }}>
            <Avatar member={member} />
            <div className={styles.bubble}>
              <strong>{member.name}</strong>
              {'style' in member && <span style={caption}> · {periods[member.style]}</span>}
              <span style={ts('caption', colors[member.stance])}>
                {' · '}{!judges && member.stance === 'hold' ? '보유' : labels[member.stance]}
              </span>
              {member.reason && <p style={{ whiteSpace: 'pre-wrap' }}>{member.reason}</p>}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function JudgeVotes({ pick }: { pick: MusePick }) {
  const { expert1_votes: experts, expert2_votes: masters, judges24: votes, votes_detail: detail } = pick;
  const groups = [
    { title: '전문가 회의', total: 6, members: experts == null ? [] : detail?.expert1 ?? [] },
    {
      title: '거장 회의', total: Object.values(masters ?? {}).filter(v => v != null).length * 4,
      members: detail?.masters?.filter(m => masters?.[m.style] != null) ?? [],
    },
    { title: '판정단', total: 24, members: votes ? detail?.judges24 ?? [] : [], judges: true },
  ];
  const members = groups.flatMap<Member>(group => group.members);
  // 같은 이름이면 마지막 그룹인 판정단의 매수 의견을 우선 표시한다.
  const supporters = new Map<string, Member>();
  for (const member of members) {
    if (member.stance === 'buy' || member.stance === 'for') supporters.set(member.name.trim(), member);
  }
  const noSupport = supporters.size === 0 && votes?.buy === 0 && !experts
    && !Object.values(masters ?? {}).some(count => (count ?? 0) > 0);
  const summary = votes
    ? `매수 ${votes.buy} · 중립 ${votes.neutral} · 매도 ${votes.sell} · 유보 ${votes.hold}`
    : '안건 아님';
  return (
    <div style={{ ...ts('button', 'var(--body-strong)'), lineHeight: 1.7, minWidth: 0 }}>
      <p>판정단 {summary}</p>
      {noSupport ? <p style={caption}>매수 의견 없음</p> : <Supporters members={[...supporters.values()]} />}
      {!!members.length && (
        <ChatDialog button="투표 상세" title={pick.name + ' 투표 상세'} summary={summary}>
          {groups.map(group => <Roster key={group.title} {...group} />)}
        </ChatDialog>
      )}
    </div>
  );
}

function ChatDialog({ button, title, summary, children }: {
  button: string; title: string; summary?: string; children: React.ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const messages = useRef<HTMLDivElement>(null);
  return (
    <>
      <button type="button" className={styles.action} aria-haspopup="dialog" ref={trigger}
        onClick={() => {
          dialog.current?.showModal();
          if (messages.current) messages.current.scrollTop = 0;
        }}>{button}</button>
      <dialog className={styles.dialog} ref={dialog} aria-label={title}
        onCancel={event => { event.preventDefault(); dialog.current?.close(); }}
        onClose={() => trigger.current?.focus()}>
        <header>
          <div style={{ ...row, justifyContent: 'space-between' }}>
            <h2 style={ts('title-md')}>{title}</h2>
            <button className={styles.action} type="button" onClick={() => dialog.current?.close()}>닫기</button>
          </div>
          <p style={caption}>{notice}</p>
          {summary && <p>판정단 {summary}</p>}
        </header>
        <div ref={messages} className={styles.messages}>
          {children}
        </div>
      </dialog>
    </>
  );
}

export function JudgeDiscussion({ turns, picks }: { turns: DiscussionTurn[]; picks: MusePick[] }) {
  const names = new Map(picks.map(pick => [pick.code.toUpperCase(), pick.name]));
  return (
    <ChatDialog button="추천 논의" title="AI 추천 논의">
      {turns.map(({ speaker, role, stance, text, code }, i) => {
        const stock = code?.toUpperCase();
        const chair = role === '의장';
        const final = chair && stance === 'final';
        const label = stance === 'hold' && (role === '전문가' || role === '거장')
          ? '보유' : stance && stance !== 'final' ? labels[stance] : null;
        return (
          <div key={i} className={styles.turn}>
            {stock !== turns[i - 1]?.code?.toUpperCase() && (
              <h3 className={styles.divider}>
                {stock ? [names.get(stock), stock].filter(Boolean).join(' · ') : '전체 논의'}
              </h3>
            )}
            <div className={[styles.bubble, chair && styles.chair, final && styles.final].filter(Boolean).join(' ')}>
              <strong>{speaker} · {role}</strong>
              {chair && <strong> · {final ? '최종 합의' : '진행'}</strong>}
              {label && <span> · {label}</span>}
              <p style={{ whiteSpace: 'pre-wrap' }}>{text}</p>
            </div>
          </div>
        );
      })}
    </ChatDialog>
  );
}
