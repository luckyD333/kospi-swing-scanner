import StockReport from '@/app/screen/StockReport';
import type { StagedCandidate } from '@/lib/home-candidates';
import { SCREEN_MIN_SCORE } from '@/lib/home-grid';
import { formatKST, formatPrice, isStale, timestamp } from '@/lib/judge';
import { conditionName, isBatchStale } from '@/lib/judge-screen';
import { expandTerms } from '@/lib/labels';
import type { ScreenData, ScreenStock } from '@/types/judge-screen';
import type { DiscussionTurn, MusePick } from '@/types/muse-results';
import type { PlanJudgment } from '@/types/plan-judgments';
import DetailSection, { StatGrid } from './DetailSection';
import { PickReport } from './JudgeList';
import { notice } from './judgeNotice';
import styles from './Detail.module.css';

interface Plan {
  entry: number | null;
  stop: number | null;
  target: number | null;
  target_estimated?: boolean;
}

// 출처마다 기준이 다르므로 가격을 합치지 않고 각 구역에 따로 보여 준다.
function PlanGrid({ plan, rr }: { plan: Plan; rr?: number }) {
  return <StatGrid items={[
    { label: '진입가', value: formatPrice(plan.entry), tone: 'var(--link)' },
    { label: '손절가', value: formatPrice(plan.stop), tone: 'var(--quality-bad)' },
    {
      label: '목표가', tone: 'var(--quality-good)',
      value: formatPrice(plan.target) + (plan.target != null && plan.target_estimated ? ' (추정)' : ''),
      sub: rr != null && `손익비 ${rr}`,
    },
  ]} />;
}

function Updated({ at, stale, href, link }: { at: string; stale: boolean; href: string; link: string }) {
  return (
    <>
      생성 {formatKST(at)}
      {stale && <span style={{ color: 'var(--quality-warn)' }}> · 오래된 데이터</span>}
      {' · '}<a href={href}>{link}</a>
    </>
  );
}

export function AiSection({ pick, discussion, generatedAt, now }: {
  pick: MusePick; discussion?: DiscussionTurn[]; generatedAt: string; now: number;
}) {
  return (
    <DetailSection id="source-ai" title={`AI 추천 ${pick.rank}위`} meta={
      <Updated at={generatedAt} stale={isStale(generatedAt, now)} href="/judge" link="AI 추천 보기" />
    }>
      <PlanGrid plan={pick} />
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
    <DetailSection id="source-screen" title="스크리너" meta={
      <Updated at={data.generated_at} stale={isBatchStale(timestamp(data.generated_at), now)}
        href="/screen" link="스크리너 보기" />
    }>
      <StatGrid items={[
        { label: '점수', value: stock.score ?? '—' },
        { label: '단계', value: stock.stage_name || '—', sub: stock.stage_sub },
        { label: '판정', value: stock.verdict || '—' },
      ]} />
      {stock.plan && <PlanGrid plan={stock.plan} rr={stock.plan.rr} />}
      <div className={styles.body}>
        <p>{selected
          ? `선정 이유 · 점수 ${SCREEN_MIN_SCORE}점 이상`
          : `점수 ${SCREEN_MIN_SCORE}점 미만으로 스크리너 선정 기준에는 들지 않습니다`}</p>
        {candidate && (
          <p>
            후보 단계 · <span style={{ color: candidate.tone }}>{candidate.label}</span>
            {candidate.combination && ` · ${candidate.combination.name}`}
            {candidate.remaining.length > 0 && ` · 남은 조건: ${candidate.remaining.map(expandTerms).join(' · ')}`}
          </p>
        )}
        <StockReport stock={stock} labels={labels} judgment={judgment} />
      </div>
    </DetailSection>
  );
}
