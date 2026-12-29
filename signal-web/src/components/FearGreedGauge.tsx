'use client';

import { useId, useState, type PointerEvent } from 'react';
import type { FearGreedHistoryPoint, FearGreedLabel, FearGreedSnapshot } from '@/types/signal';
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

const LABEL_KO: Record<FearGreedLabel, string> = {
  'Extreme Fear': '극단적 공포',
  Fear: '공포',
  Neutral: '중립',
  Greed: '탐욕',
  'Extreme Greed': '극단적 탐욕',
};

const shortDate = (iso: string): string => iso.slice(5).replace('-', '/');

const CHART = { width: 336, height: 132, left: 24, right: 10, top: 8, bottom: 20 };

function TrendChart({ history }: { history: FearGreedHistoryPoint[] }) {
  const [hovered, setHovered] = useState<number | null>(null);
  const last = history.length - 1;
  const active = Math.min(hovered ?? last, last);
  const plotWidth = CHART.width - CHART.left - CHART.right;
  const plotHeight = CHART.height - CHART.top - CHART.bottom;
  const x = (i: number) => CHART.left + (last === 0 ? plotWidth : (i / last) * plotWidth);
  const y = (score: number) => CHART.top + (1 - score / 100) * plotHeight;
  const path = history
    .map((h, i) => `${i === 0 ? 'M' : 'L'}${x(i).toFixed(1)} ${y(h.score).toFixed(1)}`)
    .join(' ');
  const scores = history.map((h) => h.score);

  const onPointerMove = (event: PointerEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const px = ((event.clientX - box.left) / box.width) * CHART.width;
    setHovered(Math.max(0, Math.min(last, Math.round(((px - CHART.left) / plotWidth) * last))));
  };

  return (
    <>
      <p className="fng-readout">
        <strong>{history[active].score.toFixed(1)}</strong> {shortDate(history[active].date)}
      </p>
      <svg
        className="fng-chart"
        viewBox={`0 0 ${CHART.width} ${CHART.height}`}
        role="img"
        aria-label={`공포·탐욕 지수 추이 ${history[0].date}부터 ${history[last].date}까지, 최저 ${Math.min(...scores)}, 최고 ${Math.max(...scores)}, 최근 ${history[last].score}`}
        onPointerMove={onPointerMove}
        onPointerLeave={() => setHovered(null)}
      >
        {[0, 25, 50, 75, 100].map((tick) => (
          <g key={tick}>
            <line x1={CHART.left} x2={CHART.width - CHART.right} y1={y(tick)} y2={y(tick)} stroke="var(--hairline)" />
            <text x={CHART.left - 6} y={y(tick) + 3} textAnchor="end">{tick}</text>
          </g>
        ))}
        <text x={CHART.left} y={CHART.height - 4}>{shortDate(history[0].date)}</text>
        {last > 0 && (
          <text x={CHART.width - CHART.right} y={CHART.height - 4} textAnchor="end">{shortDate(history[last].date)}</text>
        )}
        {hovered !== null && (
          <line x1={x(active)} x2={x(active)} y1={CHART.top} y2={CHART.top + plotHeight} stroke="var(--muted-soft)" />
        )}
        <path d={path} fill="none" stroke="var(--accent)" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" />
        <circle cx={x(active)} cy={y(history[active].score)} r={4} fill="var(--accent)" stroke="#151515" strokeWidth={2} />
      </svg>
    </>
  );
}

export default function FearGreedGauge({ data }: Props) {
  const id = useId();
  const color = labelColor(data.label);
  const asof = data.history.at(-1)?.date;
  return (
    <>
      <button popoverTarget={id} style={ts('caption')}>
        공포·탐욕 지수 <strong style={{ color }}>{data.score}</strong>
        <span className="topnav-greed" style={{ color }}>{LABEL_KO[data.label]}</span>
        <span aria-hidden="true">▾</span>
      </button>
      <div id={id} popover="auto" className="market-info">
        {data.history.length > 0 && <TrendChart history={data.history} />}
        <table className="fng-table">
          <thead>
            <tr><th scope="col">지수</th><th scope="col">점수</th><th scope="col">구간</th><th scope="col">기준일</th></tr>
          </thead>
          <tbody>
            <tr>
              <th scope="row"><strong>SIG-BORA</strong></th>
              <td><strong>{data.score}</strong></td>
              <td>{LABEL_KO[data.label]}</td>
              <td>{asof && shortDate(asof)}</td>
            </tr>
            {data.peers?.map((peer) => (
              <tr key={peer.key}>
                <th scope="row"><a href={peer.url} target="_blank" rel="noopener noreferrer">{peer.name}</a></th>
                <td>{peer.score}</td>
                <td>{peer.label}</td>
                <td>{shortDate(peer.asof)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
