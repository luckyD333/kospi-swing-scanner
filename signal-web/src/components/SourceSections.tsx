import type { ReactNode } from 'react';
import StockReport from '@/app/screen/StockReport';
import type { MatchProps } from '@/lib/adapt';
import type { Panel } from '@/lib/api';
import { type DetailValidity, conditionLabels, conditionsFor, unavailable } from '@/lib/detail-view';
import { SCREEN_MIN_SCORE } from '@/lib/home-grid';
import { formatKST, formatPrice, isStale, timestamp } from '@/lib/judge';
import { isBatchStale } from '@/lib/judge-screen';
import { componentLabel, componentValue, expandTerms, timeframeLabel } from '@/lib/labels';
import { signalStatusBadge } from '@/lib/signal-colors';
import { ConditionHeatmap } from './DetailCharts';
import { DetailItem, StatGrid } from './DetailSection';
import { PickReport } from './JudgeList';
import JudgmentMeta from './JudgmentMeta';
import { notice } from './judgeNotice';
import type { UnifiedDetailProps } from './UnifiedDetail';
import styles from './Detail.module.css';

function Updated({ at, stale, href, link }: { at: string; stale: boolean; href?: string; link?: string }) {
  return <>
    생성 {formatKST(at)}
    {stale && <span style={{ color: 'var(--quality-warn)' }}> · 오래된 데이터</span>}
    {href && <> · <a href={href}>{link}</a></>}
  </>;
}

export function PanelSection({ panel, now }: { panel?: Panel | null; now: number }) {
  return <DetailItem item="panel" title="거장·전문가 판정" meta={panel &&
    <Updated at={panel.generated_at} stale={isStale(panel.generated_at, now)} />}>
    {panel ? <JudgmentMeta inputPrice={null} judgedAt={panel.generated_at}
      validityLabel={isStale(panel.generated_at, now) ? '오래된 데이터' : '유효 기간 미제공'}
      disclosureStatus="unknown" fundamentalsInjected={panel.fundamentalsInjected} />
      : <p className={styles.meta}>{unavailable(panel === undefined ? '분석 조회 실패' : '분석 대기 중')}</p>}
    {panel && <div className={styles.body}>
      <details>
        <summary>종합 판정과 주요 쟁점</summary>
        <p><strong>종합 판정</strong> · {panel.summary}</p>
        <p><strong>위험요인</strong> · {panel.risks}</p>
        <p><strong>공통 의견</strong> · {panel.agreement}</p>
        <p><strong>엇갈린 의견</strong> · {panel.disagreement}</p>
      </details>
      {([['거장', panel.masters], ['전문가', panel.experts]] as const).map(([label, members]) =>
        <details key={label}>
          <summary>{label} 의견</summary>
          {members.length ? members.map((m, i) =>
            <p key={i}><strong>{m.name} · {m.verdict}</strong> — {m.reason}</p>)
            : unavailable('판정 의견 없음')}
        </details>)}
    </div>}
  </DetailItem>;
}

export function PickSection({ ai }: { ai: UnifiedDetailProps['ai'] }) {
  const { pick, discussion, pickGeneratedAt: at, pickReason, now } = ai;
  return <DetailItem item="ai-pick" id="source-pick" title="AI 최종 선정" meta={at &&
    <Updated at={at} stale={isStale(at, now)} href="/judge" link="AI 분석 보기" />}>
    {pick ? <details>
      <summary>{pick.rank}위 · 선정 이유와 회의 내용</summary>
      <JudgmentMeta inputPrice={pick.price} judgedAt={at}
        validityLabel="유효 기간 미제공" disclosureStatus="unknown" />
      <PickReport pick={pick} discussion={discussion} />
      <p className={styles.meta}>{notice}</p>
    </details> : <p className={styles.meta}>{unavailable(pickReason || 'AI 최종 10에 선정되지 않음')}</p>}
  </DetailItem>;
}

function ConditionRow({ id, status, name, value, children }: {
  id?: string; status: keyof typeof conditionLabels; name: string; value?: string; children?: ReactNode;
}) {
  const row = <span className={styles.row} data-status={status}>
    <span>{conditionLabels[status]}</span>
    <span>{name}</span>
    <span>{value ?? '—'}</span>
  </span>;
  return children ? <details id={id}><summary>{row}</summary>{children}</details> : row;
}

