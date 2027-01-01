'use client';

import { useState, useMemo, useCallback, useEffect, useRef } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import type { MarketIndex, BreadthScore, AxesScore, FearGreedSnapshot, VKospiSnapshot, MarketPhaseSnapshot } from '@/types/signal';
import type { CardProps } from '@/lib/adapt';
import { assetGroupOf, DEFAULT_ASSET_GROUP, filterCardsByAssetGroup, type AssetGroup } from '@/lib/asset-filter';
import { activeSignalCards, groupSignalCards, isHidden } from '@/lib/catalog';
import { cardsForSource, compareCards, mergeCards, sortableKeys, type GridCard, type homeMuse, type homeScreen, type Source, type SortKey } from '@/lib/home-grid';
import { fetchCatalog } from '@/lib/api';
import { formatKST, isStale, timestamp } from '@/lib/judge';
import { isBatchStale } from '@/lib/judge-screen';
import { isPassed, llmNotice } from '@/lib/llm-judgments';
import type { LlmSummaries } from '@/types/llm-judgment';
import JudgeRefresh from './JudgeRefresh';
import TopNav from './TopNav';
import MenuRow from './MenuRow';
import FilterBar, { type SourceFilter } from './FilterBar';
import TickerCard from './TickerCard';
import Footer from './Footer';
import AboutOverlay from './LazyAboutOverlay';
import styles from './Catalog.module.css';

interface Props {
  signalsFailed?: boolean;
  muse?: ReturnType<typeof homeMuse>;
  screen?: ReturnType<typeof homeScreen>;
  // 조회에 실패하면 null
  llm?: LlmSummaries | null;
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
  // 서버 카탈로그가 정한 기본 목록·순서. 없으면 기존 계산으로 표시한다.
  initialOrder?: Array<{ ticker: string; source: string }> | null;
}

