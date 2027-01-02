'use client';

import { useState, useEffect, useCallback } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import type { DetailProps } from '@/lib/adapt';
import type { MarketIndex, BreadthScore, AxesScore, FearGreedSnapshot, VKospiSnapshot, MarketPhaseSnapshot } from '@/types/signal';
import { tradingViewUrl } from '@/lib/external-links';
import TopNav from './TopNav';
import PriceDisplay from './PriceDisplay';
import { type Sections, useAnalysis } from './DeepAnalysis';
import { formatChange, formatKST, formatPrice } from '@/lib/judge';
import { directionOf } from '@/lib/home-grid';
import { anchors } from './DetailSection';
import UnifiedDetail, { type UnifiedDetailProps } from './UnifiedDetail';
import Footer from './Footer';
import AboutOverlay from './LazyAboutOverlay';
import styles from './Detail.module.css';

export interface DetailSource {
  id: 'strategy-reason' | 'source-ai' | 'source-screen' | 'source-llm';
  label: string;
}

interface Props {
  detail: DetailProps;
  saved?: Sections;
  ai?: UnifiedDetailProps['ai'];
  technical?: UnifiedDetailProps['technical'];
  // 종목을 선정한 출처. 배지를 누르면 해당 구역으로 이동한다.
  sources?: DetailSource[];
  notices?: string[];
  // 상단 가격의 출처와 시각
  priceSource?: string;
  marketIndices: Record<string, MarketIndex>;
  targetDateDisplay?: string;
  marketBreadth?: Record<string, BreadthScore> | null;
  marketAxes?: Record<string, AxesScore> | null;
  fearGreed?: FearGreedSnapshot | null;
  vKospi?: VKospiSnapshot | null;
  scanFreshnessWarning?: boolean;
  marketPhase?: MarketPhaseSnapshot | null;
}

export default function DetailClient({
  detail, saved, sources = [], notices = [], priceSource,
  ai = { panel: null, pick: null, llmJudgments: [], now: Date.now() },
  technical = { stock: null, screen: null, matches: detail.matches, showStrategy: !!detail.matches.length, now: ai.now },
  marketIndices, targetDateDisplay, marketBreadth, marketAxes, fearGreed, vKospi, marketPhase, scanFreshnessWarning,
}: Props) {
  const router = useRouter();
  const [active, setActive] = useState('summary');
  useEffect(() => {
    const sections = Object.keys(anchors)
      .map(id => document.getElementById(id)).filter((node): node is HTMLElement => !!node);
    const update = () => {
      const atBottom = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2;
      const selected = atBottom ? sections.at(-1) : sections.filter(node => node.getBoundingClientRect().top <= 112).at(-1);
      setActive(selected?.id ?? 'summary');
    };
    update();
    window.addEventListener('scroll', update, { passive: true });
    return () => window.removeEventListener('scroll', update);
  }, []);
  const [refresh, setRefresh] = useState(0);
  const [aboutOpen, setAboutOpen] = useState(false);
  const onCloseAbout = useCallback(() => setAboutOpen(false), []);

  useEffect(() => {
    const id = setInterval(() => {
      setRefresh(value => value + 1);
      router.refresh();
    }, 120_000);
    return () => clearInterval(id);
  }, []);

  const { name, nameEn, ticker, naverUrl } = detail;
  const sections = useAnalysis(ticker, refresh);
  const live = sections.quote?.data;
  return (
    <div className="page-with-footer">
      <TopNav
        marketIndices={marketIndices}
        scanFreshnessWarning={scanFreshnessWarning}
        targetDateDisplay={targetDateDisplay}
        marketPhase={marketPhase}
        marketBreadth={marketBreadth}
        marketAxes={marketAxes}
        fearGreed={fearGreed}
        vKospi={vKospi}
        onHome={() => router.push('/')}
        onOpenAbout={() => setAboutOpen(true)}
      />

      <div className={styles.toolbar}>
        <Link href="/" className="menu-back">← 목록으로</Link>
        <div className={styles.links}>
          {naverUrl && <a href={naverUrl} target="_blank" rel="noopener noreferrer"
            aria-label={name + ' 네이버 금융에서 보기'}>네이버 금융 ↗</a>}
          <a href={tradingViewUrl(ticker)} target="_blank" rel="noopener noreferrer"
            aria-label={name + ' 트레이딩뷰 차트 보기'}>TradingView ↗</a>
        </div>
      </div>

      {notices.length > 0 && (
        <div role="alert" className={styles.notices}>
          {notices.map(text => <p key={text}>{text}</p>)}
        </div>
      )}

      <header className={styles.hero}>
        <div className={styles.identity}>
          <div className={styles.title}>
            <h1>{name}</h1>
            {ticker !== name && <span>{ticker}</span>}
          </div>
          {sources.length > 0 && <nav aria-label="선정 출처" className={styles.sources}>
            {sources.map(({ id, label }) => <a key={id} href={'#' + id}>{label}</a>)}
          </nav>}
          {nameEn && <p className={styles.meta}>{nameEn}</p>}
        </div>
        <div className={styles.quote}>
          <PriceDisplay
            priceDisplay={live ? formatPrice(live.price) : detail.priceDisplay}
            changeDisplay={live ? formatChange(live.change) : detail.changeDisplay}
            direction={live ? directionOf(live.change) : detail.direction}
            fontSize="clamp(26px, 3vw, 34px)"
          />
          <div className={styles.meta}>
            거래량 {live?.volume?.toLocaleString('ko-KR') ?? (sections.chart ?? saved?.chart)?.data.at(-1)?.volume.toLocaleString('ko-KR') ?? detail.volumeDisplay}
            {sections.quote ? <span>시세 · {formatKST(live?.time || sections.quote.fetched_at)}</span>
              : <span>{priceSource && '가격 기준: ' + priceSource} {sections.quote === null && '현재가 조회 실패'}</span>}
          </div>
        </div>
      </header>
      <nav className={styles.jump} aria-label="종목 분석 바로가기">
        {Object.entries(anchors).map(([id, label]) =>
          <a key={id} href={'#' + id} aria-current={active === id ? 'location' : undefined}>{label}</a>)}
      </nav>
      <main>
        <UnifiedDetail ai={ai} technical={technical} sections={sections} saved={saved}
          currentPrice={live?.price ?? detail.currentPrice} />
      </main>
      <Footer />
      <AboutOverlay open={aboutOpen} onClose={onCloseAbout} />
    </div>
  );
}
