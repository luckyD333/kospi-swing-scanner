'use client';

import { useEffect, useId, useRef, useState } from 'react';
import SpeakerAvatar from './SpeakerAvatar';
import { isExpertPerspective, isMasterSpeaker, speakerKey } from '@/lib/avatars';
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
            ...ts('caption', 'var(--body-strong)'), display: 'flex', alignItems: 'center', gap: 8,
            overflowWrap: 'anywhere', cursor: 'pointer', border: line, borderRadius: 'var(--radius-pill)', maxWidth: '100%',
            background: active === i ? 'var(--hairline)' : 'transparent', padding: '4px 10px 4px 4px',
          }}>
          <SpeakerAvatar name={member.name} size={24} /><span>{member.name}</span>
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
  present: boolean; // 안건으로 다뤘는지
  extra?: Member[];
  members: Member[];
  role: '거장' | '전문가';
  turns: DiscussionTurn[];
}

function discussionRole(turn: DiscussionTurn) {
  if (turn.role !== '판정단') return turn.role;
  return isExpertPerspective(turn.speaker) ? '전문가' : null;
}

// 공개 응답에는 투표 수가 없으므로 보여 줄 내용이 있으면 안건으로 본다. 투표 수가 null이면 안건이 아니다.
const onAgenda = (votes: object | number | null | undefined, hasContent: boolean) =>
  votes === undefined ? hasContent : votes !== null;

export function meetingGroups({ code, group_conclusions: conclusions, expert1_votes: experts, expert2_votes: masters, judges24: votes, votes_detail: detail }: MusePick, discussion: DiscussionTurn[] = []) {
  const masterMembers = (detail?.masters ?? []).filter(m => masters === undefined || masters?.[m.style] != null);
  const masterStyles = (Object.keys(periods) as (keyof typeof periods)[]).filter(style =>
    masters === undefined ? masterMembers.some(m => m.style === style) : masters?.[style] != null);
  const masterNames = new Set(detail?.masters?.map(m => speakerKey(m.name)));
  const expertMembers = detail?.expert1 ?? [];
  const extra: Member[] = [];
  const expertNames = new Set(expertMembers.map(m => speakerKey(m.name)));
  const judges: Member[] = [];
  for (const member of detail?.judges24 ?? []) {
    const key = speakerKey(member.name);
    if (isMasterSpeaker(member.name) || masterNames.has(key) || expertNames.has(key)) continue;
    if (isExpertPerspective(member.name)) {
      extra.push(member);
      expertNames.add(key);
    } else {
      judges.push({ name: member.name, stance: member.stance });
    }
  }
  const groups: Group[] = [
    {
      role: '거장', turns: [],
      conclusion: conclusions?.masters, title: '거장 판정', members: masterMembers,
      present: masterStyles.length > 0 || !!conclusions?.masters,
    },
    {
      role: '전문가', turns: [], extra, members: expertMembers,
      conclusion: conclusions?.expert, title: '전문가 회의',
      present: onAgenda(experts, expertMembers.length + extra.length > 0 || !!conclusions?.expert),
    },
  ];
  for (const turn of discussion) {
    const role = discussionRole(turn);
    if (!role || isFinal(turn) || turn.code?.toUpperCase() !== code.toUpperCase()) continue;
    // 명시된 역할 우선. 화자명은 한 그룹에서만 확인될 때 사용한다.
    const direct = groups.find(group => group.role === role);
    const speaker = turn.speaker.trim();
    const matches = groups.filter(group => group.role === speaker ||
      group.members.some(member => member.name.trim() === speaker));
    const group = direct ?? (speaker && matches.length === 1 ? matches[0] : undefined);
    group?.turns.push(turn);
  }
  return {
    judges: onAgenda(votes, judges.some(m => m.stance === 'buy')) ? judges : null,
    groups: groups.filter(group => group.present ||
      (group.turns.length > 0 && (group.role === '거장' || experts === undefined))),
  };
}

function GroupSection({ conclusion, role, title, members, extra = [], turns, pick }: Group & { pick: MusePick }) {
  // 명단이 일부만 공개된 경우에도 인원수는 표시하지 않는다.
  const partial = members.length > 0 && members.length < 6;
  return (
    <section>
      <h3 className={styles.divider}>{title}
        {partial && <span style={caption}>일부 명단 기준</span>}
      </h3>
      {!members.length && <div style={caption}>명단 미제공</div>}
      {members.length + extra.length > 0 && <ul style={{ listStyle: 'none' }}>
        {members.concat(extra).map((member, i) => (
          <li key={i} style={{ display: 'flex', alignItems: 'flex-start', gap: 10, marginBottom: 12 }}>
            <SpeakerAvatar name={member.name} color={colors[member.stance]} />
            <div className={styles.bubble}>
              <strong>{member.name}</strong>
              {'style' in member && <span style={caption}> · {periods[member.style]}</span>}
              <span style={ts('caption', colors[member.stance])}>
                {' · '}{i < members.length && member.stance === 'hold' ? '보유' : labels[member.stance]}
              </span>
              {i >= members.length && <span style={caption}> · 전문가 집계 제외</span>}
              {member.reason && <p style={{ whiteSpace: 'pre-wrap' }}>{member.reason}</p>}
            </div>
          </li>
        ))}
      </ul>}
      <Turns turns={turns} picks={[pick]} />
      {conclusion && <div className={styles.conclusion}>
        <strong>{`${role} 결론`}</strong>
        <p>{conclusion}</p>
      </div>}
    </section>
  );
}

