import type { MarketPhaseRun, MarketPhaseSnapshot } from '@/types/signal';
import { ts } from '@/lib/typography';

interface Props {
  data: MarketPhaseSnapshot;
  showBorder?: boolean;
}

const cycleColor = (label: string): string =>
  label === '상승' ? 'var(--gain)' : label === '하락' ? 'var(--loss)' : 'var(--flat)';

const stageColor = (label: string): string =>
  label === '급등장' || label === '상승장' ? 'var(--gain)'
  : label === '급락장' || label === '지속하락장' ? 'var(--loss)'
  : 'var(--flat)';

// "과거 같은 국면 31번 중 74%보다 김" — 진행도 판정 근거
const historyNote = (run: MarketPhaseRun, name: string): string =>
  run.percentile == null
    ? `${name} 진행도: 비교할 과거 이력 부족`
    : `${name} 진행도: ${run.start}부터 ${run.days}일째, `
      + `과거 같은 구간 ${run.history_count}번 중 ${run.percentile.toFixed(0)}%보다 김 `
      + `(보통 ${run.history_median_days}일)`;

const biasColor = (bias: string | null): string =>
  bias === '상승 우위' ? 'var(--gain)' : bias === '하락 우위' ? 'var(--loss)' : 'var(--flat)';

export default function MarketPhaseIndicator({ data, showBorder = false }: Props) {
  const { cycle, stage, signals, weekly } = data;
  const next = weekly?.next_week;
  const tooltip = [
    `정보용 · 매수 판단 미반영 · KOSPI 지수 기준 · 기준일 ${data.asof}`,
    historyNote(cycle, `${cycle.label} 국면`),
    historyNote(stage, stage.label),
    ...(weekly && next
      ? [`이번 주(${weekly.week_start}~) 주봉 ${weekly.label} ${weekly.weeks}주째 · `
        + `과거 같은 장세 ${next.samples}주 중 다음 주 상승 ${next.up_ratio ?? '-'}% `
        + `(평균 ${next.mean_return_pct ?? '-'}%, 전체 평균 상승 ${next.base_up_ratio}%)`]
      : []),
    ...signals.map((s) => `${s.label}: ${s.detail}`),
    `${data.history_from} 이후 이력과 비교 · 전환 신호는 예측이 아니라 조건 충족 여부`,
  ].join('\n');

  return (
    <div
      title={tooltip}
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: '8px',
        paddingRight: '20px',
        marginRight: '20px',
        borderRight: showBorder ? '1px solid var(--hairline)' : 'none',
        flexShrink: 0,
      }}
    >
      <span style={ts('caption-sm', 'var(--muted)')}>장세</span>
      <span style={{ ...ts('caption', cycleColor(cycle.label)), letterSpacing: '0.5px' }}>
        {cycle.label} 국면
      </span>
      <span style={ts('caption-sm', 'var(--muted-soft)')}>
        {cycle.days}일{cycle.progress ? ` · ${cycle.progress}` : ''}
      </span>
      <span style={ts('caption-sm', 'var(--muted)')}>|</span>
      <span style={ts('caption', stageColor(stage.label))}>{stage.label}</span>
      <span style={ts('caption-sm', 'var(--muted-soft)')}>
        {stage.days}일{stage.progress ? ` · ${stage.progress}` : ''}
      </span>
      {weekly && (
        <>
          <span style={ts('caption-sm', 'var(--muted)')}>|</span>
          <span style={ts('caption-sm', 'var(--muted)')}>이번 주</span>
          <span style={ts('caption', stageColor(weekly.label))}>{weekly.label}</span>
          {next?.bias && next.up_ratio != null && (
            <>
              <span style={ts('caption-sm', 'var(--muted)')}>다음 주</span>
              <span style={ts('caption', biasColor(next.bias))}>{next.bias}</span>
              <span style={ts('caption-sm', 'var(--muted-soft)')}>상승 {next.up_ratio.toFixed(0)}%</span>
            </>
          )}
        </>
      )}
      {signals.map((s) => (
        <span
          key={s.code}
          style={{
            ...ts('caption-sm', 'var(--warning)'),
            whiteSpace: 'nowrap',
            padding: '2px 8px',
            border: '1px solid var(--warning)',
            borderRadius: 'var(--radius-sm)',
          }}
        >
          {s.label}
        </span>
      ))}
    </div>
  );
}
