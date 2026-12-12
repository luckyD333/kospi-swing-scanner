'use client';

import { useState } from 'react';
import type { MarketIndex, BreadthScore, AxesScore, FearGreedSnapshot, VKospiSnapshot, MarketPhaseSnapshot } from '@/types/signal';
import { ts } from '@/lib/typography';
import FearGreedGauge from './FearGreedGauge';
import MarketPhaseIndicator from './MarketPhaseIndicator';
import VKospiIndicator from './VKospiIndicator';

interface Props {
  marketIndices: Record<string, MarketIndex>;
  generatedAtDisplay: string;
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
        padding: '0 0 0 20px',
        marginLeft: '20px',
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
      <span style={{ letterSpacing: '0.08em' }}>ABOUT / 가이드</span>
    </button>
  );
}

// 변동성 축 배지 — LOW/MID 는 노이즈 방지를 위해 비표시
const VOL_BADGE: Record<string, { label: string; color: string } | undefined> = {
  HIGH: { label: '변동성 높음', color: 'var(--warning)' },
  CRISIS: { label: '이벤트 장세 — 갭 리스크 주의', color: 'var(--loss)' },
};

export default function TopNav({ marketIndices, generatedAtDisplay, targetDateDisplay, marketPhase, marketBreadth, marketAxes, fearGreed, vKospi, onHome, onOpenAbout }: Props) {
  const entries = Object.entries(marketIndices);
  const volBadge = VOL_BADGE[marketAxes?.['1d']?.volatility_regime ?? ''];
  const hasSentiment = fearGreed != null || vKospi != null || volBadge != null;

  // 가격 지표 아이템 — borderless=true 이면 구분선·패딩 없이 gap만 사용 (서브열용).
  // 1440px 폭에서 6개가 한 줄에 들어가도록 간격을 12px 로 둔다 (globals.css 의 1439px 기준과 짝)
  function MarketItems({ borderless }: { borderless?: boolean }) {
    const itemStyle = (showBorder: boolean): React.CSSProperties => borderless || !showBorder ? {} : {
      paddingRight: '12px',
      marginRight: '12px',
      borderRight: '1px solid var(--hairline)',
    };

    return (
      <>
        {entries.map(([key, item], i) => {
          const showBorder = i < entries.length - 1;
          return (
            <div key={key} style={{
              display: 'flex',
              alignItems: 'center',
              gap: '8px',
              flexShrink: 0,
              ...itemStyle(showBorder),
            }}>
              <span style={ts('caption-sm', 'var(--muted)')}>
                {item.label}
              </span>
              <span style={{
                ...ts('caption', 'var(--body-strong)'),
                letterSpacing: '0.5px',
              }}>
                {item.value_display}
              </span>
              <span style={ts(
                'caption-sm',
                item.direction === 'up' ? 'var(--gain)' : item.direction === 'down' ? 'var(--loss)' : 'var(--flat)',
              )}>
                {item.change_display}
              </span>
            </div>
          );
        })}

      </>
    );
  }

  return (
    <>
      <nav className="topnav" style={{
        position: 'sticky', top: 0, zIndex: 100,
        background: 'rgba(0,0,0,0.95)',
        backdropFilter: 'blur(8px)',
        borderBottom: '1px solid var(--hairline)',
      }}>
        {/* 워드마크 + 시장현황(데스크탑) + generated_at — 44px 행 */}
        <div
          className="topnav-main-row"
          style={{
            height: '44px',
            display: 'flex', alignItems: 'center',
            gap: '0',
            overflow: 'hidden',
          }}
        >
          {/* SIGNAL 워드마크 */}
          <button
            onClick={onHome}
            style={{
              ...ts('wordmark'),
              background: 'none', border: 'none',
              cursor: 'pointer',
              flexShrink: 0,
              paddingRight: '24px',
              marginRight: '24px',
              borderRight: '1px solid var(--hairline)',
              height: '100%',
              display: 'flex', alignItems: 'center',
            }}
          >
            SIG-BORA
          </button>

          {/* 시장 현황 — 데스크탑에서만 인라인 노출 */}
          <div className="topnav-market-inline">
            <MarketItems />
          </div>

          {/* 업데이트 시각 */}
          <span style={{
            ...ts('caption-sm', 'var(--warning)'),
            flexShrink: 0,
            whiteSpace: 'nowrap',
            paddingLeft: '12px',
            borderLeft: '1px solid var(--hairline)',
          }}>
            갱신 {generatedAtDisplay}
          </span>

          {/* ABOUT / 가이드 버튼 */}
          {onOpenAbout && <AboutBtn onOpen={onOpenAbout} />}
        </div>

        {/* 모바일 서브열 — 639px 이하에서만 노출 */}
        <div className="topnav-market-sub">
          <MarketItems borderless />
        </div>
      </nav>

      {/* KOSPI 장세와 시장 심리 지표 — 가격 지표 줄 아래 별도 줄. 스크롤하면 함께 올라가도록 sticky 바깥에 둔다 */}
      {(marketPhase || hasSentiment) && (
        <section className="topnav-phase" aria-label="KOSPI 장세와 시장 심리">
          {marketPhase && <MarketPhaseIndicator data={marketPhase} showBorder={hasSentiment} />}
          {fearGreed && <FearGreedGauge data={fearGreed} showBorder={vKospi != null} />}
          {vKospi && <VKospiIndicator data={vKospi} />}
          {volBadge && (
            <span style={{
              ...ts('caption-sm', volBadge.color),
              flexShrink: 0,
              whiteSpace: 'nowrap',
              padding: '2px 8px',
              border: `1px solid ${volBadge.color}`,
              borderRadius: 'var(--radius-sm)',
              letterSpacing: '0.05em',
            }}>
              {volBadge.label}
            </span>
          )}
        </section>
      )}
    </>
  );
}
