import { formatPrice } from '@/lib/judge';
import { formatConfidence, isPassed, llmStatuses } from '@/lib/llm-judgments';
import type { LlmStatus, LlmSummary } from '@/types/llm-judgment';
import { MetricRow } from './CardShell';
import styles from './Card.module.css';

// 조회에 실패한 종목은 대기 중인지 알 수 없으므로 pending 과 구분한다.
function LlmBadge({ status }: { status?: LlmStatus }) {
  const { label, tone } = status ? llmStatuses[status] : { label: 'AI 판정 확인 불가', tone: 'var(--muted)' };
  return <span className={styles.badges}><span style={{ color: tone }}>{label}</span></span>;
}

// 카드, 스크리너 표, AI 추천이 함께 쓰는 판정 요약
export default function LlmVerdict({ summary }: { summary?: LlmSummary }) {
  return (
    <MetricRow items={[
      {
        label: 'AI 매매 신뢰도', value: formatConfidence(summary?.confidence),
        sub: <LlmBadge status={summary?.status} />,
      },
      {
        label: 'AI 진입가', value: formatPrice(isPassed(summary) ? summary!.entry : null),
        tone: 'var(--link)',
      },
    ]} />
  );
}

export function PassedOnlyButton({ active, available, onChange }: {
  active: boolean; available: boolean; onChange: (active: boolean) => void;
}) {
  return (
    <button type="button" aria-pressed={active} disabled={!active && !available} onClick={() => onChange(!active)}>
      통과 종목만
    </button>
  );
}
