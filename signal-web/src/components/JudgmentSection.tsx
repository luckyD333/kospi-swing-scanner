'use client';

import { useEffect, useState, type ReactNode } from 'react';
import { isExpertPerspective } from '@/lib/avatars';
import { type DetailValidity, unavailable } from '@/lib/detail-view';
import { SCREEN_MIN_SCORE } from '@/lib/home-grid';
import { formatKST, formatPrice, isStale, timestamp } from '@/lib/judge';
import { isBatchStale } from '@/lib/judge-screen';
import { componentLabel, componentValue, expandTerms, timeframeLabel } from '@/lib/labels';
import { decisionLabels } from '@/lib/plan-judgments';
import { signalStatusBadge } from '@/lib/signal-colors';
import { DetailItem, StatGrid } from './DetailSection';
import { PickReason, TechnicalLine } from './JudgeList';
import { MeetingSection } from './JudgeVotes';
import JudgmentMeta from './JudgmentMeta';
import LlmPlan from './LlmPlan';
import LlmSection from './LlmSection';
import { notice } from './judgeNotice';
import type { UnifiedDetailProps } from './UnifiedDetail';
import styles from './Detail.module.css';

// 통합 판정: 결론 요약이 먼저, 거장·전문가 구분이 명확하게, AI/규칙 탭 + 입장 필터.
// 입장 필터에는 카운트를 표시하지 않는다. 미분류 문구는 임의의 찬반으로 바꾸지 않는다.

export type Stance = '긍정' | '중립' | '부정' | '유보';
const STANCES: ('전체' | Stance)[] = ['전체', '긍정', '중립', '부정', '유보'];

export function stanceOf(verdict: string): Stance | null {
  const text = verdict.trim();
  if (/^(매수|긍정|상승|buy|for)/i.test(text) || text.includes('매수 우세')) return '긍정';
  if (/^(매도|반대|부정|하락|sell|against)/i.test(text)) return '부정';
  if (/^(유보|보유|hold)/i.test(text)) return '유보';
  if (/^(중립|관망|neutral)/i.test(text)) return '중립';
  return null;
}

function Updated({ at, stale, href, link }: { at: string; stale: boolean; href?: string; link?: string }) {
  return <>
    생성 {formatKST(at)}
    {stale && <span style={{ color: 'var(--quality-warn)' }}> · 오래된 데이터</span>}
    {href && <> · <a href={href}>{link}</a></>}
  </>;
}

function OpinionTable({ title, opinions, stance }: {
  title: string;
  opinions: { name: string; verdict: string; reason: string; sub?: ReactNode }[];
  stance: '전체' | Stance;
}) {
  const visible = opinions.filter(opinion =>
    stance === '전체' || stanceOf(opinion.verdict) === stance);
  return <section aria-label={title}>
    <h4 className={styles.opinionTitle}>{title}</h4>
    {visible.length ? <div className={styles.opinions}>
      {visible.map((opinion, i) => <details key={i}>
        <summary><span className={styles.opinionRow}>
          <strong>{opinion.name}</strong>
          <span>{opinion.verdict}</span>
          <span className={styles.oneLine}>{opinion.reason}</span>
        </span></summary>
        <p>{opinion.reason}</p>
        {opinion.sub}
      </details>)}
    </div> : <p className={styles.meta}>{unavailable(
      opinions.length ? '해당 입장 의견 없음' : '판정 의견 없음')}</p>}
  </section>;
}

function Conclusion({ ai }: { ai: UnifiedDetailProps['ai'] }) {
  const { panel, pick, representative } = ai;
  return <DetailItem item="judgment-conclusion" title="결론 요약"
    meta={panel && <Updated at={panel.generated_at} stale={isStale(panel.generated_at, ai.now)} />}>
    {panel?.summary ? <div className={styles.conclusionBox}>
      <p className={styles.conclusionText}>{panel.summary}</p>
      <p><strong>위험요인</strong> · {panel.risks}</p>
      <p><strong>공통 의견</strong> · {panel.agreement}</p>
      <p><strong>엇갈린 의견</strong> · {panel.disagreement}</p>
      <JudgmentMeta inputPrice={null} judgedAt={panel.generated_at}
        validityLabel={isStale(panel.generated_at, ai.now) ? '오래된 데이터' : '유효 기간 미제공'}
        disclosureStatus="unknown" fundamentalsInjected={panel.fundamentalsInjected} />
    </div> : panel === undefined ? <p className={styles.meta}>{unavailable('분석 조회 실패')}</p>
    : pick ? <div className={styles.conclusionBox}>
      <p className={styles.conclusionText}>{pick.reason}</p>
      {pick.counter && <p><strong>반대 근거</strong> · {pick.counter}</p>}
    </div> : representative?.reason ? <div className={styles.conclusionBox}>
      <p className={styles.conclusionText}>{expandTerms(representative.reason)}</p>
    </div> : <p className={styles.meta}>{unavailable('분석 대기 중')}</p>}
  </DetailItem>;
}