const isFinal = ({ role, stance }: DiscussionTurn) => role === '의장' && stance === 'final';

export default function JudgeVotes({ pick, discussion, children, columns }: {
  pick: MusePick; discussion?: DiscussionTurn[]; children?: React.ReactNode; columns?: boolean;
}) {
  const { groups, judges } = meetingGroups(pick, discussion);
  const finals = discussion?.filter(turn => isFinal(turn) && turn.code?.toUpperCase() === pick.code.toUpperCase()) ?? [];
  return (
    <div style={{ ...ts('button', 'var(--body-strong)'), lineHeight: 1.7, minWidth: 0 }}>
      <div className={columns ? styles.columns : undefined}>
        {groups.map(group => (
          <section key={group.role} style={{ borderTop: line, padding: '10px 0' }}>
            <p>{group.title}{!group.members.length && ' · 명단 미제공'}</p>
            <Supporters members={group.members.filter(m => m.stance === 'buy' || m.stance === 'for')} />
            {group.conclusion && <div className={styles.conclusion}>
              <strong>{`${group.role} 결론`}</strong>
              <p>{group.conclusion}</p>
            </div>}
            <ChatDialog button="회의 내용" title={pick.name + ' ' + group.role + ' 회의 내용'}>
              <GroupSection {...group} pick={pick} />
            </ChatDialog>
          </section>
        ))}
      </div>
      {children}
      {judges && <section style={{ borderTop: line, padding: '10px 0' }}>
        <p>판정단 · 규칙 판정</p>
        <Supporters members={judges.filter(m => m.stance === 'buy')} />
      </section>}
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
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, overflowWrap: 'anywhere' }}>
            <SpeakerAvatar name={speaker} />
            <div>
              <strong>{speaker} · {roleLabels[discussionRole(turn) ?? role]}</strong>
              {chair && <strong> · {final ? '최종 결론' : '진행'}</strong>}
              {label && <span> · {label}</span>}
            </div>
          </div>
          <p style={{ whiteSpace: 'pre-wrap' }}>{text}</p>
        </div>
      </div>
    );
  });
}

export function JudgeDiscussion({ turns, picks }: { turns: DiscussionTurn[]; picks: MusePick[] }) {
  const visible = turns.filter(turn => discussionRole(turn) != null);
  if (!visible.length) return null;
  return (
    <ChatDialog button="추천 논의" title="AI 분석 논의">
      <Turns turns={visible} picks={picks} />
    </ChatDialog>
  );
}

// 종목 상세 통합 판정용 회의 표시. 그룹 결론을 먼저 보여 주고 거장·전문가를 구분한다.
// 분류는 meetingGroups 한 번으로 수행한다.
export function MeetingSection({ pick, discussion }: {
  pick: MusePick; discussion?: DiscussionTurn[];
}) {
  const { groups, judges } = meetingGroups(pick, discussion);
  const finals = discussion?.filter(turn => isFinal(turn)
    && turn.code?.toUpperCase() === pick.code.toUpperCase()) ?? [];
  if (!groups.length && !judges && !finals.length) return null;
  return (
    <div style={{ ...ts('button', 'var(--body-strong)'), lineHeight: 1.7, minWidth: 0 }}>
      {groups.map(group => (
        <section key={group.role} aria-label={group.role + ' 회의'}
          style={{ borderTop: line, padding: '10px 0' }}>
          <p>{group.title}{!group.members.length && ' · 명단 미제공'}</p>
          {group.conclusion && <div className={styles.conclusion}>
            <strong>{`${group.role} 결론`}</strong>
            <p>{group.conclusion}</p>
          </div>}
          <Supporters members={group.members.filter(m => m.stance === 'buy' || m.stance === 'for')} />
          <ChatDialog button="회의 내용" title={pick.name + ' ' + group.role + ' 회의 내용'}>
            <GroupSection {...group} pick={pick} />
          </ChatDialog>
        </section>
      ))}
      {judges && <section style={{ borderTop: line, padding: '10px 0' }}>
        <p>판정단 · 규칙 판정</p>
        <Supporters members={judges.filter(m => m.stance === 'buy')} />
      </section>}
      {finals.length > 0 && <section aria-label="의장 최종 결론">
        <p><strong>의장 최종 결론</strong></p>
        <Turns turns={finals} picks={[pick]} />
      </section>}
    </div>
  );
}