export default function CatalogClient({ signalsFailed, muse, screen, llm, cards, marketIndices, targetDateDisplay, marketPhase, marketBreadth, marketAxes, fearGreed, vKospi, scanFreshnessWarning, generatedAt, initialOrder }: Props) {
  const router = useRouter();
  const [source, setSource] = useState<SourceFilter>('ALL');
  const [assetGroup, setAssetGroup] = useState<AssetGroup>(DEFAULT_ASSET_GROUP);
  const [sortBy, setSortBy] = useState<SortKey>('composite');
  const [passedOnly, setPassedOnly] = useState(false);
  const [aboutOpen, setAboutOpen] = useState(false);
  const onCloseAbout = useCallback(() => setAboutOpen(false), []);

  // 손절·만료 신호 제외 — 당일 재진입 기회 없음.
  const unavailable = signalsFailed || scanFreshnessWarning;
  const signals = useMemo(
    () => unavailable ? [] : groupSignalCards(activeSignalCards(cards)),
    [cards, unavailable],
  );
  // 목표가 도달은 해당 전략에만 적용하고 다른 출처의 선정은 유지한다.
  const everything = useMemo(
    () => mergeCards(signals.filter(c => !isHidden(c)), muse, screen, llm),
    [signals, muse, screen, llm],
  );
  const merged = useMemo(
    () => passedOnly ? everything.filter(c => isPassed(c.llm)) : everything,
    [everything, passedOnly],
  );
  // 다른 필터를 적용한 뒤에도 결과가 남는 선택지만 고를 수 있게 한다.
  const availableSources = useMemo(
    () => new Set(filterCardsByAssetGroup(merged, assetGroup).flatMap(c => c.sources ?? [])),
    [merged, assetGroup],
  );
  const sourced = useMemo(() => cardsForSource(merged, source), [merged, source]);
  const availableAssets = useMemo(() => new Set(sourced.map(assetGroupOf)), [sourced]);
  const filtered = useMemo(() => filterCardsByAssetGroup(sourced, assetGroup), [sourced, assetGroup]);
  const availableSorts = useMemo(() => sortableKeys(filtered), [filtered]);
  const activeSort = availableSorts.has(sortBy) ? sortBy : 'composite';
  const clientVisible = useMemo(() => [...filtered].sort(compareCards(activeSort)), [filtered, activeSort]);

  // 필터·정렬은 서버 카탈로그 API가 수행한다. 요청이 실패하면 기존 계산 결과를 유지한다.
  const orderKey = [source, assetGroup, passedOnly, activeSort].join('|');
  const defaultKey = useRef(orderKey).current;
  const [serverOrder, setServerOrder] = useState<{
    key: string; items: Array<{ ticker: string; source: string }>;
  } | null>(() => initialOrder ? { key: defaultKey, items: initialOrder } : null);
  useEffect(() => {
    if (orderKey === defaultKey && initialOrder) return;
    let cancelled = false;
    fetchCatalog({ source, asset: assetGroup, aiPass: passedOnly, sort: activeSort }).then(data => {
      if (!cancelled && data) {
        setServerOrder({
          key: orderKey,
          items: data.items.map(item => ({ ticker: item.ticker, source: item.source })),
        });
      }
    });
    return () => { cancelled = true; };
  }, [orderKey, source, assetGroup, passedOnly, activeSort, defaultKey, initialOrder]);
  const visible = useMemo(() => {
    if (!serverOrder || serverOrder.key !== orderKey) return clientVisible;
    const byTicker = new Map(everything.map(card => [card.ticker.toUpperCase(), card]));
    const ordered: GridCard[] = [];
    for (const item of serverOrder.items) {
      const card = byTicker.get(item.ticker.toUpperCase());
      if (!card) continue;
      const view = card.views?.find(v => v.source === (item.source as Source));
      ordered.push(view ?? card);
    }
    return ordered;
  }, [serverOrder, orderKey, everything, clientVisible]);

  // 만료 안내는 전략 신호가 목록에 포함될 때만 센다. 통과 종목만 볼 때는 빠진 이유가 만료가 아닐 수 있어 세지 않는다.
  const countedSignals = !passedOnly && (source === 'ALL' || source === '전략 신호')
    ? filterCardsByAssetGroup(signals, assetGroup) : [];
  const hiddenCount = countedSignals.filter(isHidden).length;

  const all = source === 'ALL' && assetGroup === 'ALL' && !passedOnly;
  const hasExtras = Boolean(muse?.picks.length || screen?.stocks.length);
  const now = Date.now();
  const alerts: string[] = [];
  if (muse === null) alerts.push('AI 분석을 불러오지 못했습니다');
  if (screen === null) alerts.push('기술 분석을 불러오지 못했습니다');
  if (llm === null) alerts.push('AI 판정을 불러오지 못했습니다');
  if (screen?.status === 'empty') alerts.push('기술 분석 · 아직 배치가 실행되지 않았습니다');
  if (muse?.generated_at && isStale(muse.generated_at, now)) {
    alerts.push(`AI 분석 · 오래된 데이터 · 마지막 갱신 ${formatKST(muse.generated_at)}`);
  }
  if (screen?.generated_at && isBatchStale(timestamp(screen.generated_at), now)) {
    alerts.push(`기술 분석 · 오래된 데이터 · 마지막 갱신 ${formatKST(screen.generated_at)}`);
  }

  return (
    <div className="page-with-footer">
      <JudgeRefresh />
      <MenuRow />
      <TopNav
        scanFreshnessWarning={scanFreshnessWarning}
        marketIndices={marketIndices}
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
        source={source}
        assetGroup={assetGroup}
        sortBy={activeSort}
        availableSources={availableSources}
        availableAssets={availableAssets}
        availableSorts={availableSorts}
        onSource={setSource}
        onAssetGroup={setAssetGroup}
        onSort={setSortBy}
        passedOnly={passedOnly}
        passedAvailable={everything.some(c => isPassed(c.llm))}
        onPassedOnly={setPassedOnly}
      />

      {unavailable && (
        <div className={styles.notice}>
          <h1>{signalsFailed ? '전략 신호를 불러오지 못했습니다' : '데이터 갱신 중'}</h1>
          {!signalsFailed && <p>
            가장 최근 스캔이 지연되어 신호를 표시할 수 없습니다. 신호 데이터의 정확성을 위해 갱신 후 다시 시도해주세요.
          </p>}
          {generatedAt && <p>마지막 스캔 {formatKST(generatedAt)}</p>}
          <button onClick={() => router.refresh()}>새로고침</button>
        </div>
      )}
      {alerts.length > 0 && (
        <div role="alert" className={styles.alerts}>
          {alerts.map(text => <p key={text}>{text}</p>)}
        </div>
      )}
      {!unavailable && signals.length === 0 && !hasExtras ? (
        <div role="status" className={styles.notice}>
          <p>현재 전략 신호가 없습니다</p>
          <p>전략 조건을 충족한 종목이 없습니다.</p>
          <Link href="/candidates">신호 대기 종목 보기</Link>
        </div>
      ) : visible.length === 0 && (!unavailable || hasExtras) && (
        <div role="status" className={styles.notice}>
          <p>{hiddenCount ? '현재 표시할 수 있는 신호가 없습니다' : '조건에 맞는 신호가 없습니다'}</p>
          {all ? <Link href="/candidates">신호 대기 종목 보기</Link> : (
            <button onClick={() => {
              setSource('ALL');
              setAssetGroup('ALL');
              setPassedOnly(false);
            }}>필터 초기화</button>
          )}
        </div>
      )}

      {/* 투명성 라벨 */}
      {hiddenCount > 0 && (
        <p className={styles.hidden}>
          신호 {countedSignals.length}개 중 {countedSignals.length - hiddenCount}개 표시 ({hiddenCount}개는 만료되거나 진입 시점 지남)
        </p>
      )}

      {visible.length > 0 && <p className={styles.hidden}>{llmNotice}</p>}
      <div className="card-grid">
        {visible.map((card, i) => <TickerCard key={card.ticker} card={card} index={i} />)}
      </div>

      <Footer />
      <AboutOverlay open={aboutOpen} onClose={onCloseAbout} />
    </div>
  );
}