function AiTab({ ai, validity, currentPrice, stance }: {
  ai: UnifiedDetailProps['ai']; validity: DetailValidity;
  currentPrice: number | null; stance: '전체' | Stance;
}) {
  const { panel, pick, discussion, pickGeneratedAt: at, pickReason, now } = ai;
  return <>
    <OpinionTable title="거장 의견" opinions={panel?.masters ?? []} stance={stance} />
    <OpinionTable title="전문가 의견" opinions={panel?.experts ?? []} stance={stance} />
    <LlmPlan representative={ai.representative} finalValue={ai.finalValue}
      referencePlan={ai.referencePlan} validity={validity}
      currentPrice={currentPrice} reason={ai.planReason} />
    <DetailItem item="ai-pick" id="source-pick" title="AI 최종 선정" meta={at &&
      <Updated at={at} stale={isStale(at, now)} href="/judge" link="AI 분석 보기" />}>
      {pick ? <>
        <p>{pick.rank}위 · 선정 근거</p>
        <JudgmentMeta inputPrice={pick.price} judgedAt={at}
          validityLabel="유효 기간 미제공" disclosureStatus="unknown" />
        <PickReason pick={pick} />
        <TechnicalLine pick={pick} />
        <MeetingSection pick={pick} discussion={discussion} />
        <p className={styles.meta}>{notice}</p>
      </> : <p className={styles.meta}>{unavailable(pickReason || 'AI 최종 10에 선정되지 않음')}</p>}
    </DetailItem>
    <LlmSection judgments={ai.llmJudgments} now={now} reason={ai.llmReason}
      blocked={validity.blocked} />
  </>;
}

function StrategyReason({ technical }: { technical: UnifiedDetailProps['technical'] }) {
  const { matches, showStrategy, generatedAtDisplay, signalDate, strategyReason } = technical;
  const hasMatches = showStrategy && matches.length > 0;
  const meta = hasMatches && [
    generatedAtDisplay,
    signalDate && `신호 시각 ${signalDate.replace(/T00:00:00$/, '').replace('T', ' ').slice(0, 16)}`,
  ].filter(Boolean).join(' · ');
  return <DetailItem item="strategy-reason" id="strategy-reason" title="전략 선정 근거" meta={meta}>
    {hasMatches ? matches.map((match, i) => {
      const status = signalStatusBadge(match.signalStatus);
      return <article key={i} className={styles.match}>
        <StatGrid items={[
          { label: '전략 이름', value: match.strategy.label,
            sub: status && <span style={{ color: status.color }}>{status.label}</span> },
          { label: '시간봉', value: timeframeLabel(match.strategy.timeframe) || unavailable('시간봉 미제공') },
          { label: '신호 강도', value: match.signalStrength == null
            ? unavailable('강도 미제공') : match.signalStrength.toFixed(1) + ' / 100' },
        ]} />
        <h4>진입 조건</h4>
        <div className={styles.conditions}>
          {match.signalComponents.length ? match.signalComponents.map(c =>
            <span key={c.key} className={styles.row} data-status={c.status}>
              <span>{c.status === 'ok' ? '충족' : c.status === 'warn' ? '주의' : '미충족'}</span>
              <span>{componentLabel(c.label)}</span>
              <span>{c.value ? componentValue(c.value) : '—'}</span>
            </span>)
            : <p className={styles.meta}>{unavailable('진입 조건 미제공')}</p>}
        </div>
      </article>;
    }) : <>
      <p>현재 확인된 전략 신호가 없습니다.</p>
      <p className={styles.meta}>{unavailable(strategyReason || '현재 확인된 전략 신호 없음')}</p>
    </>}
  </DetailItem>;
}

