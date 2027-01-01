'use client';

import { useState, useEffect, useCallback, type ReactNode } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import type { Panel } from '@/lib/api';
import type { DetailProps, MatchProps } from '@/lib/adapt';
import type { MarketIndex, BreadthScore, AxesScore, FearGreedSnapshot, VKospiSnapshot, MarketPhaseSnapshot } from '@/types/signal';
import { componentLabel, componentValue, timeframeLabel } from '@/lib/labels';
import { tradingViewUrl } from '@/lib/external-links';
import { signalStatusBadge } from '@/lib/signal-colors';
import MenuRow from '@/components/MenuRow';
import TopNav from './TopNav';
import PriceDisplay from './PriceDisplay';
import DeepAnalysis, { type Sections, useAnalysis } from './DeepAnalysis';
import { formatChange, formatKST, formatPrice } from '@/lib/judge';
import { directionOf } from '@/lib/home-grid';
import DetailSection from './DetailSection';
import Footer from './Footer';
import AboutOverlay from './LazyAboutOverlay';
import styles from './Detail.module.css';

export interface DetailSource {
  id: string;
  label: string;
}

interface Props {
  detail: DetailProps;
  saved?: Sections;
  evidence?: Panel['evidence'];
  // 종목을 선정한 출처. 배지를 누르면 해당 구역으로 이동한다.
  sources?: DetailSource[];
  notices?: string[];
  // 상단 가격의 출처와 시각
  priceSource?: string;
  showStrategy?: boolean;
  // AI 추천·스크리너·전략별 LLM 판정 구역
  children?: ReactNode;
  marketIndices: Record<string, MarketIndex>;
  targetDateDisplay?: string;
  marketBreadth?: Record<string, BreadthScore> | null;
  marketAxes?: Record<string, AxesScore> | null;
  fearGreed?: FearGreedSnapshot | null;
  vKospi?: VKospiSnapshot | null;
  scanFreshnessWarning?: boolean;
  marketPhase?: MarketPhaseSnapshot | null;
}

const anchors = {
  'deep-analysis': '심층 분석', 'source-ai': 'AI 분석', 'source-screen': '기술 분석', 'source-strategy': '전략 선정 근거',
};

const C_GOOD = 'var(--quality-good)';
const C_BAD = 'var(--quality-bad)';

const COMPONENT_STATUS = {
  ok: { label: '충족', tone: C_GOOD },
  warn: { label: '주의', tone: C_BAD },
  miss: { label: '미충족', tone: 'var(--muted)' },
};

function Match({ match }: { match: MatchProps }) {
  const status = signalStatusBadge(match.signalStatus);
  return (
    <article className={styles.match}>
      <header>
        <h3>{match.strategy.label}</h3>
        <span>{timeframeLabel(match.strategy.timeframe)}</span>
        {status && <span style={{ color: status.color }}>{status.label}</span>}
      </header>
      <div className={styles.label}>신호 강도</div>
      <div className={styles.value}>{match.signalStrength != null ? match.signalStrength.toFixed(1) : '—'} / 100</div>
      {match.signalComponents.length > 0 && (
        <div className={styles.components}>
          <h4>진입 조건</h4>
          {match.signalComponents.map(c => (
            <div key={c.key}>
              <span style={{ color: COMPONENT_STATUS[c.status].tone }}>{COMPONENT_STATUS[c.status].label}</span>
              <span>{componentLabel(c.label)}</span>
              <span>{c.value ? componentValue(c.value) : ''}</span>
            </div>
          ))}
        </div>
      )}
    </article>
  );
}

export default function DetailClient({
  detail, saved, evidence, sources = [], notices = [], priceSource, showStrategy = true, children,
  marketIndices, targetDateDisplay, marketBreadth, marketAxes, fearGreed, vKospi, marketPhase, scanFreshnessWarning,
}: Props) {
  const router = useRouter();
  const [active, setActive] = useState('deep-analysis');
  useEffect(() => {
    const sections = Object.keys(anchors)
      .map(id => document.getElementById(id)).filter((node): node is HTMLElement => !!node);
    const update = () => {
      const atBottom = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2;
      const selected = atBottom ? sections.at(-1) : sections.filter(node => node.getBoundingClientRect().top <= 112).at(-1);
      setActive(selected?.id ?? 'deep-analysis');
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

  const { name, nameEn, ticker, matches, generatedAtDisplay, signalDate, naverUrl } = detail;
  const sections = useAnalysis(ticker, refresh);
  const live = sections.quote?.data;
  const meta = showStrategy ? [
    matches.length > 1 && `${matches.length}개 전략 매칭`,
    matches[0] && `${matches[0].strategy.label} · ${timeframeLabel(matches[0].strategy.timeframe)}`,
    generatedAtDisplay,
    signalDate && `신호 시각 ${signalDate.replace(/T00:00:00$/, '').replace('T', ' ').slice(0, 16)}`,
  ].filter(Boolean).join(' · ') : '';
  return (
    <div className="page-with-footer">
      <MenuRow />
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
      <DeepAnalysis saved={saved} sections={sections} evidence={evidence} />
      {children}
      <DetailSection id="source-strategy" title="전략 선정 근거">
        {meta && <p className={styles.meta}>{meta}</p>}
        {showStrategy && matches.length
          ? matches.map((match, i) => <Match key={i} match={match} />)
          : <p className={styles.note}>현재 확인된 전략 신호가 없습니다.</p>}
      </DetailSection>

      </main>
      <Footer />
      <AboutOverlay open={aboutOpen} onClose={onCloseAbout} />
    </div>
  );
}
