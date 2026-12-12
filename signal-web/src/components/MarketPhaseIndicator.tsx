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

const actionColor = (rest: boolean): string => (rest ? 'var(--loss)' : 'var(--gain)');

const biasColor = (bias: string | null): string =>
  bias === '상승 우위' ? 'var(--gain)' : bias === '하락 우위' ? 'var(--loss)' : 'var(--flat)';

// 신호 목록 위 이번 주 매매 안내. 근거: 2016~2025 10년 백테스트(966종목, 하루 상위 5개, 5일 보유,
// 비용 0.3%)에서 7개 전략 모두 같은 날 시장 평균을 넘지 못했고, 지수에 주봉 쉬기 규칙을 붙인 쪽이 나았다.
export function WeeklyActionBanner({ data }: { data: MarketPhaseSnapshot | null | undefined }) {
  const action = data?.weekly?.action;
  if (!action) return null;
  return (
    <div
      role="note"
      style={{
        ...ts('caption', action.rest ? 'var(--loss)' : 'var(--body)'),
        padding: '12px 20px',
        background: 'var(--canvas)',
        borderTop: '1px solid var(--hairline)',
      }}
    >
      {action.rest
        ? '이번 주는 신규 매수를 쉬는 주예요. 지난주 KOSPI 주봉이 지속하락장이었어요. '
          + 'KOSPI 지수 ETF도 현금으로 두는 주예요. 아래 신호는 참고용으로만 보세요.'
        : '이번 주는 매수 가능한 주예요. 2016~2025년 10년 검증에서 개별 종목 신호 7개는 모두 '
          + '같은 날 시장 평균을 넘지 못했고, KOSPI 지수 ETF를 들고 있는 쪽이 나았어요.'}
    </div>
  );
}

export default function MarketPhaseIndicator({ data, showBorder = false }: Props) {
  const { cycle, stage, signals, weekly } = data;
  const next = weekly?.next_week;
  const tooltip = [
    `KOSPI 지수 기준 · 기준일 ${data.asof} · 종목 신호 점수에는 반영하지 않음`,
    ...(weekly?.action
      ? [`이번 주 ${weekly.action.label} (${weekly.action.basis}) · 주봉이 지속하락장인 주가 끝나면 그다음 주는 신규 매수를 쉼`,
        'KOSPI 2001~2026 검증(다음 거래일 시가 체결): 계속 보유 연 8.8%·최대 낙폭 -56% → 쉬기 규칙 연 12.9%·최대 낙폭 -44%. '
        + '박스권(2009~2016)에서는 계속 보유보다 낮았음']
      : []),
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
        flexWrap: 'wrap',
        alignItems: 'center',
        gap: '6px 8px',
        paddingRight: '20px',
        marginRight: '20px',
        borderRight: showBorder ? '1px solid var(--hairline)' : 'none',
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
          {weekly.action && (
            <span
              style={{
                ...ts('caption-sm', actionColor(weekly.action.rest)),
                whiteSpace: 'nowrap',
                padding: '2px 8px',
                border: `1px solid ${actionColor(weekly.action.rest)}`,
                borderRadius: 'var(--radius-sm)',
              }}
            >
              {weekly.action.label}
            </span>
          )}
          <span style={ts('caption', stageColor(weekly.label))}>주봉 {weekly.label}</span>
          {next?.action && (
            <>
              <span style={ts('caption-sm', 'var(--muted)')}>다음 주</span>
              <span style={ts('caption', actionColor(next.action.rest))}>
                {next.action.rest ? '쉬기' : '매수 가능'} 예상
              </span>
            </>
          )}
          {next?.bias && next.up_ratio != null && (
            <>
              {!next.action && <span style={ts('caption-sm', 'var(--muted)')}>다음 주</span>}
              <span style={ts('caption-sm', biasColor(next.bias))}>
                {next.bias} · 상승 {next.up_ratio.toFixed(0)}%
              </span>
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
