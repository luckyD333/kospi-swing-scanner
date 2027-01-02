import { type DetailValidity, type FlowSummary, verdictLine } from '@/lib/detail-view';
import { FlowBars, PriceRangeChart, ScoreGauge } from './DetailCharts';
import type { UnifiedDetailProps } from './UnifiedDetail';
import styles from './Detail.module.css';

type Props = Pick<UnifiedDetailProps, 'ai' | 'technical' | 'quoteSnapshot'> & {
  flow: FlowSummary; flowReason: string; validity: DetailValidity;
};

// 상단 요약에는 신뢰도·가격 승률과 판정 분포를 두지 않는다.
export default function DetailSummary({ ai, technical, quoteSnapshot, flow, flowReason, validity }: Props) {
  const { panel, pick, representative, referencePlan } = ai;
  const { stock, stockReason } = technical;
  return <div className={styles.dashboard}>
    <article data-card="verdict-line">
      <h3>종합 판정</h3>
      <p>{verdictLine(panel, pick, stock, representative)}</p>
    </article>
    <article data-card="tech-score">
      <h3>기술 점수</h3>
      <ScoreGauge score={stock?.score} reason={stockReason} />
      <span className={styles.meta}>기술 지표 16항목 획득 배점 ÷ 확인 배점 × 100 · 확인 배점 70점 미만이면 산출 불가</span>
    </article>
    <article data-card="price-range">
      <h3>가격 계획 구간</h3>
      <PriceRangeChart prices={representative?.prices ?? referencePlan?.prices}
        currentPrice={quoteSnapshot?.price ?? null} validity={validity} reason={ai.planReason} />
      <span className={styles.meta} style={{ color: validity.tone }}>
        판정 유효 상태 · {validity.label}
      </span>
    </article>
    <article data-card="flow-5d">
      <h3>수급 5일 요약</h3>
      <FlowBars flow={flow} reason={flowReason} />
    </article>
  </div>;
}
