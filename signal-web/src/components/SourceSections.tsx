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

export function AiSection({ pick, discussion, generatedAt, now }: {
  pick: MusePick; discussion?: DiscussionTurn[]; generatedAt: string; now: number;
}) {
  return (
    <DetailSection id="source-ai" title={`AI 분석 ${pick.rank}위`} meta={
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
        { label: '단계', value: stock.stage_name || '—', sub: stock.stage_sub },
        { label: '판정', value: stock.verdict || '—' },
      ]} />
      <div className={styles.body}>
        <p>{selected
          ? `선정 이유 · 점수 ${SCREEN_MIN_SCORE}점 이상`
          : `점수 ${SCREEN_MIN_SCORE}점 미만으로 기술 분석 선정 기준에는 들지 않습니다`}</p>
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