const inputLabels: Record<string, string> = {
  integration: '종목 종합 정보', trend: '투자자별 수급', disclosure: '공시', news: '뉴스',
  finance_annual: '연간 재무', finance_quarter: '분기 재무', index_bars: '지수 일봉',
};

function RuleTab({ technical, validity, stance }: {
  technical: UnifiedDetailProps['technical']; validity: DetailValidity;
  stance: '전체' | Stance;
}) {
  const { stock, screen, candidate, judgment, stockReason, now } = technical;
  const at = screen?.generated_at;
  const metrics = stock?.metrics;
  const judges = stock?.judges ?? [];
  // 규칙 엔진의 거장 번호는 8~19번이다. 전문가 관점은 이름으로 구분한다.
  const masters = judges.filter(j => j.no >= 8 && j.no <= 19);
  const others = judges.filter(j => j.no < 8 || j.no > 19);
  const experts = others.filter(j => isExpertPerspective(j.name));
  const panel = others.filter(j => !isExpertPerspective(j.name));
  const opinion = (j: typeof judges[number]) => ({
    name: j.name, verdict: j.verdict, reason: j.reason,
    sub: <p className={styles.meta}>조건 충족도 {j.confidence ?? unavailable('충족도 미제공')}</p>,
  });
  const levels = (items: { price: number; strength: number }[]) =>
    items.map(l => formatPrice(l.price) + ' (' + l.strength + '%)').join(' · ')
    || unavailable('가격대 미제공');
  return <>
    <OpinionTable title="거장 의견 (규칙)" opinions={masters.map(opinion)} stance={stance} />
    <OpinionTable title="전문가 의견 (규칙)" opinions={experts.map(opinion)} stance={stance} />
    <OpinionTable title="판정단 의견 (규칙)" opinions={panel.map(opinion)} stance={stance} />
    <DetailItem item="tech-stats" title="기술 근거" meta={at &&
      <Updated at={at} stale={isBatchStale(timestamp(at), now)} href="/screen" link="기술 분석 보기" />}>
      {stock ? <>
        <StatGrid items={[
          { label: '기술 점수', value: stock.score ?? unavailable('기술 점수 미제공') },
          { label: '시그널 5단계', value: stock.stage + '/5 · ' + stock.stage_name, sub: stock.stage_sub },
          { label: '판정', value: stock.verdict || unavailable('판정 미제공') },
        ]} />
        <details>
          <summary>선정 이유와 세부 지표</summary>
          <p>{stock.score == null ? unavailable('기술 점수 미제공') : stock.score >= SCREEN_MIN_SCORE
            ? `선정 이유 · 기술 점수 ${SCREEN_MIN_SCORE}점 이상`
            : `기술 점수 ${SCREEN_MIN_SCORE}점 미만으로 기술 분석 선정 기준에는 들지 않습니다`}</p>
          <p className={styles.meta}>기술 점수 산식 · 기술 지표 16항목 획득 배점 ÷ 확인 배점 × 100, 확인 배점 70점 미만이면 산출 불가</p>
          {candidate && <p>
            후보 단계 · <span style={{ color: candidate.tone }}>{candidate.label}</span>
            {candidate.combination && ` · ${candidate.combination.name}`}
            {candidate.remaining.length > 0 && ` · 남은 조건: ${candidate.remaining.map(expandTerms).join(' · ')}`}
          </p>}
          <p>돌파 기준선 {stock.breakout_line == null ? unavailable('기준선 미제공') : formatPrice(stock.breakout_line)}</p>
          {metrics && <p>확정 종가 {metrics.close} · 이동평균 5일 {metrics.ma5 ?? '—'} / 20일 {metrics.ma20 ?? '—'} / 60일 {metrics.ma60 ?? '—'} · RSI {metrics.rsi?.toFixed(1) ?? '—'} · 거래량 {metrics.volRatio?.toFixed(2) ?? '—'}배</p>}
          <p>{stock.base_date} 확정 일봉 기준{stock.intraday_excluded && ' (당일 봉 제외)'}</p>
          {!stock.plan && <p>매매 계획 없음 — {stock.plan_reason || (
            stock.stage === 5 ? '과열 단계로 신규 진입 금지'
              : stock.stage === 1 ? '대기 단계에서 진입 조건 미충족'
              : '진입 구간 또는 손절가 산정 조건 미충족')}</p>}
          {stock.plan?.trade_allowed === false && <p>
            <strong>매매 차단</strong> · 계획은 참고용입니다 — {stock.plan.block_reasons?.join(' · ')}
          </p>}
          {stock.plan?.trade_allowed && <p>매매 허용</p>}
          <h4>체크리스트</h4>
          {stock.checklist.map(({ label, ok }) => <p key={label}>
            <span style={{ color: ok == null ? 'var(--muted)' : ok ? 'var(--quality-good)' : 'var(--quality-bad)' }}>
              {ok == null ? '확인 불가' : ok ? '충족' : '미충족'}
            </span> · {label}
          </p>)}
          <p>지지 {levels(stock.supports)}</p>
          <p>저항 {levels(stock.resistances)}</p>
          <p>제외 사유 · {stock.exclusions.join(', ') || '없음'}
            {stock.missing_inputs.includes('disclosure') && ' · 악재 공시 확인 불가'}</p>
          <p>누락 입력 · {stock.missing_inputs.map(key => inputLabels[key] ?? key).join(', ') || '없음'}</p>
          {judgment && <section aria-label="LLM 판정">
            <p><strong>LLM 판정 · {decisionLabels[judgment.decision]}</strong>
              {judgment.reason && ` — ${judgment.reason}`}</p>
            <p className={styles.meta}>
              shadow 기록으로 주문과 매매 허용 여부에 반영하지 않습니다 · 입력 기준가·유효 기간·공시 반영 확인 불가
              · {stock.base_date} 마감 계획 기준 · {formatKST(judgment.judged_at)}
              · {judgment.model} · {judgment.prompt_version}
            </p>
          </section>}
        </details>
        <JudgmentMeta inputPrice={stock.price} judgedAt={at}
          validityLabel={stock.plan?.trade_allowed === false ? '차단'
            : stock.plan?.trade_allowed ? '매매 허용' : validity.label}
          disclosureStatus={stock.missing_inputs.includes('disclosure') ? 'unknown' : 'reflected'} />
      </> : <p className={styles.meta}>{unavailable(stockReason || '현재 기술 분석 결과에 없음')}</p>}
    </DetailItem>
    <StrategyReason technical={technical} />
  </>;
}

