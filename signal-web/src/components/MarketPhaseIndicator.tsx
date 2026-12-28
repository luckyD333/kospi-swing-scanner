import { useId } from 'react';
import type { MarketPhaseSnapshot } from '@/types/signal';
import { ts } from '@/lib/typography';

interface Props {
  data: MarketPhaseSnapshot;
}

const stageColor = (label: string): string =>
  label === '급등장' || label === '상승장' ? 'var(--gain)'
  : label === '급락장' || label === '지속하락장' ? 'var(--loss)'
  : 'var(--flat)';

export default function MarketPhaseIndicator({ data }: Props) {
  const id = useId();
  const { cycle, stage, signals, weekly } = data;
  const action = weekly?.action;
  const next = weekly?.next_week;
  return (
    <>
      <button popoverTarget={id} style={ts('caption')}>
        <span style={{ color: stageColor(stage.label) }}>{stage.label}</span>
        {action && <strong>이번 주 {action.rest ? '매수 쉬기' : '매수 가능'}</strong>}
        <span aria-hidden="true">▾</span>
      </button>
      <div id={id} popover="auto" className="market-info">
        <strong>KOSPI 장세 · {data.asof}</strong>
        {[cycle, stage].map(run => (
          <p key={run.label}>
            {run.label}{run === cycle && ' 국면'} · {run.days}거래일{run.progress && ` · ${run.progress}`}
            {run.history_median_days != null && ` (과거 중앙값 ${run.history_median_days}거래일)`}
          </p>
        ))}
        <p>진행도는 과거 지속 기간과 비교한 값입니다. 종목 신호 점수에는 반영하지 않습니다.</p>
        {action && <p>이번 주 {action.label} ({action.basis})</p>}
        {weekly && next?.action && (
          <p>현재 주봉 {weekly.label} 유지 시 다음 주 {next.action.rest ? '쉬기' : '매수 가능'}</p>
        )}
        {next?.bias && next.up_ratio != null && (
          <p>과거 같은 장세 {next.samples}주 중 다음 주 상승 {next.up_ratio}% · 전체 {next.base_up_ratio}%</p>
        )}
        {signals.map(s => <p key={s.code} style={{ color: 'var(--warning)' }}>{s.label} · {s.detail}</p>)}
      </div>
    </>
  );
}
