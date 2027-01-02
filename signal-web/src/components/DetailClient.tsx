'use client';

import { useState, useEffect, useCallback, useRef } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import type { DetailProps } from '@/lib/adapt';
import type { MarketIndex, BreadthScore, AxesScore, FearGreedSnapshot, VKospiSnapshot, MarketPhaseSnapshot } from '@/types/signal';
import type { LlmDetailResponse, QuoteSnapshot } from '@/types/llm-judgment';
import { tradingViewUrl } from '@/lib/external-links';
import { computeValidity } from '@/lib/detail-view';
import TopNav from './TopNav';
import PriceDisplay from './PriceDisplay';
import { type Sections, useAnalysis } from './DeepAnalysis';
import { formatChange, formatKST, formatPrice, timestamp } from '@/lib/judge';
import { directionOf } from '@/lib/home-grid';
import { anchors } from './DetailSection';
import UnifiedDetail, { type UnifiedDetailProps } from './UnifiedDetail';
import Footer from './Footer';
import AboutOverlay from './LazyAboutOverlay';
import styles from './Detail.module.css';

export interface DetailSource {
  id: 'strategy-reason' | 'judgment' | 'conditions' | 'source-llm';
  label: string;
}

interface Props {
  detail: DetailProps;
  // 헤더 가격의 단일 출처. 다른 가격 경로로 대체하지 않는다.
  quoteSnapshot: QuoteSnapshot | null;
  saved?: Sections;
  ai?: UnifiedDetailProps['ai'];
  technical?: UnifiedDetailProps['technical'];
  bulls?: string[];
  bears?: string[];
  bullBearReason?: string;
  // 종목을 선정한 출처. 배지를 누르면 해당 구역으로 이동한다.
  sources?: DetailSource[];
  notices?: string[];
  marketIndices: Record<string, MarketIndex>;
  targetDateDisplay?: string;
  marketBreadth?: Record<string, BreadthScore> | null;
  marketAxes?: Record<string, AxesScore> | null;
  fearGreed?: FearGreedSnapshot | null;
  vKospi?: VKospiSnapshot | null;
  scanFreshnessWarning?: boolean;
  marketPhase?: MarketPhaseSnapshot | null;
}

const sessionLabels = {
  holiday: '휴장', pre_open: '장전', regular: '장중', after_close: '장 마감 후',
} as const;
const sourceLabels = {
  live_quote: '실시간 시세', screen_quote: '스크리너 시세', confirmed_close: '확정 종가',
} as const;

