'use client';

import { useState } from 'react';
import type { MarketIndex, BreadthScore, AxesScore, FearGreedSnapshot, VKospiSnapshot, MarketPhaseSnapshot } from '@/types/signal';
import { ts } from '@/lib/typography';
import FearGreedGauge from './FearGreedGauge';
import MarketPhaseIndicator from './MarketPhaseIndicator';
import VKospiIndicator from './VKospiIndicator';

interface Props {
  marketIndices?: Record<string, MarketIndex>;
  generatedAtDisplay?: string;
  targetDateDisplay?: string;
  marketPhase?: MarketPhaseSnapshot | null;
  marketBreadth?: Record<string, BreadthScore> | null;
  marketAxes?: Record<string, AxesScore> | null;
  fearGreed?: FearGreedSnapshot | null;
  vKospi?: VKospiSnapshot | null;
  onHome?: () => void;
  onOpenAbout?: () => void;
}

function AboutBtn({ onOpen }: { onOpen: () => void }) {
  const [hov, setHov] = useState(false);
  return (
    <button
      onClick={onOpen}
      onMouseEnter={() => setHov(true)}
      onMouseLeave={() => setHov(false)}
      style={{
        ...ts('caption-sm', hov ? 'var(--body)' : 'var(--muted)'),
        background: 'none',
        border: 'none',
        cursor: 'pointer',
        display: 'flex',
        alignItems: 'center',
        gap: '6px',
        padding: '0 0 0 10px',
        marginLeft: '10px',
        borderLeft: '1px solid var(--hairline)',
        height: '100%',
        transition: 'color 150ms',
        flexShrink: 0,
      }}
      aria-label="서비스 안내 열기"
    >
      <span style={{
        display: 'inline-flex',
        alignItems: 'center',
        justifyContent: 'center',
        width: '16px',
        height: '16px',
        border: `1px solid ${hov ? 'var(--body)' : 'var(--muted)'}`,
        borderRadius: 'var(--radius-circle)',
        fontSize: '10px',
        lineHeight: 1,
        transition: 'border-color 150ms',
        flexShrink: 0,
      }}>?</span>
      <span className="topnav-guide" style={{ letterSpacing: '0.08em' }}>ABOUT / 가이드</span>
    </button>
  );
}

// 변동성 축 배지 — LOW/MID 는 노이즈 방지를 위해 비표시
const VOL_BADGE: Record<string, { label: string; color: string } | undefined> = {
  HIGH: { label: '변동성 높음', color: 'var(--warning)' },
  CRISIS: { label: '이벤트 장세 — 갭 리스크 주의', color: 'var(--loss)' },
};

export default function TopNav({ marketIndices = {}, generatedAtDisplay, targetDateDisplay, marketPhase, marketBreadth, marketAxes, fearGreed, vKospi, onHome, onOpenAbout }: Props) {
  const entries = Object.entries(marketIndices).filter(([key]) => key.toLowerCase() !== 'kr_treasury_3y');
  const volBadge = VOL_BADGE[marketAxes?.['1d']?.volatility_regime ?? ''];

  return (
    <nav className="topnav">
      <a href="/" onClick={onHome ? (event) => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        onHome();
      } : undefined} style={{ ...ts('wordmark'), textDecoration: 'none', padding: '15px 0' }}>
        SIG-BORA
      </a>
      <a href="/judge" style={{
        ...ts('nav-link', 'var(--link)'), textDecoration: 'none',
        marginLeft: '10px', paddingLeft: '10px',
        borderLeft: '1px solid var(--hairline)',
      }}>최종 추천</a>
      <div className="topnav-strip">
        {marketPhase && <MarketPhaseIndicator data={marketPhase} />}
        {fearGreed && <FearGreedGauge data={fearGreed} />}
        {entries.map(([key, item]) => (
          <span key={key}>
            <span style={ts('caption-sm', 'var(--muted)')}>{item.label}</span>
            <span style={ts('caption', 'var(--body-strong)')}>{item.value_display}</span>
            <span style={ts('caption-sm',
              item.direction === 'up' ? 'var(--gain)' : item.direction === 'down' ? 'var(--loss)' : 'var(--flat)',
            )}>{item.change_display}</span>
          </span>
        ))}
        {vKospi && <VKospiIndicator data={vKospi} />}
        {volBadge && <span style={ts('caption-sm', volBadge.color)}>{volBadge.label}</span>}
        {generatedAtDisplay && <span style={{ ...ts('caption-sm', 'var(--warning)'), marginLeft: 'auto' }}>
          갱신 {generatedAtDisplay}
        </span>}
      </div>
      {onOpenAbout && <AboutBtn onOpen={onOpenAbout} />}
    </nav>
  );
}
