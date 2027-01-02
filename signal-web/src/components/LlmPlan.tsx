import { formatKST, formatPrice } from '@/lib/judge';
import { expandTerms } from '@/lib/labels';
import { unavailable } from '@/lib/detail-view';
import { formatConfidence, llmNotice, llmStatuses, priceSourceLabel } from '@/lib/llm-judgments';
import type { LlmRepresentative } from '@/types/llm-judgment';
import { PriceRangeChart } from './DetailCharts';
import { DetailItem, StatGrid } from './DetailSection';
import styles from './Detail.module.css';

const reasonLabels: Partial<Record<LlmRepresentative['status'], string>> = {
  excluded: '제외 사유', skip: '보류 사유',
};

export default function LlmPlan({ judgment, currentPrice = null, reason }: {
  judgment?: LlmRepresentative; currentPrice?: number | null; reason?: string;
}) {
  const status = judgment?.status ?? 'pending';
  const { label, tone } = llmStatuses[status];
  const prices = judgment?.prices;
  const source = priceSourceLabel(judgment?.price_source);
  return (
    <DetailItem item="ai-plan" id="ai-plan" title="AI 매매 계획">
      <StatGrid items={reason ? [
        { label: '신뢰도', value: unavailable(reason) },
        { label: '유효 상태', value: unavailable(reason) },
        { label: '가격 승률', value: unavailable(reason) },
      ] : [
        { label: '신뢰도', value: formatConfidence(judgment?.confidence) },
        { label: '유효 상태', value: label, tone },
        { label: '가격 승률', value: formatConfidence(judgment?.price_confidence) },
      ]} />
      <PriceRangeChart judgment={judgment} currentPrice={currentPrice} reason={reason} />
      {prices && <details>
        <summary>계획 가격과 추격 한도</summary>
        <StatGrid items={[
          { label: '진입가', value: formatPrice(prices.entry), tone: 'var(--link)' },
          { label: '추격 한도', value: formatPrice(prices.chaseLimit) },
          { label: '손절가', value: formatPrice(prices.stop), tone: 'var(--quality-bad)' },
          { label: '목표가', value: formatPrice(prices.target), tone: 'var(--quality-good)' },
        ]} />
      </details>}
      <div className={styles.body}>
        {judgment?.reason && <details>
          <summary>판정 근거</summary>
          <p>{reasonLabels[status] ?? '근거'} · {expandTerms(judgment.reason)}</p>
        </details>}
        {source && <p className={styles.meta}>가격 출처 · {source}</p>}
        {judgment?.judged_at && <p className={styles.meta}>
          판정 {formatKST(judgment.judged_at)}
          {status === 'valid' && judgment.expires_at && ` · 유효 기한 ${formatKST(judgment.expires_at)}`}
        </p>}
        <p className={styles.meta}>{llmNotice}</p>
      </div>
    </DetailItem>
  );
}
