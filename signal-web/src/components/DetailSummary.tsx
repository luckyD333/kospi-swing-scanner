import {
  axisRates, conditionsFor, type DetailValidity, type FlowSummary, unavailable,
} from '@/lib/detail-view';
import { FlowBars, PriceRangeChart, ScoreGauge } from './DetailCharts';
import type { UnifiedDetailProps } from './UnifiedDetail';
import styles from './Detail.module.css';

type Props = Pick<UnifiedDetailProps, 'ai' | 'technical' | 'quoteSnapshot'> & {
  flow: FlowSummary; flowReason: string; validity: DetailValidity;
};

// 4칸 요약: 기술 점수 · 가격 계획 구간 · 수급 5일 · 5축 조건 충족률.
// 상단에는 신뢰도·가격 승률·판정 분포·종합 판정 카드를 두지 않는다.
export default function DetailSummary({ ai, technical, quoteSnapshot, flow, flowReason, validity }: Props) {
  const { representative, referencePlan } = ai;
  const { stock, screen, stockReason } = technical;
  const rates = axisRates(conditionsFor(stock, screen?.algorithms));
  return <div className={styles.dashboard}>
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
      <h3>수급 5일</h3>
      <FlowBars flow={flow} reason={flowReason} />
    </article>
    <article data-card="axis-rates">
      <h3>5축 조건 충족률</h3>
      <div className={styles.axisRates}>
        {rates.map(({ axis, label, rate }) => <div key={axis} className={styles.axisRow}>
          <span>{label}</span>
          <span className={styles.axisTrack} aria-hidden>
            {rate != null && <span style={{ width: rate + '%' }} />}
          </span>
          <b>{rate == null ? unavailable('조건 자료 없음') : rate + '%'}</b>
        </div>)}
      </div>
      <span className={styles.meta}>충족 ÷ (충족 + 미충족) · 확인 불가 제외</span>
    </article>
  </div>;
}
