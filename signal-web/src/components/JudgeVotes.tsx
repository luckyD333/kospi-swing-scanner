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


interface Group {
  title: string;
  conclusion?: string | null;
  tally: string | null; // 안건이 아니면 null
  total: number;
  members: Member[];
  judges?: boolean;
}

function meetingGroups({ group_conclusions: conclusions, expert1_votes: experts, expert2_votes: masters, judges24: votes, votes_detail: detail }: MusePick) {
  const styleVotes = (Object.keys(periods) as (keyof typeof periods)[]).flatMap(style => {
    const count = masters?.[style];
    return count == null ? [] : [{ style, count }];
  });
  const support = styleVotes.reduce((sum, { count }) => sum + count, 0);
  const masterTotal = styleVotes.length * 4;
  const groups: Group[] = [
    {
      conclusion: conclusions?.expert, title: '전문가 회의', total: 6, members: detail?.expert1 ?? [],
      tally: experts == null ? null : `찬성 ${experts}/6`,
    },
    {
      conclusion: conclusions?.masters, title: '거장 판정', total: masterTotal, members: detail?.masters?.filter(m => masters?.[m.style] != null) ?? [],
      tally: masterTotal
        ? `찬성 ${support}/${masterTotal} (${styleVotes.map(v => `${periods[v.style]} ${v.count}/4`).join(' · ')})` : null,
    },
    {
      conclusion: conclusions?.judges, title: '규칙 판정', total: 24, members: detail?.judges24 ?? [], judges: true,
      tally: votes ? `매수 ${votes.buy} · 중립 ${votes.neutral} · 매도 ${votes.sell} · 유보 ${votes.hold}` : null,
    },
  ];
  return groups.filter(group => group.tally != null || group.conclusion);
}

function GroupSection({ conclusion, title, tally, total, members, judges }: Group) {
  return (
    <section>
      <h3 className={styles.divider}>{title}
        {members.length > 0 && members.length < total &&
          <span style={caption}>일부 명단 {members.length}/{total}명 기준</span>}
      </h3>
      {members.length > 0 && <ul style={{ listStyle: 'none' }}>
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
      </ul>}
      {!members.length && <div style={caption}>명단 미제공</div>}
      <div className={styles.conclusion}>
        <strong>최종 회의 결론</strong>
        {conclusion ? <p>{conclusion}</p> : <span style={caption}>결론 미제공 · 집계 기반 요약</span>}
        <div>{tally}</div>
      </div>
    </section>
  );
}

const isFinal = ({ role, stance }: DiscussionTurn) => role === '의장' && stance === 'final';

// 이 종목의 발언과, 종목을 지정하지 않은 최종 결론만 저장된 순서대로 고른다.
function pickTurns(pick: MusePick, discussion: DiscussionTurn[] = []) {
  const code = pick.code.toUpperCase();
  return discussion.filter(turn => turn.code ? turn.code.toUpperCase() === code : isFinal(turn));
}

export default function JudgeVotes({ pick, discussion }: { pick: MusePick; discussion?: DiscussionTurn[] }) {
  const { expert1_votes: experts, expert2_votes: masters, judges24: votes } = pick;
  const groups = meetingGroups(pick);
  const turns = pickTurns(pick, discussion);
  const members = groups.flatMap(group => group.members);
  // 같은 이름이면 마지막 그룹인 규칙 판정의 매수 의견을 우선 표시한다.
  const supporters = new Map<string, Member>();
  for (const member of members) {
    if (member.stance === 'buy' || member.stance === 'for') supporters.set(member.name.trim(), member);
  }
  const noSupport = supporters.size === 0 && votes?.buy === 0 && !experts
    && !Object.values(masters ?? {}).some(count => (count ?? 0) > 0);
  return (
    <div style={{ ...ts('button', 'var(--body-strong)'), lineHeight: 1.7, minWidth: 0 }}>
      <p>규칙 판정 {groups.find(group => group.judges)?.tally ?? '안건 아님'}</p>
      {experts != null && !pick.votes_detail?.expert1?.length &&
        <p>전문가 회의 찬성 {experts}/6 · 명단 미제공</p>}
      {noSupport ? <p style={caption}>매수 의견 없음</p> : <Supporters members={[...supporters.values()]} />}
      {(groups.length > 0 || turns.length > 0) && (
        <ChatDialog button="회의 내용" title={pick.name + ' 회의 내용'}>
          {groups.map(group => <GroupSection key={group.title} {...group} />)}
          {turns.length > 0 && (
            <section>
              <h3 className={styles.divider}>최종 추천 논의</h3>
              <Turns turns={turns} picks={[pick]} />
            </section>
          )}
        </ChatDialog>
      )}
    </div>
  );
}

function ChatDialog({ button, title, children }: {
  button: string; title: string; children: React.ReactNode;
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
        </header>
        <div ref={messages} className={styles.messages}>
          {children}
        </div>
      </dialog>
    </>
  );
}

const roleLabels: Record<DiscussionTurn['role'], string> = {
  전문가: '전문가', 거장: '거장 판정', 판정단: '규칙 판정', 의장: '의장',
};

function Turns({ turns, picks }: { turns: DiscussionTurn[]; picks: MusePick[] }) {
  const names = new Map(picks.map(pick => [pick.code.toUpperCase(), pick.name]));
  return turns.map((turn, i) => {
    const { speaker, role, stance, text, code } = turn;
    const stock = code?.toUpperCase();
    const chair = role === '의장';
    const final = isFinal(turn);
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
          <strong>{speaker} · {roleLabels[role]}</strong>
          {chair && <strong> · {final ? '최종 결론' : '진행'}</strong>}
          {label && <span> · {label}</span>}
          <p style={{ whiteSpace: 'pre-wrap' }}>{text}</p>
        </div>
      </div>
    );
  });
}

export function JudgeDiscussion({ turns, picks }: { turns: DiscussionTurn[]; picks: MusePick[] }) {
  return (
    <ChatDialog button="추천 논의" title="AI 추천 논의">
      <Turns turns={turns} picks={picks} />
    </ChatDialog>
  );
}
