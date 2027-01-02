'use client';

import { useState } from 'react';
import { unavailable } from '@/lib/detail-view';
import { formatPrice } from '@/lib/judge';
import type { LlmPrices } from '@/types/llm-judgment';
import styles from './Detail.module.css';

// 실측 종가선 + 실측 거래량만 그린다. 캔들·합성 추세선은 만들지 않는다.
// 거래량 결측(null)은 막대를 그리지 않고 호버에서 미제공으로 구분한다. 실제 0은 0으로 표시한다.
export interface DetailBar {
  date: string;
  close: number;
  volume: number | null;
}

export function movingAverage(bars: DetailBar[], period: number): (number | null)[] {
  // 전체 확보 구간(선행 봉 포함)에서 계산한다. 실측 종가가 부족한 구간은 그리지 않는다.
  let sum = 0;
  return bars.map((bar, i) => {
    sum += bar.close;
    if (i >= period) sum -= bars[i - period].close;
    return i >= period - 1 ? sum / period : null;
  });
}

const PERIODS = [5, 20, 60] as const;
const MA_PERIODS = [5, 20, 60] as const;
const MA_COLORS: Record<number, string> = {
  5: 'var(--quality-warn)', 20: 'var(--link)', 60: 'var(--muted)',
};

function day(value: string) {
  return value.replace(/^(\d{4})(\d{2})(\d{2})$/, '$1.$2.$3')
    .replace(/^(\d{4})-(\d{2})-(\d{2})$/, '$1.$2.$3');
}

