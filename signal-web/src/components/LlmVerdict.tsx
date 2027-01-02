import { formatPrice } from '@/lib/judge';
import { formatConfidence, llmStatuses, priceSourceLabel } from '@/lib/llm-judgments';
import type { LlmSummary } from '@/types/llm-judgment';
import type { Metric } from './CardShell';
import styles from './Card.module.css';

// 조회에 실패한 종목은 대기 중인지 알 수 없으므로 pending 과 구분한다.
const statusOf = (summary?: LlmSummary) =>
  summary?.has_data_error ? { label: '데이터 오류', tone: 'var(--quality-bad)' }
  : summary?.held ? { label: '신규 공시 미검토', tone: 'var(--quality-warn)' }
  : summary?.status ? llmStatuses[summary.status]
  : { label: '판정 확인 불가', tone: 'var(--muted)' };

function LlmBadge({ summary }: { summary?: LlmSummary }) {
  const { label, tone } = statusOf(summary);
  return <span className={styles.badges}><span style={{ color: tone }}>{label}</span></span>;
}

const priceConfidenceText = (summary?: LlmSummary) =>
  summary?.price_confidence != null && `가격 승률 ${formatConfidence(summary.price_confidence)}`;

// 표의 한 칸. 열 제목이 신뢰도이므로 이름표를 반복하지 않는다. 가격은 판정 결과와 관계없이 적는다.
export function LlmCell({ summary }: { summary?: LlmSummary }) {
  const { label, tone } = statusOf(summary);
  const priceConfidence = priceConfidenceText(summary);
  const source = priceSourceLabel(summary?.price_source);
  return (
    <>
      <p>
        {formatConfidence(summary?.confidence)} <span style={{ color: tone }}>{label}</span>
        {priceConfidence && ` · ${priceConfidence}`}
      </p>
      {summary?.entry != null && (
        <p>
          진입 <span style={{ color: 'var(--link)' }}>{formatPrice(summary.entry)}</span>
          {' '}손절 <span style={{ color: 'var(--quality-bad)' }}>{formatPrice(summary.stop)}</span>
          {' '}목표 <span style={{ color: 'var(--quality-good)' }}>{formatPrice(summary.target)}</span>
          {source && ` (${source})`}
        </p>
      )}
    </>
  );
}

// 홈 카드와 AI 추천이 함께 쓰는 신뢰도 항목. 판정이 통과가 아니어도 상태를 함께 보여 준다.
export const confidenceMetric = (summary?: LlmSummary): Metric => ({
  label: '신뢰도', value: formatConfidence(summary?.confidence),
  sub: <><LlmBadge summary={summary} />{priceConfidenceText(summary)}</>,
});

// 세 가격은 어느 화면에서나 같고, 탈락하거나 만료된 종목도 신뢰도 항목의 상태와 함께 보여 준다.
export const priceMetrics = (summary?: LlmSummary, format = formatPrice): Metric[] => {
  return [
    {
      label: '진입가', value: format(summary?.entry ?? null), tone: 'var(--link)',
      sub: priceSourceLabel(summary?.price_source),
    },
    { label: '손절가', value: format(summary?.stop ?? null), tone: 'var(--quality-bad)' },
    { label: '목표가', value: format(summary?.target ?? null), tone: 'var(--quality-good)' },
  ];
};

export function PassedOnlyButton({ active, available, onChange }: {
  active: boolean; available: boolean; onChange: (active: boolean) => void;
}) {
  return (
    <button type="button" aria-pressed={active} disabled={!active && !available} onClick={() => onChange(!active)}>
      통과 종목만
    </button>
  );
}
