import { disclosureLabels, unavailable } from '@/lib/detail-view';
import { formatKST, formatPrice } from '@/lib/judge';
import type { DisclosureStatus } from '@/types/llm-judgment';
import styles from './Detail.module.css';

// 판정별 메타데이터 한 줄. 입력 기준가는 판정 당시 가격이며 최신 시세로 바꾸지 않는다.
export default function JudgmentMeta({ inputPrice, inputAsOf, judgedAt, expiresAt,
  validityLabel, disclosureStatus, fundamentalsInjected }: {
  inputPrice?: number | null;
  inputAsOf?: string | null;
  judgedAt?: string | null;
  expiresAt?: string | null;
  validityLabel?: string;
  disclosureStatus?: DisclosureStatus;
  fundamentalsInjected?: boolean;
}) {
  return <p className={styles.meta}>
    입력 기준가 {inputPrice == null ? unavailable('입력 기준가 미제공') : formatPrice(inputPrice)}
    {inputAsOf && ` (${formatKST(inputAsOf)})`}
    {' · 생성 '}{judgedAt ? formatKST(judgedAt) : unavailable('생성 시각 미제공')}
    {expiresAt && ` · 유효 기한 ${formatKST(expiresAt)}`}
    {validityLabel && ` · 유효 상태 ${validityLabel}`}
    {disclosureStatus && ` · ${disclosureLabels[disclosureStatus]}`}
    {fundamentalsInjected === false && <> · <span data-badge="fundamentals-not-injected">재무 미반영</span></>}
  </p>;
}
