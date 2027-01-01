'use client';

import { useEffect, useState } from 'react';
import { fetchCandidates } from '@/lib/api';
import Link from 'next/link';
import { candidateStages, type homeCandidates, type StagedCandidate } from '@/lib/home-candidates';
import { compareValues, directionOf } from '@/lib/home-grid';
import { isBatchStale } from '@/lib/judge-screen';
import { expandTerms } from '@/lib/labels';
import { timestamp, formatKST, formatChange } from '@/lib/judge';
import { isPassed, llmNotice, summaryFor } from '@/lib/llm-judgments';
import { ts } from '@/lib/typography';
import type { LlmSummaries } from '@/types/llm-judgment';
import { LlmCell, PassedOnlyButton } from './LlmVerdict';
import page from './Page.module.css';
import styles from './HomeCandidates.module.css';

type Candidates = ReturnType<typeof homeCandidates>;

const CHANGE_COLOR = { up: 'var(--gain)', down: 'var(--loss)', flat: 'var(--flat)' };

function CandidateTable({ label, items, llm, showRemaining }: {
  label: string; items: StagedCandidate[]; llm?: LlmSummaries | null; showRemaining: boolean;
}) {
  return (
    // 640px 이하에서 display 를 바꾸면 일부 브라우저의 화면 낭독기가 표로 읽지 못해 역할을 적는다.
    <table role="table" className={`${page.table} ${styles.list}`} aria-label={label}>
      <thead role="rowgroup">
        <tr role="row">
          <th role="columnheader">종목</th>
          <th role="columnheader" className={page.num}>현재가</th>
          <th role="columnheader" className={page.num}>등락률</th>
          <th role="columnheader">AI 매매 신뢰도</th>
          <th role="columnheader" className={page.num}>점수</th>
          <th role="columnheader">단계</th>
          <th role="columnheader">판정</th>
          {showRemaining && <><th role="columnheader">남은 조건</th><th role="columnheader">핵심조합</th></>}
        </tr>
      </thead>
      <tbody role="rowgroup">
        {items.map(({ stock, combination, remaining }) => (
          <tr role="row" key={stock.code}>
            <td role="cell" className={styles.name}>
              <Link href={`/signals/${encodeURIComponent(stock.code)}`} prefetch={false}>{stock.name}</Link>
              {' '}<span style={ts('caption', 'var(--muted)')}>{stock.code}</span>
            </td>
            <td role="cell" className={page.num}>{stock.price.toLocaleString('ko-KR')}</td>
            <td role="cell" className={page.num} style={{ color: CHANGE_COLOR[directionOf(stock.pct_change)] }}>{formatChange(stock.pct_change)}</td>
            <td role="cell" className={styles.verdict} data-label="AI 매매 신뢰도"><LlmCell summary={summaryFor(llm, stock.code)} /></td>
            <td role="cell" className={`${page.num} ${styles.extra}`} data-label="점수">{stock.score ?? '—'}</td>
            <td role="cell" className={styles.extra} data-label="단계">{stock.stage_name || '—'}</td>
            <td role="cell" className={styles.extra} data-label="판정">{stock.verdict || '—'}</td>
            {showRemaining && <>
              <td role="cell" className={styles.remaining} data-label="남은 조건">{remaining.map(expandTerms).join(' · ') || '없음'}</td>
              <td role="cell" className={styles.extra} data-label="핵심조합">{combination?.name ?? '—'}</td>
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

export default function HomeCandidates({ data, llm }: { data: Candidates | null; llm?: LlmSummaries | null }) {
  const [byConfidence, setByConfidence] = useState(false);
  const [passedOnly, setPassedOnly] = useState(false);
  // AI 통과 필터와 신뢰도 정렬은 서버 후보 API가 수행한다. 실패하면 기존 계산을 유지한다.
  const orderKey = `${passedOnly}|${byConfidence}`;
  const [serverOrder, setServerOrder] = useState<{
    key: string; stages: Record<string, string[]>;
  } | null>(null);
  useEffect(() => {
    if (!passedOnly && !byConfidence) return;
    let cancelled = false;
    fetchCandidates({ aiPass: passedOnly, sort: byConfidence ? 'confidence' : 'score' })
      .then(result => {
        if (cancelled || !result) return;
        setServerOrder({
          key: orderKey,
          stages: Object.fromEntries(Object.entries(result.stages).map(
            ([stage, items]) => [stage, items.map(item => item.stock.code.toUpperCase())],
          )),
        });
      });
    return () => { cancelled = true; };
  }, [orderKey, passedOnly, byConfidence]);
  if (!data) return <p role="status" className={styles.warn}>후보를 불러오지 못했습니다</p>;

  const { counts, generatedAt, imminent, preparing } = data;
  const all = candidateStages(data);
  const summary = (c: StagedCandidate) => summaryFor(llm, c.stock.code);
  const candidates = all.flatMap(stage => stage.items);
  // 단계 구분과 단계별 선정은 그대로 두고, 표시한 후보 안에서만 정렬하고 거른다.
  const stages = all.map(stage => {
    const codes = serverOrder?.key === orderKey ? serverOrder.stages[stage.key] : undefined;
    if (codes) {
      const byCode = new Map(stage.items.map(c => [c.stock.code.toUpperCase(), c]));
      return { ...stage, items: codes.flatMap(code => byCode.get(code) ?? []) };
    }
    const items = passedOnly ? stage.items.filter(c => isPassed(summary(c))) : [...stage.items];
    if (byConfidence) items.sort((a, b) => compareValues(summary(a)?.confidence, summary(b)?.confidence));
    return { ...stage, items };
  }).filter(stage => stage.items.length);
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
      {llm === null && <p role="alert" className={styles.warn}>AI 판정을 불러오지 못했습니다</p>}
      {candidates.length > 0 && (
        <div className={page.toolbar}>
          <p style={ts('caption', 'var(--muted)')}>{llmNotice}</p>
          <div className="filters" role="group" aria-label="후보 필터">
            <select aria-label="정렬" value={byConfidence ? 'ai' : 'score'}
              onChange={event => setByConfidence(event.target.value === 'ai')}>
              <option value="score">점수순</option>
              <option value="ai" disabled={!candidates.some(c => summary(c)?.confidence != null)}>AI 매매 신뢰도</option>
            </select>
            <PassedOnlyButton active={passedOnly} available={candidates.some(c => isPassed(summary(c)))}
              onChange={setPassedOnly} />
          </div>
        </div>
      )}
      {stages.length === 0 && (
        <p role="status">{candidates.length ? 'AI 판정을 통과한 후보가 없습니다' : '표시할 후보가 없습니다'}</p>
      )}
      {stages.map(({ key, label, items }) => (
        <section key={key} className={page.section}>
          <h2>
            {label}{' '}
            <span style={ts('caption', 'var(--muted)')}>{`${counts[key]}종목 중 ${byConfidence ? 'AI 매매 신뢰도순' : '점수순'} ${items.length}종목`}</span>
          </h2>
          <CandidateTable label={label} items={items} llm={llm} showRemaining={key !== 'interest'} />
        </section>
      ))}
    </section>
  );
}