function Strategy({ match }: { match: MatchProps }) {
  const { strategy, signalStrength, signalComponents } = match;
  const status = signalStatusBadge(match.signalStatus);
  return <article className={styles.match}>
    <StatGrid items={[
      { label: '전략 이름', value: strategy.label, sub: status && <span style={{ color: status.color }}>{status.label}</span> },
      { label: '시간봉', value: timeframeLabel(strategy.timeframe) || unavailable('시간봉 미제공') },
      { label: '신호 강도', value: signalStrength == null ? unavailable('강도 미제공') : signalStrength.toFixed(1) + ' / 100' },
    ]} />
    <h4>진입 조건</h4>
    <div className={styles.conditions}>
      {signalComponents.length ? signalComponents.map(c => <ConditionRow key={c.key}
        status={c.status} name={componentLabel(c.label)} value={c.value ? componentValue(c.value) : undefined} />)
        : <p className={styles.meta}>{unavailable('진입 조건 미제공')}</p>}
    </div>
  </article>;
}

type Technical = UnifiedDetailProps['technical'];

function StrategyReason({ technical }: { technical: Technical }) {
  const { matches, showStrategy, generatedAtDisplay, signalDate, strategyReason } = technical;
  const hasMatches = showStrategy && matches.length > 0;
  const meta = hasMatches && [
    generatedAtDisplay,
    signalDate && `신호 시각 ${signalDate.replace(/T00:00:00$/, '').replace('T', ' ').slice(0, 16)}`,
  ].filter(Boolean).join(' · ');
  return <DetailItem item="strategy-reason" id="strategy-reason" title="전략 선정 근거" meta={meta}>
    {hasMatches ? matches.map((match, i) => <Strategy key={i} match={match} />)
      : <>
        <p>현재 확인된 전략 신호가 없습니다.</p>
        <p className={styles.meta}>{unavailable(strategyReason || '현재 확인된 전략 신호 없음')}</p>
      </>}
  </DetailItem>;
}

export function TechnicalSection({ technical, validity }: { technical: Technical; validity?: DetailValidity }) {
  const { stock, screen, candidate, judgment, stockReason, now } = technical;
  const at = screen?.generated_at;
  const conditions = conditionsFor(stock, screen?.algorithms);
  const reason = stock ? '조건 목록 없음' : stockReason || '현재 기술 분석 결과에 없음';
  const missing = unavailable(reason);
  const metrics = stock?.metrics;
  return <>
    <DetailItem item="tech-stats" title="기술 지표" meta={at &&
      <Updated at={at} stale={isBatchStale(timestamp(at), now)} href="/screen" link="기술 분석 보기" />}>
      <StatGrid items={[
        { label: '기술 점수', value: stock ? stock.score ?? unavailable('기술 점수 미제공') : missing },
        { label: '시그널 5단계', value: stock ? stock.stage + '/5 · ' + stock.stage_name : missing, sub: stock?.stage_sub },
        { label: '판정', value: stock ? stock.verdict || unavailable('판정 미제공') : missing },
      ]} />
      {stock && <details>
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
      </details>}
      {stock && <JudgmentMeta inputPrice={stock.price} judgedAt={at}
        validityLabel={stock.plan?.trade_allowed === false ? '차단'
          : stock.plan?.trade_allowed ? '매매 허용' : validity?.label}
        disclosureStatus={stock.missing_inputs.includes('disclosure') ? 'unknown' : 'reflected'} />}
      {stock && <details>
        <summary>종목 보고서</summary>
        <StockReport stock={stock} labels={new Map(conditions.map(c => [c.algorithm.id, c.name]))} judgment={judgment} />
      </details>}
    </DetailItem>
    <DetailItem item="condition-heatmap" title="조건 충족 히트맵">
      <ConditionHeatmap conditions={conditions} reason={reason} />
    </DetailItem>
    <DetailItem item="condition-list" title="조건 목록">
      <div className={styles.conditions}>
        {conditions.length ? conditions.map(({ algorithm: a, name, status, value }) =>
          <ConditionRow key={a.id} id={'condition-' + a.id} name={a.isCore ? `${name} · 필수 조건` : name} status={status} value={value}>
            <p>{a.desc || unavailable('조건 설명 미제공')}</p>
            {!value && <p className={styles.meta}>{unavailable('개별 조건 수치 미제공')}</p>}
            {a.evidence && <p>{a.evidence}</p>}
            {stock?.core_parts?.[a.id]?.map(part => <p key={part.label}>
              {part.label} · {part.ok == null ? unavailable('판정 자료 부족') : part.ok ? '충족' : '미충족'}
            </p>)}
          </ConditionRow>) : <p className={styles.meta}>{missing}</p>}
      </div>
    </DetailItem>
    <StrategyReason technical={technical} />
  </>;
}
