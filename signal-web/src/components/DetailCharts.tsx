import type { Panel } from '@/lib/api';
import { type Condition, type FlowSummary, conditionLabels, pricePosition, signed, unavailable, verdictDistribution } from '@/lib/detail-view';
import { formatPrice } from '@/lib/judge';
import type { LlmRepresentative } from '@/types/llm-judgment';
import styles from './Detail.module.css';

export function VerdictDistributionChart({ panel }: { panel?: Panel | null }) {
  return <div data-chart="verdict-distribution" className={styles.distribution}>
    {verdictDistribution(panel).map(({ label, segments, reason }) =>
      <div key={label}>
        <div className={styles.barRow}>
          <span>{label}</span>
          <div className={styles.track} aria-hidden>
            {segments.map(({ verdict, color, percent }) =>
              <span key={verdict} style={{ width: percent + '%', background: color }} />)}
          </div>
        </div>
        <div className={styles.legend}>
          {segments.length ? segments.map(({ verdict, count, color }) =>
            <span key={verdict}><i style={{ background: color }} />{`${verdict} ${count}`}</span>)
            : unavailable(reason)}
        </div>
      </div>)}
  </div>;
}

export function ScoreGauge({ score, reason }: { score?: number | null; reason?: string }) {
  const value = score == null || !Number.isFinite(score) ? null : Math.max(0, Math.min(100, score));
  return <div data-chart="score-gauge" className={styles.gauge}>
    <svg viewBox="0 0 144 80" aria-hidden>
      <path d="M8 72 A64 64 0 0 1 136 72" stroke="var(--hairline)" />
      {value != null && <path d="M8 72 A64 64 0 0 1 136 72" stroke="var(--accent)"
        pathLength="100" strokeDasharray={value + ' 100'} />}
    </svg>
    {value == null ? <span className={styles.meta}>{unavailable(reason || '점수 미제공')}</span>
      : <strong>{value}<small> / 100</small></strong>}
  </div>;
}

export function PriceRangeChart({ judgment, currentPrice, reason }: {
  judgment?: LlmRepresentative; currentPrice: number | null; reason?: string;
}) {
  const prices = judgment?.prices;
  const valid = prices && prices.stop < prices.entry && prices.entry < prices.target;
  const entry = valid ? pricePosition(prices.entry, prices.stop, prices.target) : null;
  const position = valid && currentPrice != null ? pricePosition(currentPrice, prices.stop, prices.target) : null;
  return <div data-chart="price-range" className={styles.range}>
    <div className={styles.rangeLabels}>
      {([['손절', prices?.stop], ['진입', prices?.entry], ['목표', prices?.target]] as const)
        .map(([label, price]) => <span key={label}>{label}<b>{price?.toLocaleString('ko-KR') ?? '—'}</b></span>)}
    </div>
    <div className={styles.rangeBar} aria-hidden>
      {entry != null && <><span style={{ width: entry + '%' }} /><span /></>}
      {position != null && <i style={{ left: position + '%' }} />}
    </div>
    {!valid ? unavailable(prices ? '가격 순서 오류' : reason || '가격 계획 없음')
      : currentPrice == null ? unavailable('현재가 없음') : <span>현재가 {formatPrice(currentPrice)}
        {currentPrice < prices.stop ? ' · 손절 미만' : currentPrice > prices.target ? ' · 목표 초과' : ''}
      </span>}
  </div>;
}

export function FlowBars({ flow, reason }: { flow: FlowSummary; reason: string }) {
  const { days, totals } = flow;
  const max = Math.max(1, ...totals.map(({ value }) => Math.abs(value ?? 0)));
  return <div data-chart="flow-bars" className={styles.flowBars}>
    {totals.map(({ label, value }) => {
      const color = !value ? 'var(--body)' : value > 0 ? 'var(--gain)' : 'var(--loss)';
      return <div className={styles.barRow} key={label}>
        <span>{label}</span>
        <div className={styles.flowTrack} aria-hidden>
          {value != null && <span style={{
            background: color, width: Math.abs(value) / max * 50 + '%',
            [value < 0 ? 'right' : 'left']: '50%',
          }} />}
        </div>
        <b style={{ color }}>{value == null ? '—' : signed(value)}</b>
      </div>;
    })}
    <span className={styles.meta}>{days.length ? `최근 ${days.length}일 합계 (주)` : unavailable(reason)}</span>
    {days.length > 0 && totals.some(t => t.value == null) && <span>{unavailable('일부 날짜 수급 누락')}</span>}
  </div>;
}

export function ConditionHeatmap({ conditions, reason }: { conditions: Condition[]; reason: string }) {
  return <div data-chart="condition-heatmap">
    {conditions.length ? <>
      <div className={styles.cells}>
        {conditions.map(({ algorithm: { id }, name, status }) => {
          const label = `${name} · ${conditionLabels[status]}`;
          return <a key={id} data-status={status} href={'#condition-' + id} title={label} aria-label={label}>{id}</a>;
        })}
      </div>
      <div className={styles.legend}>
        {(['ok', 'unknown', 'miss'] as const).map((status, i) =>
          <span key={status} data-status={status}>{i > 0 && ' · '}<i />
            {`${conditionLabels[status]} ${conditions.filter(c => c.status === status).length}`}
          </span>)}
      </div>
    </> : <p className={styles.meta}>{unavailable(reason)}</p>}
  </div>;
}
