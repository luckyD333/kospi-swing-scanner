'use client';

import { useState, useEffect, useMemo, useCallback } from 'react';
import { useRouter } from 'next/navigation';
import type { MarketIndex, BreadthScore, AxesScore, FearGreedSnapshot, VKospiSnapshot, MarketPhaseSnapshot } from '@/types/signal';
import type { CardProps } from '@/lib/adapt';
import { ASSET_GROUPS, DEFAULT_ASSET_GROUP, filterCardsByAssetGroup, type AssetGroup } from '@/lib/asset-filter';
import MenuRow from '@/components/MenuRow';
import TopNav from './TopNav';
import FilterBar from './FilterBar';
import TickerCard from './TickerCard';
import Footer from './Footer';
import AboutOverlay from './AboutOverlay';

interface Props {
  cards: CardProps[];
  marketIndices: Record<string, MarketIndex>;
  generatedAtDisplay: string;
  targetDateDisplay?: string;
  marketPhase?: MarketPhaseSnapshot | null;
  marketBreadth?: Record<string, BreadthScore> | null;
  marketAxes?: Record<string, AxesScore> | null;
  fearGreed?: FearGreedSnapshot | null;
  vKospi?: VKospiSnapshot | null;
  scanFreshnessWarning?: boolean;
  generatedAt?: string;
}

