'use client';

import { useEffect, useId, useRef, useState } from 'react';
import SpeakerAvatar from './SpeakerAvatar';
import { isMasterSpeaker, speakerKey } from '@/lib/avatars';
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
          <SpeakerAvatar name={member.name} color={colors[member.stance]} /><span>{member.name}</span>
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
  role: Exclude<DiscussionTurn['role'], '의장'>;
  turns: DiscussionTurn[];
}

function meetingGroups({ code, group_conclusions: conclusions, expert1_votes: experts, expert2_votes: masters, judges24: votes, votes_detail: detail }: MusePick, discussion: DiscussionTurn[] = []) {
  const styleVotes = (Object.keys(periods) as (keyof typeof periods)[]).flatMap(style => {
    const count = masters?.[style];
    return count == null ? [] : [{ style, count }];
  });
  const support = styleVotes.reduce((sum, { count }) => sum + count, 0);
  const masterTotal = styleVotes.length * 4;
  const masterNames = new Set(detail?.masters?.map(m => speakerKey(m.name)));
  const judges = detail?.judges24?.filter(m => !isMasterSpeaker(m.name) && !masterNames.has(speakerKey(m.name)));
  const groups: Group[] = [
    {
      role: '전문가', turns: [],
      conclusion: conclusions?.expert, title: '전문가 회의', total: 6, members: detail?.expert1 ?? [],
      tally: experts == null ? null : `찬성 ${experts}/6`,
    },
    {
      role: '거장', turns: [],
      conclusion: conclusions?.masters, title: '거장 판정', total: masterTotal, members: detail?.masters?.filter(m => masters?.[m.style] != null) ?? [],
      tally: masterTotal
        ? `찬성 ${support}/${masterTotal} (${styleVotes.map(v => `${periods[v.style]} ${v.count}/4`).join(' · ')})` : null,
    },
    {
      role: '판정단', turns: [],
      conclusion: conclusions?.judges, title: '판정단 · 규칙 판정', total: 12, members: judges ?? [],
      tally: votes ? `전체 24명 집계 · 매수 ${votes.buy} · 중립 ${votes.neutral} · 매도 ${votes.sell} · 유보 ${votes.hold}` : null,
    },
  ];
  for (const turn of discussion) {
    if (isFinal(turn) || turn.code?.toUpperCase() !== code.toUpperCase()) continue;
    // 명시된 역할 우선. 화자명은 한 그룹에서만 확인될 때 사용한다.
    const direct = groups.find(group => group.role === turn.role);
    const speaker = turn.speaker.trim();
    const matches = groups.filter(group => group.role === speaker ||
      group.members.some(member => member.name.trim() === speaker));
    const group = direct ?? (speaker && matches.length === 1 ? matches[0] : undefined);
    group?.turns.push(turn);
  }
  return groups.filter(group => group.tally != null || group.conclusion || group.turns.length);
}

function GroupSection({ conclusion, title, tally, total, members, role, turns, pick }: Group & { pick: MusePick }) {
  return (
    <section>
      <h3 className={styles.divider}>{title}
        {members.length > 0 && members.length < total &&
          <span style={caption}>일부 명단 {members.length}/{total}명 기준</span>}
      </h3>
      {members.length > 0 && <ul style={{ listStyle: 'none' }}>
        {members.map((member, i) => (
          <li key={i} style={{ display: 'flex', gap: 8, marginBottom: 12 }}>
            <SpeakerAvatar name={member.name} color={colors[member.stance]} />
            <div className={styles.bubble}>
              <strong>{member.name}</strong>
              {'style' in member && <span style={caption}> · {periods[member.style]}</span>}
              <span style={ts('caption', colors[member.stance])}>
                {' · '}{role !== '판정단' && member.stance === 'hold' ? '보유' : labels[member.stance]}
              </span>
              {member.reason && <p style={{ whiteSpace: 'pre-wrap' }}>{member.reason}</p>}
            </div>
          </li>
        ))}
      </ul>}
      {!members.length && <div style={caption}>명단 미제공</div>}
      <Turns turns={turns} picks={[pick]} />
      {(conclusion || tally) && <div className={styles.conclusion}>
        <strong>최종 회의 결론</strong>
        {conclusion ? <p>{conclusion}</p> : <span style={caption}>결론 미제공 · 집계 기반 요약</span>}
        <div>{tally}</div>
      </div>}
    </section>
  );
}

const isFinal = ({ role, stance }: DiscussionTurn) => role === '의장' && stance === 'final';

export default function JudgeVotes({ pick, discussion }: { pick: MusePick; discussion?: DiscussionTurn[] }) {
  const { expert1_votes: experts, expert2_votes: masters, judges24: votes } = pick;
  const groups = meetingGroups(pick, discussion);
  const finals = discussion?.filter(turn => isFinal(turn) && turn.code?.toUpperCase() === pick.code.toUpperCase()) ?? [];
  if (!groups.length && !finals.length) return null;
  const supporters = groups.flatMap(group => group.members.filter(
    member => member.stance === 'buy' || member.stance === 'for'
  ));
  const noSupport = supporters.length === 0 && votes?.buy === 0 && !experts
    && !Object.values(masters ?? {}).some(count => (count ?? 0) > 0);
  return (
    <div style={{ ...ts('button', 'var(--body-strong)'), lineHeight: 1.7, minWidth: 0 }}>
      {noSupport && <p style={caption}>매수 의견 없음</p>}
      {groups.map(group => (
        <section key={group.role} style={{ borderTop: line, padding: '10px 0' }}>
          <p>{group.title} {group.tally}{!group.members.length && ' · 명단 미제공'}</p>
          <Supporters members={group.members.filter(m => m.stance === 'buy' || m.stance === 'for')} />
          <ChatDialog button="회의 내용" title={pick.name + ' ' + group.role + ' 회의 내용'}>
            <GroupSection {...group} pick={pick} />
          </ChatDialog>
        </section>
      ))}
      {finals.length > 0 && <section aria-label="의장 최종 결론">
        <Turns turns={finals} picks={[pick]} />
      </section>}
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
          <SpeakerAvatar name={speaker} /> <strong>{speaker} · {roleLabels[role]}</strong>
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