export default function DetailClient({
  detail, quoteSnapshot, saved, sources = [], notices = [],
  bulls, bears, bullBearReason,
  ai: aiProp,
  technical: technicalProp,
  marketIndices, targetDateDisplay, marketBreadth, marketAxes, fearGreed, vKospi, marketPhase, scanFreshnessWarning,
}: Props) {
  // 기본값 객체를 매 렌더 새로 만들면 동기화 effect와 맞물려 무한 렌더가 된다.
  const defaultAi = useRef<UnifiedDetailProps['ai']>({
    panel: null, pick: null, llmJudgments: [], now: Date.now(),
  });
  const ai = aiProp ?? defaultAi.current;
  const technical = technicalProp ?? {
    stock: null, screen: null, matches: detail.matches,
    showStrategy: !!detail.matches.length, now: ai.now,
  };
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
  }, [router]);

  const { name, nameEn, ticker, naverUrl } = detail;
  const sections = useAnalysis(ticker, refresh);
  const observation = sections.disclosure?.observation;

  // SSR 판정은 실시간 공시 관측으로 즉시 제한하고, 해제는 새 대표 판정을 다시 조회해 확인한다.
  const [aiState, setAiState] = useState(ai);
  const aiRef = useRef(ai);
  useEffect(() => {
    if (aiRef.current !== ai) {
      aiRef.current = ai;
      setAiState(ai);
    }
  }, [ai]);
  const observedAt = observation?.observedAt;
  useEffect(() => {
    if (!observation) return;
    const representative = aiRef.current.representative;
    const changed = observation.held !== Boolean(representative?.held)
      || observation.expired !== Boolean(representative?.expired || representative?.delayed)
      || observation.hasDataError !== Boolean(representative?.hasDataError);
    if (!changed) return;
    const controller = new AbortController();
    fetch(`${process.env.NEXT_PUBLIC_API_URL ?? ''}/api/llm-judgments/${encodeURIComponent(ticker)}?view=detail`,
      { signal: controller.signal })
      .then(response => response.ok ? response.json() : null)
      .catch(() => null)
      .then((body: LlmDetailResponse | null) => {
        if (!body || !('representativeJudgment' in body) || !('validity' in body)) return;
        setAiState(prev => ({
          ...prev,
          representative: body.representativeJudgment,
          finalValue: body.finalValue,
          referencePlan: body.referencePlan,
          disclosureObservation: body.disclosureObservation,
          llmJudgments: body.judgments,
        }));
      });
    return () => controller.abort();
    // 관측 시각이 바뀔 때만 다시 조회한다.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [observedAt, ticker]);

  // 실제 만료 시각이 되면 네트워크 재조회 없이 실행형 표시를 닫는다.
  const [liveNow, setLiveNow] = useState(ai.now);
  const expiresAt = aiState.representative?.expiresAt;
  useEffect(() => {
    if (!expiresAt) return;
    let id: ReturnType<typeof setTimeout>;
    const schedule = () => {
      const delay = timestamp(expiresAt) - Date.now();
      if (!Number.isFinite(delay) || delay <= 0) {
        setLiveNow(Date.now());
        return;
      }
      // setTimeout 상한을 넘는 먼 만료는 나눠서 예약한다.
      id = setTimeout(schedule, Math.min(delay, 2_147_483_647));
    };
    schedule();
    return () => clearTimeout(id);
  }, [expiresAt]);
  const now = Math.max(liveNow, ai.now);

  const validity = computeValidity({
    blocked: technical.stock?.plan?.trade_allowed === false,
    representative: aiState.representative,
    finalValue: aiState.finalValue,
    observation: observation ?? aiState.disclosureObservation,
    disclosureFailed: sections.disclosure === null,
    quoteSnapshot,
    now,
  });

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
          <p className={styles.meta}>
            판정 유효 상태 · <span data-validity={validity.status} style={{ color: validity.tone }}>
              {validity.label}
            </span>
          </p>
          {nameEn && <p className={styles.meta}>{nameEn}</p>}
        </div>
        <div className={styles.quote}>
          <PriceDisplay
            priceDisplay={quoteSnapshot?.price == null ? '—' : formatPrice(quoteSnapshot.price)}
            changeDisplay={quoteSnapshot?.changePct == null ? null : formatChange(quoteSnapshot.changePct)}
            direction={directionOf(quoteSnapshot?.changePct ?? null)}
            fontSize="clamp(26px, 3vw, 34px)"
          />
          <div className={styles.meta}>
            {quoteSnapshot?.price == null
              ? <span>최신 시세 미제공</span>
              : <span>
                {quoteSnapshot.asOf && `기준 ${formatKST(quoteSnapshot.asOf)}`}
                {quoteSnapshot.session && ` · ${sessionLabels[quoteSnapshot.session]}`}
                {quoteSnapshot.source && ` · ${sourceLabels[quoteSnapshot.source]}`}
                {quoteSnapshot.changePct == null && ' · 등락 미제공'}
              </span>}
            <span data-badge="after-hours">시간외 미제공</span>
            <span data-badge="nxt">NXT 미제공</span>
          </div>
        </div>
      </header>
      <nav className={styles.jump} aria-label="종목 분석 바로가기">
        {Object.entries(anchors).map(([id, label]) =>
          <a key={id} href={'#' + id} aria-current={active === id ? 'location' : undefined}>{label}</a>)}
      </nav>
      <main>
        <UnifiedDetail ai={{ ...aiState, now }} technical={{ ...technical, now }}
          sections={sections} saved={saved} quoteSnapshot={quoteSnapshot} validity={validity}
          bulls={bulls} bears={bears} bullBearReason={bullBearReason} />
      </main>
      <Footer />
      <AboutOverlay open={aboutOpen} onClose={onCloseAbout} />
    </div>
  );
}