export default function CatalogClient({ cards, marketIndices, generatedAtDisplay, targetDateDisplay, marketPhase, marketBreadth, marketAxes, fearGreed, vKospi, scanFreshnessWarning, generatedAt }: Props) {
  const router = useRouter();
  const [assetGroup, setAssetGroup] = useState<AssetGroup>(DEFAULT_ASSET_GROUP);
  const [strategy, setStrategy] = useState('ALL');
  const [timeframe, setTimeframe] = useState('ALL');
  const [sortBy, setSortBy] = useState('composite');
  const [coinFraction, setCoinFraction] = useState(0.4);
  const [aboutOpen, setAboutOpen] = useState(false);
  const onCloseAbout = useCallback(() => setAboutOpen(false), []);

  useEffect(() => {
    const id = setInterval(() => router.refresh(), 120_000);
    setCoinFraction(Math.random());
    return () => clearInterval(id);
  }, []);

  // 손절·만료 신호 제외 — 당일 재진입 기회 없음. strategies/timeframes 메뉴도 활성 카드 기준으로 계산해 0건 그룹 미노출.
  const activeCards = useMemo(
    () => cards.filter(c => c.signalStatus !== 'STOPPED_OUT' && c.signalStatus !== 'STALE'),
    [cards],
  );

  const assetCards = useMemo(
    () => filterCardsByAssetGroup(activeCards, assetGroup),
    [activeCards, assetGroup],
  );

  const strategies = useMemo(() => {
    const labels = new Set<string>();
    for (const c of assetCards) {
      if (c.strategyId !== 'all') labels.add(c.strategyLabel);
    }
    return ['ALL', ...Array.from(labels).sort()];
  }, [assetCards]);

  const timeframes = useMemo(() => {
    const tfs = new Set<string>();
    for (const c of assetCards) {
      if (c.strategyId !== 'all') tfs.add(c.timeframe);
    }
    return ['ALL', ...Array.from(tfs).sort()];
  }, [assetCards]);

  useEffect(() => {
    if (!strategies.includes(strategy)) setStrategy('ALL');
  }, [strategies, strategy]);
  useEffect(() => {
    if (!timeframes.includes(timeframe)) setTimeframe('ALL');
  }, [timeframes, timeframe]);

  const filtered = useMemo(() => {
    // 추천순: 가중 평균 (종합 50% + 기회 35% + 신호 15%).
    // 세 점수 모두 0~100 척도로 의미가 다르므로 가중치 명시 (단순 평균 X — 이중 가중 방지).
    // 일반 스캔(decisionScore/decisionRegretScore null) 시 signalStrength fallback.
    const compositeScore = (c: CardProps): number => {
      const decision = c.decisionScore ?? null;
      const regret   = c.decisionRegretScore ?? null;
      const signal   = c.signalStrength ?? null;
      if (decision != null && regret != null && signal != null) {
        return decision * 0.50 + regret * 0.35 + signal * 0.15;
      }
      return signal ?? -Infinity;
    };

    const sortFn = (a: CardProps, b: CardProps) => {
      if (sortBy === 'composite') return compositeScore(b) - compositeScore(a);
      if (sortBy === 'signal') {
        const as = a.signalStrength ?? -Infinity;
        const bs = b.signalStrength ?? -Infinity;
        if (as !== bs) return bs - as;
        return (b.decisionScore ?? -Infinity) - (a.decisionScore ?? -Infinity);
      }
      if (sortBy === 'decision') {
        return (b.decisionScore ?? -Infinity) - (a.decisionScore ?? -Infinity);
      }
      if (sortBy === 'opportunity') {
        return (b.decisionRegretScore ?? -Infinity) - (a.decisionRegretScore ?? -Infinity);
      }
      if (sortBy === 'price') return a.entry - b.entry;
      return 0;
    };

    if (strategy === 'ALL') {
      // ticker별 그룹화 — 대표 카드(최고 rank)에 모든 전략+TF 태그 병합
      const rawCards = assetCards.filter(c => c.strategyId !== 'all');
      const grouped = new Map<string, CardProps[]>();
      for (const c of rawCards) {
        const arr = grouped.get(c.ticker) ?? [];
        arr.push(c);
        grouped.set(c.ticker, arr);
      }
      return Array.from(grouped.values())
        .filter(group => timeframe === 'ALL' || group.some(c => c.timeframe === timeframe))
        .map(group => {
          const rep = group.reduce((best, c) => {
            const br = best.rank ?? Infinity;
            const cr = c.rank ?? Infinity;
            if (cr < br) return c;
            if (cr === br) return (c.signalStrength ?? -Infinity) > (best.signalStrength ?? -Infinity) ? c : best;
            return best;
          });
          const tagSet = new Set<string>();
          const allStrategyTags: Array<{ label: string; timeframe: string }> = [];
          for (const c of group) {
            const key = `${c.strategyLabel}|${c.timeframe}`;
            if (!tagSet.has(key)) {
              tagSet.add(key);
              allStrategyTags.push({ label: c.strategyLabel, timeframe: c.timeframe });
            }
          }
          return { ...rep, allStrategyTags };
        })
        .sort(sortFn);
    }
    return assetCards
      .filter(c => c.strategyId !== 'all' && c.strategyLabel === strategy)
      .filter(c => timeframe === 'ALL' || c.timeframe === timeframe)
      .sort(sortFn);
  }, [assetCards, strategy, timeframe, sortBy]);

  // Hide stale/expired signals: plan_expired 또는 price_drift >= target
  const isHidden = (card: CardProps): boolean => {
    const fr = card.signalFreshness;
    if (!fr) return false;
    if (fr.plan_expired) return true;
    const drift = fr.price_drift_pct;
    const target = card.reward1Pct;
    if (drift != null && target != null && drift >= target) return true;
    return false;
  };

  const visible = filtered.filter(c => !isHidden(c));
  const hidden = filtered.filter(isHidden);

  const navigate = useCallback(
    (ticker: string) => router.push(`/signals/${ticker}`),
    [router]
  );

  if (scanFreshnessWarning === true) {
    return (
      <div style={{ background: 'var(--canvas)', minHeight: '100vh', display: 'flex', flexDirection: 'column' }}>
        <TopNav
          scanFreshnessWarning={scanFreshnessWarning}
          marketIndices={marketIndices}
          generatedAtDisplay={generatedAtDisplay}
          targetDateDisplay={targetDateDisplay}
          marketPhase={marketPhase}
          marketBreadth={marketBreadth}
          marketAxes={marketAxes}
          fearGreed={fearGreed}
          vKospi={vKospi}
          onHome={() => router.push('/')}
          onOpenAbout={() => setAboutOpen(true)}
        />
        <MenuRow />

        <div style={{ flex: 1, display: 'flex', flexDirection: 'column', justifyContent: 'center', alignItems: 'center', padding: '40px 20px', textAlign: 'center' }}>
          <h1 style={{ fontSize: '32px', fontWeight: '600', marginBottom: '20px', color: 'var(--ink)' }}>
            데이터 갱신 중
          </h1>
          <p style={{ fontSize: '16px', color: 'var(--body)', marginBottom: '30px', maxWidth: '500px', lineHeight: '1.6' }}>
            가장 최근 스캔이 지연되어 신호를 표시할 수 없습니다. 신호 데이터의 정확성을 위해 갱신 후 다시 시도해주세요.
          </p>
          {generatedAt && (
            <p style={{ fontSize: '14px', color: 'var(--muted)', marginBottom: '30px' }}>
              마지막 스캔: {generatedAt}
            </p>
          )}
          <button
            onClick={() => router.refresh()}
            style={{
              padding: '10px 24px',
              fontSize: '14px',
              fontWeight: '500',
              backgroundColor: 'var(--accent)',
              color: 'var(--ink)',
              border: 'none',
              borderRadius: 'var(--radius-sm)',
              cursor: 'pointer',
            }}
          >
            새로고침
          </button>
        </div>

        <Footer />
        <AboutOverlay open={aboutOpen} onClose={onCloseAbout} />
      </div>
    );
  }

  return (
    <div style={{ background: 'var(--canvas)', minHeight: '100vh' }}>
      <TopNav
        marketIndices={marketIndices}
        generatedAtDisplay={generatedAtDisplay}
        targetDateDisplay={targetDateDisplay}
        marketPhase={marketPhase}
        marketBreadth={marketBreadth}
        marketAxes={marketAxes}
        fearGreed={fearGreed}
        vKospi={vKospi}
        onHome={() => router.push('/')}
        onOpenAbout={() => setAboutOpen(true)}
      />

      <FilterBar
        assetGroups={ASSET_GROUPS}
        strategies={strategies}
        timeframes={timeframes}
        activeAssetGroup={assetGroup}
        activeStrategy={strategy}
        activeTimeframe={timeframe}
        sortBy={sortBy}
        onAssetGroup={setAssetGroup}
        onStrategy={setStrategy}
        onTimeframe={setTimeframe}
        onSort={setSortBy}
      />

      {activeCards.length > 0 && visible.length === 0 && (
        <div role="status" style={{ padding: 32, textAlign: 'center' }}>
          <p>{hidden.length ? '현재 표시할 수 있는 신호가 없습니다' : '조건에 맞는 신호가 없습니다'}</p>
          <button style={{ marginTop: 12, color: 'var(--link)' }} onClick={() => {
            setAssetGroup('ALL');
            setStrategy('ALL');
            setTimeframe('ALL');
          }}>필터 초기화</button>
        </div>
      )}

      {/* 투명성 라벨 */}
      {hidden.length > 0 && (
        <div style={{
          padding: '12px 20px',
          fontSize: '12px',
          color: 'var(--muted)',
          background: 'var(--canvas)',
          borderTop: '1px solid var(--hairline)',
        }}>
          신호 {filtered.length}개 중 {visible.length}개 표시 ({hidden.length}개는 만료되거나 진입 시점 지남)
        </div>
      )}

      {/* 카드 그리드 */}
      <div style={{
        display: 'grid',
        gridTemplateColumns: 'repeat(auto-fill, minmax(max(260px, 19%), 1fr))',
        gap: '0',
        background: 'var(--canvas)',
        borderTop: '1px solid var(--hairline)',
        borderLeft: '1px solid var(--hairline)',
      }}>
        {(() => {
          const coinIndex = Math.floor(coinFraction * (visible.length + 1));

          const coinCell = (
            <div key="__coin__" style={{
              background: 'var(--canvas)',
              borderRight: '1px solid var(--hairline)',
              borderBottom: '1px solid var(--hairline)',
              position: 'relative',
              minHeight: '320px',
              overflow: 'hidden',
            }}>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={`https://picsum.photos/600/800?random=${Math.floor(coinFraction * 1000)}`}
                alt=""
                style={{ width: '100%', height: '100%', objectFit: 'cover', opacity: 0.85, position: 'absolute', top: 0, left: 0 }}
              />
            </div>
          );

          const cardCells = visible.map((card, i) => (
            <div key={`${card.ticker}-${card.strategyId}`} style={{
              background: 'var(--canvas)',
              borderRight: '1px solid var(--hairline)',
              borderBottom: '1px solid var(--hairline)',
            }}>
              <TickerCard
                card={card}
                onNavigate={navigate}
                index={i}
              />
            </div>
          ));

          if (visible.length < 13) return cardCells;
          return [
            ...cardCells.slice(0, coinIndex),
            coinCell,
            ...cardCells.slice(coinIndex),
          ];
        })()}
      </div>

      <div style={{ height: '30px' }} />
      <Footer />
      <AboutOverlay open={aboutOpen} onClose={onCloseAbout} />
    </div>
  );
}
