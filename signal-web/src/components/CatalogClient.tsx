'use client';

import { useState, useEffect, useMemo, useCallback } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import type { MarketIndex, BreadthScore, AxesScore, FearGreedSnapshot, VKospiSnapshot, MarketPhaseSnapshot } from '@/types/signal';
import type { CardProps } from '@/lib/adapt';
import { ASSET_GROUPS, DEFAULT_ASSET_GROUP, filterCardsByAssetGroup, type AssetGroup } from '@/lib/asset-filter';
import { activeSignalCards, groupSignalCards, isHidden } from '@/lib/catalog';
import { mergeCards, type GridCard, type homeMuse, type homeScreen } from '@/lib/home-grid';
import { formatKST, isStale, timestamp } from '@/lib/judge';
import { isBatchStale } from '@/lib/judge-screen';
import TopNav from './TopNav';
import FilterBar from './FilterBar';
import TickerCard from './TickerCard';
import Footer from './Footer';
import AboutOverlay from './AboutOverlay';

interface Props {
  signalsFailed?: boolean;
  muse?: ReturnType<typeof homeMuse>;
  screen?: ReturnType<typeof homeScreen>;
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

export default function CatalogClient({ signalsFailed, muse, screen, cards, marketIndices, generatedAtDisplay, targetDateDisplay, marketPhase, marketBreadth, marketAxes, fearGreed, vKospi, scanFreshnessWarning, generatedAt }: Props) {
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
  const unavailable = signalsFailed || scanFreshnessWarning;
  const activeCards = useMemo(
    () => unavailable ? [] : activeSignalCards(cards),
    [cards, unavailable],
  );

  const assetCards = useMemo(
    () => filterCardsByAssetGroup(activeCards, assetGroup),
    [activeCards, assetGroup],
  );

  const strategies = useMemo(() => {
    const labels = new Set<string>();
    for (const c of assetCards) {
      labels.add(c.strategyLabel);
    }
    return ['ALL', ...Array.from(labels).sort()];
  }, [assetCards]);

  const timeframes = useMemo(() => {
    const tfs = new Set<string>();
    for (const c of assetCards) {
      tfs.add(c.timeframe);
    }
    return ['ALL', ...Array.from(tfs).sort()];
  }, [assetCards]);

  useEffect(() => {
    if (!strategies.includes(strategy)) setStrategy('ALL');
  }, [strategies, strategy]);
  useEffect(() => {
    if (!timeframes.includes(timeframe)) setTimeframe('ALL');
  }, [timeframes, timeframe]);

  const all = assetGroup === 'ALL' && strategy === 'ALL' && timeframe === 'ALL';
  const { visible, hidden, signalCount } = useMemo(() => {
    // 추천순: 가중 평균 (종합 50% + 기회 35% + 신호 15%).
    // 세 점수 모두 0~100 척도로 의미가 다르므로 가중치 명시 (단순 평균 X — 이중 가중 방지).
    // 일반 스캔(decisionScore/decisionRegretScore null) 시 signalStrength fallback.
    const compositeScore = (c: GridCard): number => {
      const decision = c.decisionScore ?? null;
      const regret   = c.decisionRegretScore ?? null;
      const signal   = c.signalStrength ?? null;
      if (decision != null && regret != null && signal != null) {
        return decision * 0.50 + regret * 0.35 + signal * 0.15;
      }
      return signal ?? -Infinity;
    };

    // 지표가 없는 카드는 뒤에서 원래 순서(AI 순위, 스크리너 점수)를 유지한다.
    const compare = (a: number, b: number) => a === b ? 0 : a - b;
    const sortFn = (a: GridCard, b: GridCard) => {
      if (sortBy === 'composite') return compare(compositeScore(b), compositeScore(a));
      if (sortBy === 'signal') {
        const as = a.signalStrength ?? -Infinity;
        const bs = b.signalStrength ?? -Infinity;
        if (as !== bs) return bs - as;
        return compare(b.decisionScore ?? -Infinity, a.decisionScore ?? -Infinity);
      }
      if (sortBy === 'decision') {
        return compare(b.decisionScore ?? -Infinity, a.decisionScore ?? -Infinity);
      }
      if (sortBy === 'opportunity') {
        return compare(b.decisionRegretScore ?? -Infinity, a.decisionRegretScore ?? -Infinity);
      }
      if (sortBy === 'price') return compare(a.entry ?? Infinity, b.entry ?? Infinity);
      return 0;
    };

    const selected = strategy === 'ALL' ? assetCards : assetCards.filter(c => c.strategyLabel === strategy);
    const signals = groupSignalCards(selected, timeframe);
    const visible = mergeCards(signals.filter(c => !isHidden(c)), muse, screen, all);
    return { visible: visible.sort(sortFn), hidden: signals.filter(isHidden), signalCount: signals.length };
  }, [assetCards, all, strategy, timeframe, sortBy, muse, screen]);

  const hasExtras = Boolean(muse?.picks.length || screen?.stocks.length);
  const now = Date.now();

  return (
    <div style={{ background: 'var(--canvas)', minHeight: '100vh' }}>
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

      {unavailable && (
        <div style={{ display: 'flex', flexDirection: 'column', justifyContent: 'center', alignItems: 'center', padding: '40px 20px', textAlign: 'center' }}>
          <h1 style={{ fontSize: '32px', fontWeight: '600', marginBottom: '20px', color: 'var(--ink)' }}>
            {signalsFailed ? '전략 신호를 불러오지 못했습니다' : '데이터 갱신 중'}
          </h1>
          {!signalsFailed && <p style={{ fontSize: '16px', color: 'var(--body)', marginBottom: '30px', maxWidth: '500px', lineHeight: '1.6' }}>
            가장 최근 스캔이 지연되어 신호를 표시할 수 없습니다. 신호 데이터의 정확성을 위해 갱신 후 다시 시도해주세요.
          </p>}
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

      )}
      <div style={{ color: 'var(--muted)', fontSize: 12, paddingInline: 20 }}>
        {muse === null && <p>AI 추천을 불러오지 못했습니다</p>}
        {screen === null && <p>스크리너를 불러오지 못했습니다</p>}
        {screen?.status === 'empty' && <p>아직 배치가 실행되지 않았습니다</p>}
        {[
          { label: 'AI 추천', at: muse?.generated_at, stale: muse?.generated_at && isStale(muse.generated_at, now) },
          { label: '스크리너', at: screen?.generated_at, stale: screen?.generated_at && isBatchStale(timestamp(screen.generated_at), now) },
        ].map(({ label, at, stale }) => at && (
          <p key={label} role={stale ? 'alert' : undefined}>
            {label} 기준 {formatKST(at)}{stale && ' · 오래된 데이터'}
          </p>
        ))}
      </div>
      {!unavailable && activeCards.length === 0 && !hasExtras ? (
        <div role="status" style={{ padding: 32, textAlign: 'center' }}>
          <p>현재 전략 신호가 없습니다</p>
          <p style={{ margin: '8px 0 12px', color: 'var(--muted)' }}>
            전략 조건을 충족한 종목이 없습니다.
          </p>
          <Link href="/candidates" style={{ color: 'var(--link)' }}>후보 탭으로 이동</Link>
        </div>
      ) : visible.length === 0 && (!unavailable || hasExtras) && (
        <div role="status" style={{ padding: 32, textAlign: 'center' }}>
          <p>{hidden.length ? '현재 표시할 수 있는 신호가 없습니다' : '조건에 맞는 신호가 없습니다'}</p>
          {all ? <Link href="/candidates" style={{ color: 'var(--link)' }}>후보 탭으로 이동</Link> : (
          <button style={{ marginTop: 12, color: 'var(--link)' }} onClick={() => {
            setAssetGroup('ALL');
            setStrategy('ALL');
            setTimeframe('ALL');
          }}>필터 초기화</button>
          )}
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
          신호 {signalCount}개 중 {signalCount - hidden.length}개 표시 ({hidden.length}개는 만료되거나 진입 시점 지남)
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
                onNavigate={ticker => router.push(card.destination ?? `/signals/${ticker}`)}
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