export default function JudgmentSection({ ai, technical, validity, currentPrice = null }: {
  ai: UnifiedDetailProps['ai'];
  technical: UnifiedDetailProps['technical'];
  validity: DetailValidity;
  currentPrice?: number | null;
}) {
  const [tab, setTab] = useState<'AI' | '규칙'>('AI');
  const [stance, setStance] = useState<'전체' | Stance>('전체');
  // 출처 배지 앵커가 탭 안 목적지를 가리키면 해당 탭을 연다.
  useEffect(() => {
    const open = () => {
      if (['#strategy-reason'].includes(window.location.hash)) setTab('규칙');
      if (['#source-llm', '#source-pick', '#ai-plan'].includes(window.location.hash)) setTab('AI');
    };
    open();
    window.addEventListener('hashchange', open);
    return () => window.removeEventListener('hashchange', open);
  }, []);
  return <>
    <Conclusion ai={ai} />
    <DetailItem item="judgment-opinions" title="판정 의견">
      <div className={styles.tabs} role="group" aria-label="판정 출처">
        {(['AI', '규칙'] as const).map(label =>
          <button key={label} type="button" aria-pressed={tab === label}
            onClick={() => setTab(label)}>{label}</button>)}
      </div>
      <div className={styles.tabs} role="group" aria-label="입장 필터">
        {STANCES.map(label =>
          <button key={label} type="button" aria-pressed={stance === label}
            onClick={() => setStance(label)}>{label}</button>)}
      </div>
      <div hidden={tab !== 'AI'}>
        <AiTab ai={ai} validity={validity} currentPrice={currentPrice} stance={stance} />
      </div>
      <div hidden={tab !== '규칙'}>
        <RuleTab technical={technical} validity={validity} stance={stance} />
      </div>
    </DetailItem>
  </>;
}
