import { expandTerms, timeframeLabel } from '@/lib/labels';
import { actionLabels, llmRejectLabel, llmSourceLabel, styleLabels } from '@/lib/llm-judgments';
import type { LlmJudgment } from '@/types/llm-judgment';
import { metaValidity, unavailable } from '@/lib/detail-view';
import { DetailItem } from './DetailSection';
import JudgmentMeta from './JudgmentMeta';
import styles from './Detail.module.css';

function Judgment({ judgment, now, blocked }: { judgment: LlmJudgment; now: number; blocked: boolean }) {
  const { passed, timeframe, action, reason, stateSummary } = judgment;
  const validity = metaValidity(judgment, now);
  const label = blocked ? '차단' : validity.label;
  const enabled = !blocked && validity.enabled;
  return (
    <article className={styles.match}>
      <details>
        <summary>
          <strong>{llmSourceLabel(judgment)}</strong>
          {timeframe && <span>{timeframeLabel(timeframe)}</span>}
          <span>{styleLabels[judgment.style]}</span>
          <span>유효 상태 <b style={{ color: blocked ? 'var(--quality-bad)' : validity.tone }}>{label}</b></span>
          {/* 과거 판단은 판정 당시 결과라는 라벨 아래에만 보존한다. */}
          <span>판정 당시 결과 <b>{passed ? '통과' : '탈락'}</b></span>
          {action && <span>{enabled ? '진입 판단' : '판정 당시 진입 판단'}<b>{actionLabels[action]}</b></span>}
        </summary>
        {!passed && <p>제외 사유 · {llmRejectLabel(judgment)}</p>}
        {reason && <p>근거 · {expandTerms(reason)}</p>}
        {stateSummary && <p>상태 요약 · {expandTerms(stateSummary)}</p>}
        <JudgmentMeta
          inputPrice={judgment.inputPrice} inputAsOf={judgment.inputAsOf}
          judgedAt={judgment.judgedAt} expiresAt={judgment.expiresAt}
          validityLabel={label} disclosureStatus={judgment.disclosureStatus}
          fundamentalsInjected={judgment.fundamentalsInjected} />
      </details>
    </article>
  );
}

// 순서와 출처별 최신 선택은 API 가 정한다.
export default function LlmSection({ judgments, now, reason, blocked = false }: {
  judgments: LlmJudgment[]; now: number; reason?: string; blocked?: boolean;
}) {
  return (
    <DetailItem item="llm-judgments" id="source-llm" title="LLM 전략별 판정">
      {!judgments.length && <p className={styles.meta}>{unavailable(reason || 'LLM 전략별 판정 없음')}</p>}
      {judgments.map(judgment => (
        <Judgment key={[judgment.source, judgment.strategy, judgment.timeframe, judgment.style].join('|')}
          judgment={judgment} now={now} blocked={blocked} />
      ))}
      {judgments.length > 0 && <p className={styles.note}>참고용 판정이며 주문과 모의 계좌에 반영하지 않습니다.</p>}
    </DetailItem>
  );
}
