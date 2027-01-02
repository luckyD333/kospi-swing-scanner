import { type FlowSummary, verdictLine } from '@/lib/detail-view';
import { llmStatuses } from '@/lib/llm-judgments';
import { FlowBars, PriceRangeChart, ScoreGauge, VerdictDistributionChart } from './DetailCharts';
import type { UnifiedDetailProps } from './UnifiedDetail';
import styles from './Detail.module.css';

type Props = Pick<UnifiedDetailProps, 'ai' | 'technical' | 'currentPrice'> & {
  flow: FlowSummary; flowReason: string;
};

export default function DetailSummary({ ai, technical, currentPrice, flow, flowReason }: Props) {
  const { panel, pick, representative } = ai;
  const { stock, stockReason } = technical;
  return <div className={styles.dashboard}>
    <article data-card="verdict-line">
      <h3>종합 판정</h3>
      <p>{verdictLine(panel, pick, stock, representative)}</p>
    </article>
    <article data-card="verdict-distribution">
      <h3>거장·전문가 판정 분포</h3>
      <VerdictDistributionChart panel={panel} />
    </article>
    <article data-card="tech-score">
      <h3>기술 점수</h3>
      <ScoreGauge score={stock?.score} reason={stockReason} />
    </article>
    <article data-card="price-range">
      <h3>가격 계획 구간</h3>
      <PriceRangeChart judgment={representative} currentPrice={currentPrice} reason={ai.planReason} />
      {representative && <span className={styles.meta} style={{ color: llmStatuses[representative.status].tone }}>
        {llmStatuses[representative.status].label}
      </span>}
    </article>
    <article data-card="flow-5d">
      <h3>수급 5일 요약</h3>
      <FlowBars flow={flow} reason={flowReason} />
    </article>
  </div>;
}
