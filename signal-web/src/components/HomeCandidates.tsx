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
import type { LlmSummaries, LlmSummary } from '@/types/llm-judgment';
import CardShell, { MetricRow } from './CardShell';
import LlmVerdict, { PassedOnlyButton } from './LlmVerdict';
import cardStyles from './Card.module.css';
import styles from './HomeCandidates.module.css';

function CandidateCard({ candidate, llm, index }: { candidate: StagedCandidate; llm?: LlmSummary; index: number }) {
  const { stock, combination, remaining, label, tone } = candidate;
  return (
    <CardShell
      name={stock.name} ticker={stock.code} index={index} badges={[{ label, tone }]}
      priceDisplay={stock.price.toLocaleString('ko-KR')} changeDisplay={formatChange(stock.pct_change)}
      direction={directionOf(stock.pct_change)}
    >
      <LlmVerdict summary={llm} />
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
  if (!data) return (
    <section className={styles.panel}>
      <p role="status">후보를 불러오지 못했습니다</p>
    </section>
  );

  const { counts, generatedAt, baseDates, imminent, preparing } = data;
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
      <div className={styles.panel}>
        <div className={styles.row}>
          <p>{baseDates.length > 0 && `종가 기준일 ${baseDates[0]}${baseDates.length > 1 ? ' ~ ' + baseDates.at(-1) : ''} · `}
            판정 생성 {formatKST(generatedAt)} · 2분마다 조회</p>
          <Link href="/screen">기술 분석에서 조건으로 탐색</Link>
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
        {llm === null && <p role="alert" className={styles.warn}>AI 판정을 불러오지 못했습니다</p>}
        {candidates.length > 0 && (
          <div className={styles.row}>
            <p>{llmNotice}</p>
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
      </div>
      {stages.map(({ key, label, items }) => (
        <section key={key} aria-labelledby={'stage-' + key}>
          <h2 id={'stage-' + key} className={styles.stage}>{label} · 전체 {counts[key]}종목 중 {items.length}종목 표시</h2>
          <ul className="card-grid">
            {items.map((candidate, i) => (
              <li key={candidate.stock.code}><CandidateCard candidate={candidate} llm={summary(candidate)} index={i} /></li>
            ))}
          </ul>
        </section>
      ))}
    </section>
  );
}
