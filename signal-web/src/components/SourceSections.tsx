import type { Panel } from '@/lib/api';
import StockReport from '@/app/screen/StockReport';
import type { StagedCandidate } from '@/lib/home-candidates';
import { SCREEN_MIN_SCORE } from '@/lib/home-grid';
import { formatKST, isStale, timestamp } from '@/lib/judge';
import { conditionName, isBatchStale } from '@/lib/judge-screen';
import { expandTerms } from '@/lib/labels';
import type { ScreenData, ScreenStock } from '@/types/judge-screen';
import type { DiscussionTurn, MusePick } from '@/types/muse-results';
import type { PlanJudgment } from '@/types/plan-judgments';
import DetailSection, { StatGrid } from './DetailSection';
import { PickReport } from './JudgeList';
import { notice } from './judgeNotice';
import styles from './Detail.module.css';

function Updated({ at, stale, href, link }: { at: string; stale: boolean; href: string; link: string }) {
  return (
    <>
      생성 {formatKST(at)}
      {stale && <span style={{ color: 'var(--quality-warn)' }}> · 오래된 데이터</span>}
      {' · '}<a href={href}>{link}</a>
    </>
  );
}

export function PanelSection({ panel }: { panel?: Panel | null }) {
  return <DetailSection title="AI 분석" meta={panel && <>{formatKST(panel.generated_at)}{isStale(panel.generated_at, Date.now()) && ' · 오래된 분석'}</>}>
    {panel ? <>
      <div className={styles.body}>
        <p><strong>종합 판정</strong> · {panel.summary}</p>
        <p><strong>위험요인</strong> · {panel.risks}</p>
        <p><strong>공통 의견</strong> · {panel.agreement}</p>
        <p><strong>엇갈린 의견</strong> · {panel.disagreement}</p>
      </div>
      <div className={styles.deep}>
        {([['거장', panel.masters], ['전문가', panel.experts]] as const).map(([label, members]) =>
          <article key={label}><h3>{label} {members.length}명</h3>
            {members.map(m => <details key={m.name}><summary>{m.name} · {m.verdict}</summary><p>{m.reason}</p></details>)}
          </article>)}
      </div>
    </> : <p className={styles.note}>거장 12명 · 전문가 12명 {panel === null ? '분석 대기 중' : '분석 조회 실패'}</p>}
  </DetailSection>;
}

export function AiSection({ pick, discussion, generatedAt, now }: {
  pick: MusePick; discussion?: DiscussionTurn[]; generatedAt: string; now: number;
}) {
  return (
    <DetailSection id="source-pick" title={`AI 분석 ${pick.rank}위`} meta={
      <Updated at={generatedAt} stale={isStale(generatedAt, now)} href="/judge" link="AI 분석 보기" />
    }>
      <div className={styles.body}>
        <PickReport pick={pick} discussion={discussion} />
        <p className={styles.meta}>{notice}</p>
      </div>
    </DetailSection>
  );
}

export function ScreenSection({ stock, candidate, data, now, judgment }: {
  stock: ScreenStock; candidate?: StagedCandidate; data: ScreenData; now: number; judgment?: PlanJudgment;
}) {
  const labels = new Map(data.algorithms.map(a => [a.id, conditionName(a)]));
  const selected = (stock.score ?? 0) >= SCREEN_MIN_SCORE;
  return (
    <DetailSection id="source-screen" title="기술 분석" meta={
      <Updated at={data.generated_at} stale={isBatchStale(timestamp(data.generated_at), now)}
        href="/screen" link="기술 분석 보기" />
    }>
      <StatGrid items={[
        { label: '점수', value: stock.score ?? '—' },
        { label: '시그널 5단계', value: stock.stage + '/5 · ' + stock.stage_name, sub: stock.stage_sub },
        { label: '판정', value: stock.verdict || '—' },
      ]} />
      <div className={styles.body}>
        <p>{stock.score == null ? '점수 확인 불가' : selected
          ? `선정 이유 · 점수 ${SCREEN_MIN_SCORE}점 이상`
          : `점수 ${SCREEN_MIN_SCORE}점 미만으로 기술 분석 선정 기준에는 들지 않습니다`}</p>
        {candidate && (
          <p>
            후보 단계 · <span style={{ color: candidate.tone }}>{candidate.label}</span>
            {candidate.combination && ` · ${candidate.combination.name}`}
            {candidate.remaining.length > 0 && ` · 남은 조건: ${candidate.remaining.map(expandTerms).join(' · ')}`}
          </p>
        )}
        <p>돌파 기준선 {stock.breakout_line?.toLocaleString('ko-KR') ?? '확인 불가'}</p>
        {stock.metrics && <p>확정 종가 {stock.metrics.close} · 이동평균 5일 {stock.metrics.ma5 ?? '—'} / 20일 {stock.metrics.ma20 ?? '—'} / 60일 {stock.metrics.ma60 ?? '—'} · RSI {stock.metrics.rsi?.toFixed(1) ?? '—'} · 거래량 {stock.metrics.volRatio?.toFixed(2) ?? '—'}배</p>}
        <div className={styles.conditions}>
        {data.algorithms.filter(a => stock.matched.includes(a.id)).map(a => <details key={a.id}>
          <summary>{conditionName(a)}</summary>
          <p>{a.desc}</p>
          {a.evidence && <p>{a.evidence}</p>}
          {stock.core_parts?.[a.id]?.map(part => <p key={part.label}>{part.label} · {part.ok == null ? '확인 불가' : part.ok ? '충족' : '미충족'}</p>)}
        </details>)}
        </div>
        <StockReport stock={stock} labels={labels} judgment={judgment} />
      </div>
    </DetailSection>
  );
}
