import type { MarketPhaseRun, MarketPhaseSnapshot } from '@/types/signal';
import { ts } from '@/lib/typography';

interface Props {
  data: MarketPhaseSnapshot;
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

// 받침 유무로 조사를 고른다. ㄹ 받침 뒤에는 '으로' 대신 '로'를 쓴다.
function josa(word: string, withFinal: string, withoutFinal: string): string {
  const code = word.charCodeAt(word.length - 1) - 0xac00;
  if (code < 0 || code > 11171) return word + withoutFinal;
  const final = code % 28;
  if (withFinal === '으로' && final === 8) return word + withoutFinal;
  return word + (final ? withFinal : withoutFinal);
}

const num = (v: number, digits = 0): string =>
  v.toLocaleString('ko-KR', { minimumFractionDigits: digits, maximumFractionDigits: digits });

// 기준일과 같은 해면 연도를 뺀다: 2026-07-08 → 7월 8일
const krDate = (iso: string, asof: string): string => {
  const [y, m, d] = iso.split('-').map(Number);
  return `${y !== Number(asof.slice(0, 4)) ? `${y}년 ` : ''}${m}월 ${d}일`;
};

const isFriday = (iso: string): boolean => new Date(`${iso}T00:00:00Z`).getUTCDay() === 5;

// core/decision/market_phase.py classify_stages 판정 규칙을 풀어 쓴 설명
const STAGE_MEANING: Record<string, string> = {
  급락장: '20거래일 동안 10% 넘게 빠진 구간이에요.',
  급등장: '20거래일 동안 10% 넘게 오른 구간이에요.',
  지속하락장: '종가가 내려가는 60일선 아래에 있거나, 1년 고점보다 20% 넘게 빠져 있는 구간이에요.',
  상승장: '종가가 올라가는 60일선 위에 있는 구간이에요.',
  횡보: '급등락도 뚜렷한 추세도 없는 구간이에요.',
};

export interface MarketBriefLine {
  label: '지수 위치' | '장세 흐름' | '주간 판단';
  text: string;
}

// 장세 페이로드를 시황 설명 문장으로 바꾼다. 새 계산 없이 market_phase 값만 쓴다.
export function marketBrief(data: MarketPhaseSnapshot): MarketBriefLine[] {
  const { cycle, stage, weekly, signals, metrics: m, asof } = data;
  const lines: MarketBriefLine[] = [];

  const dd = Math.abs(m.drawdown_1y_pct);
  const above20 = m.close >= m.ma20;
  const above60 = m.close >= m.ma60;
  const side = (above: boolean) => (above ? '위' : '아래');
  const maText = above20 === above60
    ? `20일선(${num(m.ma20)})과 60일선(${num(m.ma60)}) ${side(above20)}에 있어요.`
    : `20일선(${num(m.ma20)}) ${side(above20)}, 60일선(${num(m.ma60)}) ${side(above60)}에 있어요.`;
  lines.push({
    label: '지수 위치',
    text: (dd < 0.5
      ? `KOSPI는 1년 고점 근처인 ${num(m.close, 2)} 수준이에요. `
      : `KOSPI는 1년 고점보다 ${dd.toFixed(1)}% 낮은 ${num(m.close, 2)} 수준이에요. `)
      + `최근 20거래일 동안 ${Math.abs(m.return_20d_pct).toFixed(1)}% ${m.return_20d_pct >= 0 ? '올랐' : '내렸'}고, ${maText}`,
  });

  const flow = [`${krDate(cycle.start, asof)}부터 ${cycle.days}거래일째 ${cycle.label} 국면이에요.`];
  if (cycle.history_median_days != null && cycle.percentile != null && cycle.progress) {
    flow.push(`과거 ${cycle.label} 국면 ${cycle.history_count}번은 보통 ${cycle.history_median_days}거래일 이어졌고, `
      + `지금은 그중 ${cycle.percentile.toFixed(0)}%보다 길어서 ${josa(cycle.progress, '으로', '로')} 봐요.`);
  }
  flow.push(`세부 장세는 ${krDate(stage.start, asof)}부터 ${stage.days}거래일째 ${josa(stage.label, '이에요', '예요')}.`);
  if (STAGE_MEANING[stage.label]) {
    flow.push(`${josa(stage.label, '은', '는')} ${STAGE_MEANING[stage.label]}`);
  }
  if (stage.history_median_days != null && stage.progress) {
    flow.push(`과거 ${stage.label} ${stage.history_count}번은 보통 ${stage.history_median_days}거래일 이어졌고, `
      + `지금은 ${josa(stage.progress, '이에요', '예요')}.`);
  }
  for (const s of signals) flow.push(`전환 신호: ${s.label} (${s.detail}).`);
  lines.push({ label: '장세 흐름', text: flow.join(' ') });

  if (weekly) {
    const week: string[] = [];
    const next = weekly.next_week;
    if (weekly.action && weekly.prev_label) {
      week.push(weekly.action.rest
        ? `지난주 KOSPI 주봉이 ${josa(weekly.prev_label, '으로', '로')} 끝나서 이번 주는 신규 매수를 쉬는 주예요.`
        : weekly.prev_label === '급락장'
          ? '지난주 KOSPI 주봉은 급락장이었지만, 쉬기 규칙은 지속하락장 다음 주에만 적용해서 이번 주는 매수 가능한 주예요.'
          : `지난주 KOSPI 주봉이 ${josa(weekly.prev_label, '으로', '로')} 끝나서 이번 주는 매수 가능한 주예요.`);
    }
    if (next.action) {
      const nextText = next.action.rest ? '신규 매수를 쉬어요' : '매수 가능한 주예요';
      week.push(isFriday(weekly.asof)
        ? `이번 주 주봉은 ${josa(weekly.label, '으로', '로')} 끝나서 다음 주는 ${nextText}.`
        : `이번 주 주봉은 지금까지 ${josa(weekly.label, '이라', '라')}, 이대로 끝나면 다음 주는 ${nextText}.`);
    }
    if (next.up_ratio != null && next.bias) {
      const base = `전체 평균 ${next.base_up_ratio.toFixed(0)}%`;
      const cmp = next.bias === '하락 우위' ? `${base}보다 낮았어요`
        : next.bias === '상승 우위' ? `${base}보다 높았어요`
        : `${base}와 비슷했어요`;
      week.push(`과거 같은 주봉 장세였던 ${next.samples}주 가운데 다음 주에 오른 주는 ${next.up_ratio.toFixed(0)}%로, ${cmp}.`);
    }
    if (week.length) lines.push({ label: '주간 판단', text: week.join(' ') });
  }
  return lines;
}

export function MarketBrief({ data }: { data: MarketPhaseSnapshot }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
      {marketBrief(data).map((line) => (
        <p key={line.label} style={{ ...ts('caption', 'var(--body)'), margin: 0, lineHeight: 1.6 }}>
          <span style={{ ...ts('caption-sm', 'var(--muted)'), display: 'inline-block', minWidth: '64px' }}>
            {line.label}
          </span>
          {line.text}
        </p>
      ))}
    </div>
  );
}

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

export default function MarketPhaseIndicator({ data }: Props) {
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
