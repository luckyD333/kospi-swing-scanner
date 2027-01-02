import { formatKST, isStale } from '@/lib/judge';
import { expandTerms, timeframeLabel } from '@/lib/labels';
import { actionLabels, llmRejectLabel, llmSourceLabel, styleLabels } from '@/lib/llm-judgments';
import type { LlmJudgment } from '@/types/llm-judgment';
import { unavailable } from '@/lib/detail-view';
import { DetailItem } from './DetailSection';
import styles from './Detail.module.css';

function Judgment({ judgment, now }: { judgment: LlmJudgment; now: number }) {
  const { passed, timeframe, action, reason, state_summary, judged_at } = judgment;
  return (
    <article className={styles.match}>
      <details>
        <summary>
          <strong>{llmSourceLabel(judgment)}</strong>
          {timeframe && <span>{timeframeLabel(timeframe)}</span>}
          <span>{styleLabels[judgment.style]}</span>
          <span>결과 <b style={{ color: passed ? 'var(--quality-good)' : 'var(--quality-bad)' }}>{passed ? '통과' : '탈락'}</b></span>
          <span>진입 판단<b>{action ? actionLabels[action] : '—'}</b></span>
        </summary>
        {!passed && <p>제외 사유 · {llmRejectLabel(judgment)}</p>}
        {reason && <p>근거 · {expandTerms(reason)}</p>}
        {state_summary && <p>상태 요약 · {expandTerms(state_summary)}</p>}
        <p className={styles.meta}>
          판정 {formatKST(judged_at)}
          {isStale(judged_at, now) && <span style={{ color: 'var(--quality-warn)' }}> · 오래된 데이터</span>}
        </p>
      </details>
    </article>
  );
}

// 순서와 출처별 최신 선택은 API 가 정한다.
export default function LlmSection({ judgments, now, reason }: {
  judgments: LlmJudgment[]; now: number; reason?: string;
}) {
  return (
    <DetailItem item="llm-judgments" id="source-llm" title="LLM 전략별 판정">
      {!judgments.length && <p className={styles.meta}>{unavailable(reason || 'LLM 전략별 판정 없음')}</p>}
      {judgments.map(judgment => (
        <Judgment key={[judgment.source, judgment.strategy, judgment.timeframe, judgment.style].join('|')}
          judgment={judgment} now={now} />
      ))}
      {judgments.length > 0 && <p className={styles.note}>참고용 판정이며 주문과 모의 계좌에 반영하지 않습니다.</p>}
    </DetailItem>
  );
}
