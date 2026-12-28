'use client';

import { useId } from 'react';
import type { FearGreedSnapshot } from '@/types/signal';
import { ts } from '@/lib/typography';

interface Props {
  data: FearGreedSnapshot;
}

const labelColor = (label: string): string => {
  switch (label) {
    case 'Extreme Fear':
      return 'var(--loss)';
    case 'Fear':
      return 'var(--loss-soft, var(--loss))';
    case 'Greed':
      return 'var(--gain-soft, var(--gain))';
    case 'Extreme Greed':
      return 'var(--gain)';
    case 'Neutral':
    default:
      return 'var(--flat)';
  }
};

function Sparkline({ points, color }: { points: number[]; color: string }) {
  if (points.length === 0) return null;
  const W = 80;
  const H = 18;
  const min = Math.min(...points);
  const max = Math.max(...points);
  const range = Math.max(1, max - min);
  const path = points
    .map((v, i) => {
      const x = (i / Math.max(1, points.length - 1)) * W;
      const y = H - ((v - min) / range) * H;
      return `${i === 0 ? 'M' : 'L'} ${x.toFixed(1)} ${y.toFixed(1)}`;
    })
    .join(' ');
  return (
    <svg
      width={W}
      height={H}
      viewBox={`0 0 ${W} ${H}`}
      style={{ display: 'block' }}
      aria-hidden="true"
    >
      <path
        d={path}
        fill="none"
        stroke={color}
        strokeWidth={1.2}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export default function FearGreedGauge({ data }: Props) {
  const id = useId();
  const color = labelColor(data.label);
  const points = data.history.map((h) => h.score);
  const asof = data.history.at(-1)?.date;
  const explanation = [
    asof && `기준일 ${asof}`,
    '직전 90거래일과 비교한 세 점수의 평균 · 매수 판단 미반영',
    `시장 국면 ${data.components.momentum.toFixed(1)} · 시장 폭 ${data.components.breadth.toFixed(1)} · 변동성 역순위 ${data.components.volatility.toFixed(1)}`,
    '하락장에서도 종목 흐름이 개선되거나 변동성이 줄면 점수가 오를 수 있습니다.',
  ].filter(Boolean).join('\n');
  return (
    <>
      <button popoverTarget={id} style={ts('caption')}>
        F&amp;G <strong style={{ color }}>{data.score}</strong>
        <span className="topnav-greed" style={{ color }}>{data.label}</span>
        <span aria-hidden="true">▾</span>
      </button>
      <div id={id} popover="auto" className="market-info">
        <strong>{data.label} · 90거래일 상대 심리 · 정보용</strong>
        <Sparkline points={points} color={color} />
        <p style={{ whiteSpace: 'pre-line' }}>{explanation}</p>
      </div>
    </>
  );
}
