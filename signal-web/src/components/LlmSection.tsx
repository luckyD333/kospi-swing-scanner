import { formatKST, formatPrice, isStale } from '@/lib/judge';
import { expandTerms, timeframeLabel } from '@/lib/labels';
import { actionLabels, llmRejectLabel, llmSourceLabel, styleLabels } from '@/lib/llm-judgments';
import type { LlmJudgment } from '@/types/llm-judgment';
import DetailSection, { StatGrid } from './DetailSection';
import styles from './Detail.module.css';

function Judgment({ judgment, now }: { judgment: LlmJudgment; now: number }) {
  const { passed, prices, timeframe, action, win_prob, reason, state_summary, judged_at } = judgment;
  return (
    <article className={styles.match}>
      <header>
        <h3>{llmSourceLabel(judgment)}</h3>
        {timeframe && <span>{timeframeLabel(timeframe)}</span>}
        <span>{styleLabels[judgment.style]}</span>
      </header>
      <StatGrid items={[
        { label: '결과', value: passed ? '통과' : '탈락', tone: passed ? 'var(--quality-good)' : 'var(--quality-bad)' },
        { label: '추정 승률', value: win_prob == null ? '—' : `${win_prob}%` },
        { label: '진입 판단', value: action ? actionLabels[action] : '—' },
      ]} />
      {passed && prices && <StatGrid items={[
        { label: '진입가', value: formatPrice(prices.entry), tone: 'var(--link)' },
        { label: '손절가', value: formatPrice(prices.stop), tone: 'var(--quality-bad)' },
        { label: '목표가', value: formatPrice(prices.target), tone: 'var(--quality-good)' },
        { label: '추격 한도', value: formatPrice(prices.chaseLimit) },
      ]} />}
      <div className={styles.body}>
        {!passed && <p>제외 사유 · {llmRejectLabel(judgment)}</p>}
        {reason && <p>근거 · {expandTerms(reason)}</p>}
        {state_summary && <p>상태 요약 · {expandTerms(state_summary)}</p>}
        <p className={styles.meta}>
          판정 {formatKST(judged_at)}
          {isStale(judged_at, now) && <span style={{ color: 'var(--quality-warn)' }}> · 오래된 데이터</span>}
        </p>
      </div>
    </article>
  );
}

// 순서와 출처별 최신 선택은 API 가 정한다.
export default function LlmSection({ judgments, now }: { judgments: LlmJudgment[]; now: number }) {
  return (
    <DetailSection id="source-llm" title="LLM 필터·가격 판정">
      {judgments.map(judgment => (
        <Judgment key={[judgment.source, judgment.strategy, judgment.timeframe, judgment.style].join('|')}
          judgment={judgment} now={now} />
      ))}
      <p className={styles.note}>참고용 판정이며 주문과 모의 계좌에 반영하지 않습니다.</p>
    </DetailSection>
  );
}