export default function DetailPriceChart({ bars, prices, support, planEnabled, referenceLabel, reason }: {
  bars: DetailBar[];
  prices?: LlmPrices | null;
  support?: number | null;
  planEnabled?: boolean;
  referenceLabel?: string;
  reason?: string;
}) {
  const [period, setPeriod] = useState<number>(60);
  const [maOn, setMaOn] = useState<Record<number, boolean>>({ 5: true, 20: true, 60: true });
  const [hover, setHover] = useState<number>();

  if (!bars.length) {
    return <p className={styles.meta}>{unavailable(reason || '일봉 데이터 없음')}</p>;
  }
  const shown = bars.slice(-period);
  const offset = bars.length - shown.length;
  const mas = Object.fromEntries(MA_PERIODS.map(p => [p, movingAverage(bars, p).slice(offset)]));
  const last = shown.length - 1;
  const current = Math.min(last, hover ?? last);
  const bar = shown[current];

  const lines = [
    prices && { label: '진입', price: prices.entry, color: 'var(--link)' },
    prices && { label: '손절', price: prices.stop, color: 'var(--quality-bad)' },
    prices && { label: '목표', price: prices.target, color: 'var(--quality-good)' },
    support != null && { label: '지지', price: support, color: 'var(--muted)' },
  ].filter((line): line is { label: string; price: number; color: string } =>
    !!line && Number.isFinite(line.price) && line.price > 0);
  const values = [
    ...shown.map(b => b.close),
    ...MA_PERIODS.flatMap(p => maOn[p] ? mas[p].filter((v): v is number => v != null) : []),
    ...lines.map(line => line.price),
  ];
  const high = Math.max(...values);
  const low = Math.min(...values);
  const maxVolume = Math.max(1, ...shown.map(b => b.volume ?? 0));
  const x = (i: number) => last === 0 ? 250 : i * 500 / last;
  // 가격 영역 y 12~150, 거래량 영역 y 158~190
  const y = (price: number) => high === low ? 81 : 150 - 138 * (price - low) / (high - low);
  const barWidth = Math.min(24, Math.max(1, 500 / shown.length * 0.7));
  const maText = MA_PERIODS
    .map(p => mas[p][current] == null ? null : `MA${p} ${formatPrice(Math.round(mas[p][current]!))}`)
    .filter(Boolean).join(' · ');

  return <div className={styles.chart} data-chart="price-chart"
    onPointerLeave={() => setHover(undefined)}>
    <div className={styles.chartControls}>
      <span role="group" aria-label="차트 기간">
        {PERIODS.map(p => <button key={p} type="button" aria-pressed={period === p}
          onClick={() => { setPeriod(p); setHover(undefined); }}>{p}일</button>)}
      </span>
      <span role="group" aria-label="이동평균선">
        {MA_PERIODS.map(p => <button key={p} type="button" aria-pressed={maOn[p]}
          onClick={() => setMaOn(prev => ({ ...prev, [p]: !prev[p] }))}>MA{p}</button>)}
      </span>
    </div>
    <p>
      <strong>{day(bar.date)} · {formatPrice(bar.close)}</strong>
      <span>{bar.volume == null ? '거래량 미제공' : `거래량 ${bar.volume.toLocaleString('ko-KR')}주`}
        {maText && ` · ${maText}`}</span>
    </p>
    <p className={styles.meta}>
      실측 종가선 · 거래량
      {lines.length > 0 && (planEnabled
        ? ' · 진입/손절/목표/지지선'
        : ` · 참고선 (${referenceLabel || '참고 구간'})`)}
    </p>
    <svg viewBox="-5 0 600 216" role="img"
      aria-label={`종가 추이 ${day(shown[0].date)}부터 ${day(shown[last].date)}까지`}
      onPointerMove={event => {
        const rect = event.currentTarget.getBoundingClientRect();
        if (!rect.width) return;
        const ratio = (event.clientX - rect.left) / rect.width;
        setHover(Math.max(0, Math.min(last, Math.round(ratio * 600 / 500 * last))));
      }}>
      {[high, (low + high) / 2, low].map((value, i) => <g key={i}>
        <line x2="500" y1={y(value)} y2={y(value)} stroke="var(--hairline)" />
        <text x="595" y={y(value) + 5} textAnchor="end">{Math.round(value).toLocaleString('ko-KR')}</text>
      </g>)}
      {shown.map((b, i) => b.volume == null ? null : (
        <rect key={b.date + i} data-volume={b.volume}
          x={x(i) - barWidth / 2} width={barWidth}
          y={190 - 32 * b.volume / maxVolume} height={32 * b.volume / maxVolume}
          fill="var(--muted)" opacity="0.45" />
      ))}
      {lines.map(line => <g key={line.label}>
        <line data-line={line.label} x2="500" y1={y(line.price)} y2={y(line.price)}
          stroke={line.color} strokeWidth="1.2"
          strokeDasharray={planEnabled ? undefined : '5 4'} />
        <text x="504" y={y(line.price) + 5} fill={line.color}>
          {line.label} {Math.round(line.price).toLocaleString('ko-KR')}
        </text>
      </g>)}
      {MA_PERIODS.filter(p => maOn[p]).map(p => {
        const points = mas[p]
          .map((value, i) => value == null ? null : `${x(i)},${y(value)}`)
          .filter(Boolean).join(' ');
        return points ? <polyline key={p} data-ma={p} points={points} fill="none"
          stroke={MA_COLORS[p]} strokeWidth="1.2" vectorEffect="non-scaling-stroke" /> : null;
      })}
      <polyline points={shown.map((b, i) => `${x(i)},${y(b.close)}`).join(' ')} fill="none"
        stroke="var(--accent)" strokeWidth="2" vectorEffect="non-scaling-stroke" />
      <line x1={x(current)} x2={x(current)} y1="8" y2="190" stroke="var(--hairline-strong)" />
      <circle cx={x(current)} cy={y(bar.close)} r="4" fill="var(--ink)" />
      <text y="210">{day(shown[0].date)}</text>
      <text x="500" y="210" textAnchor="end">{day(shown[last].date)}</text>
    </svg>
    <input type="range" min={0} max={last} value={current} aria-label="거래일별 종가"
      aria-valuetext={day(bar.date) + ' ' + formatPrice(bar.close)}
      onChange={event => setHover(Number(event.target.value))} />
  </div>;
}
