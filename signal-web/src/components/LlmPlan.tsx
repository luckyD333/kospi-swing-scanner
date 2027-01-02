import { formatKST, formatPrice } from '@/lib/judge';
import { expandTerms } from '@/lib/labels';
import { type DetailValidity, unavailable } from '@/lib/detail-view';
import { formatConfidence, llmNotice, priceOriginLabels, priceSourceLabel } from '@/lib/llm-judgments';
import type { FinalValue, ReferencePlan, RepresentativeJudgment } from '@/types/llm-judgment';
import { DetailItem, StatGrid } from './DetailSection';
import JudgmentMeta from './JudgmentMeta';
import styles from './Detail.module.css';

const reasonLabels: Partial<Record<RepresentativeJudgment['resultStatus'], string>> = {
  excluded: '제외 사유', skip: '보류 사유',
};

// 대표 판정 원본이 기본 계획이다. 최종 값이 다른 경로에서 바뀌었으면 출처를 나눠 보여 주고,
// 참고 가격에는 대표 판정의 신뢰도·승률·입력가를 붙이지 않는다.
export default function LlmPlan({ representative, finalValue, referencePlan, validity,
  currentPrice = null, reason }: {
  representative?: RepresentativeJudgment | null;
  finalValue?: FinalValue | null;
  referencePlan?: ReferencePlan | null;
  validity: DetailValidity;
  currentPrice?: number | null;
  reason?: string;
}) {
  const prices = representative?.prices ?? referencePlan?.prices ?? null;
  const referenceOnly = !representative?.prices && !!referencePlan;
  const rr = prices && prices.entry > prices.stop
    ? (prices.target - prices.entry) / (prices.entry - prices.stop) : null;
  const finalDiffers = finalValue?.prices && !finalValue.representativeLinked;
  return (
    <DetailItem item="ai-plan" id="ai-plan" title="AI 매매 계획">
      <StatGrid items={reason ? [
        { label: '신뢰도', value: unavailable(reason) },
        { label: '유효 상태', value: unavailable(reason) },
        { label: '가격 승률', value: unavailable(reason) },
      ] : [
        { label: '신뢰도', value: formatConfidence(representative?.confidence) },
        { label: '유효 상태', value: validity.label, tone: validity.tone },
        { label: '가격 승률', value: formatConfidence(representative?.priceConfidence) },
      ]} />
      {/* 가격 구간 그래프는 4칸 요약에 한 번만 둔다. 여기서는 계획 가격 수치만 보여 준다. */}
      {currentPrice != null && <p className={styles.meta}>현재가 {formatPrice(currentPrice)}</p>}
      {prices && <details>
        <summary>{validity.planEnabled ? '계획 가격' : '참고 가격'}과 판정 당시 손익비</summary>
        <StatGrid items={[
          { label: '진입가', value: formatPrice(prices.entry), tone: 'var(--link)' },
          { label: validity.referenceLabel, value: prices.chaseLimit == null
            ? unavailable('참고 구간 상단 미제공') : formatPrice(prices.chaseLimit) },
          { label: '손절가', value: formatPrice(prices.stop), tone: 'var(--quality-bad)' },
          { label: '목표가', value: formatPrice(prices.target), tone: 'var(--quality-good)' },
        ]} />
        <p className={styles.meta}>판정 당시 손익비 {rr == null ? unavailable('손익비 산출 불가') : rr.toFixed(2)}</p>
      </details>}
      <div className={styles.body}>
        {representative?.reason && <details>
          <summary>판정 근거</summary>
          <p>{reasonLabels[representative.resultStatus] ?? '근거'} · {expandTerms(representative.reason)}</p>
        </details>}
        {representative && <JudgmentMeta
          inputPrice={representative.inputPrice} inputAsOf={representative.inputAsOf}
          judgedAt={representative.judgedAt} expiresAt={representative.expiresAt}
          validityLabel={validity.label} disclosureStatus={representative.disclosureStatus}
          fundamentalsInjected={representative.fundamentalsInjected} />}
        {representative && representative.unreviewedDisclosures.length > 0 && (
          <p className={styles.meta}>미검토 공시 · {representative.unreviewedDisclosures
            .map(item => item.title ?? '제목 비공개').join(' · ')}</p>
        )}
        {referenceOnly && referencePlan && (
          <p className={styles.meta}>참고 가격 출처 · {priceSourceLabel(referencePlan.priceSource) ?? '출처 가격'}</p>
        )}
        {finalDiffers && finalValue.prices && (
          <p className={styles.meta}>
            최종 값 가격 · 진입 {formatPrice(finalValue.prices.entry)}
            {' · 손절 '}{formatPrice(finalValue.prices.stop)}
            {' · 목표 '}{formatPrice(finalValue.prices.target)}
            {' · 가격 출처 '}{priceOriginLabels[finalValue.priceOrigin ?? 'unknown']}
            {finalValue.priceAsOf && ` · ${formatKST(finalValue.priceAsOf)}`}
            {' · 대표 판정과 연결되지 않아 참고 정보로만 표시합니다'}
          </p>
        )}
        {!representative && finalValue && (
          <p className={styles.meta}>
            최종 값 · 가격 출처 {priceOriginLabels[finalValue.priceOrigin ?? 'unknown']}
            {finalValue.judgedAt && ` · ${formatKST(finalValue.judgedAt)}`}
          </p>
        )}
        <p className={styles.meta}>{llmNotice}</p>
      </div>
    </DetailItem>
  );
}
