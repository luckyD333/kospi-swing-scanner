import { formatPrice } from '@/lib/judge';
import { formatConfidence, isPassed, llmStatuses } from '@/lib/llm-judgments';
import type { LlmStatus, LlmSummary } from '@/types/llm-judgment';
import type { Metric } from './CardShell';
import styles from './Card.module.css';

// 조회에 실패한 종목은 대기 중인지 알 수 없으므로 pending 과 구분한다.
const statusOf = (status?: LlmStatus) =>
  status ? llmStatuses[status] : { label: '판정 확인 불가', tone: 'var(--muted)' };

function LlmBadge({ status }: { status?: LlmStatus }) {
  const { label, tone } = statusOf(status);
  return <span className={styles.badges}><span style={{ color: tone }}>{label}</span></span>;
}

// 표의 한 칸. 열 제목이 신뢰도이므로 이름표를 반복하지 않고, 진입가는 통과한 종목에만 있어 그때만 적는다.
export function LlmCell({ summary }: { summary?: LlmSummary }) {
  const { label, tone } = statusOf(summary?.status);
  return (
    <>
      <p>{formatConfidence(summary?.confidence)} <span style={{ color: tone }}>{label}</span></p>
      {isPassed(summary) && <p>진입가 <span style={{ color: 'var(--link)' }}>{formatPrice(summary!.entry)}</span></p>}
    </>
  );
}

// 홈 카드와 AI 추천이 함께 쓰는 신뢰도 항목. 판정이 통과가 아니어도 상태를 함께 보여 준다.
export const confidenceMetric = (summary?: LlmSummary): Metric => ({
  label: '신뢰도', value: formatConfidence(summary?.confidence), sub: <LlmBadge status={summary?.status} />,
});

// 세 가격은 종목의 최종 값이다. 통과했고 만료되지 않은 판정에만 있으며 어느 화면에서나 같다.
export const priceMetrics = (summary?: LlmSummary, format = formatPrice): Metric[] => {
  const prices = isPassed(summary) ? summary : undefined;
  return [
    { label: '진입가', value: format(prices?.entry ?? null), tone: 'var(--link)' },
    { label: '손절가', value: format(prices?.stop ?? null), tone: 'var(--quality-bad)' },
    { label: '목표가', value: format(prices?.target ?? null), tone: 'var(--quality-good)' },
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
