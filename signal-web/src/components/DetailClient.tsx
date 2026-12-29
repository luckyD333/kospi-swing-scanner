'use client';

import { useState, useEffect, useCallback, type ReactNode } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import type { DetailProps, MatchProps } from '@/lib/adapt';
import { HOLDING_GUIDE_ENABLED } from '@/lib/adapt';
import type { DecisionFactor, MarketIndex, RegimeScore, BreadthScore, AxesScore, FearGreedSnapshot, VKospiSnapshot, MarketPhaseSnapshot } from '@/types/signal';
import { componentLabel, componentValue, confirmationLabel, regimeLabel as regimeName, timeframeLabel } from '@/lib/labels';
import { tradingViewUrl } from '@/lib/external-links';
import { confirmationColor, signalStatusBadge } from '@/lib/signal-colors';
import MenuRow from '@/components/MenuRow';
import TopNav from './TopNav';
import PriceDisplay from './PriceDisplay';
import DetailSection, { StatGrid } from './DetailSection';
import Footer from './Footer';
import AboutOverlay from './AboutOverlay';
import styles from './Detail.module.css';

export interface DetailSource {
  id: string;
  label: string;
}

interface Props {
  detail: DetailProps;
  // 종목을 선정한 출처. 배지를 누르면 해당 구역으로 이동한다.
  sources?: DetailSource[];
  notices?: string[];
  // 상단 가격의 출처와 시각
  priceSource?: string;
  showStrategy?: boolean;
  // AI 추천·스크리너 구역
  children?: ReactNode;
  marketIndices: Record<string, MarketIndex>;
  targetDateDisplay?: string;
  marketRegime?: Record<string, RegimeScore> | null;
  marketBreadth?: Record<string, BreadthScore> | null;
  marketAxes?: Record<string, AxesScore> | null;
  fearGreed?: FearGreedSnapshot | null;
  vKospi?: VKospiSnapshot | null;
  scanFreshnessWarning?: boolean;
  marketPhase?: MarketPhaseSnapshot | null;
}

const C_GOOD = 'var(--quality-good)';
const C_BAD = 'var(--quality-bad)';

const REGIME_COLORS: Record<string, string> = { BULL: 'var(--gain)', BEAR: 'var(--loss)' };

const COMPONENT_STATUS = {
  ok: { label: '충족', tone: C_GOOD },
  warn: { label: '주의', tone: C_BAD },
  miss: { label: '미충족', tone: 'var(--muted)' },
};

const fmt = (n: number | null): string => n == null ? '—' : n.toLocaleString('ko-KR');

const signed = (n: number): string => `${n >= 0 ? '+' : ''}${n.toFixed(1)}%`;

function TradePlan({ detail }: { detail: DetailProps }) {
  const { topTradePlan: plan, matches, holdingStatus, recommendedHoldingBars, holdingConfidence } = detail;
  if (!plan) return null;
  const { entry, stop, target1, target2, orderTypeLabel, maxChase } = plan;
  const freshness = matches[0]?.signalFreshness;
  const drift = freshness?.price_drift_pct;
  const risk = entry > 0 && stop > 0
    ? `리스크 ${fmt(entry - stop)} (${((entry - stop) / entry * 100).toFixed(1)}%)` : null;
  const reward = (target: number | null) =>
    target != null && entry > 0 ? signed((target - entry) / entry * 100) : null;

  return (
    <>
      {freshness?.plan_expired && (
        <p className={styles.warning}>
          신호 만료{freshness.bars_since_trigger != null &&
            ` (${freshness.bars_since_trigger}${matches[0].strategy.timeframe === '1h' ? '시간' : '봉'} 경과)`}
        </p>
      )}
      <StatGrid dimmed={freshness?.plan_expired} items={[
        {
          label: '진입가', value: fmt(entry), tone: 'var(--link)',
          sub: <>
            {risk && <p>{risk}</p>}
            {drift != null && Math.abs(drift) >= 5 && (
              <p style={{ color: Math.abs(drift) >= 10 ? C_BAD : 'var(--quality-warn)' }}>{signed(drift)} 진행</p>
            )}
            {orderTypeLabel && <p>주문 방법 {orderTypeLabel}</p>}
            {orderTypeLabel && maxChase != null && (
              <p>추격 상한 {fmt(maxChase)} · 초과 갭상승 시 진입 보류</p>
            )}
          </>,
        },
        { label: '손절가', value: fmt(stop), tone: C_BAD, sub: risk },
        { label: '목표 1', value: fmt(target1), tone: C_GOOD, sub: reward(target1) },
        { label: '목표 2', value: fmt(target2), tone: C_GOOD, sub: reward(target2) },
      ]} />
      {/* 추천 보유 기간 (상황별 holding 추천 — plan: warm-percolating-cosmos.md) */}
      {HOLDING_GUIDE_ENABLED && holdingStatus && (
        <p className={styles.note}>
          권장 보유 · {holdingStatus === 'OK' && recommendedHoldingBars != null
            ? `${recommendedHoldingBars}일${holdingConfidence != null ? ` (신뢰도 ${Math.round(holdingConfidence * 100)}%)` : ''}`
            : holdingStatus === 'SKIP' ? '진입 비추천 (강한 하락 추세)' : '데이터 부족'}
        </p>
      )}
    </>
  );
}

function Reference({ detail }: { detail: DetailProps }) {
  const { per, high52w, low52w, rsi1d, rsi1w, rsi1h, marketCapDisplay, volumeDisplay, foreignRatioPct } = detail;
  const rsi = (label: string, value: number | null) => ({
    label,
    value: value != null ? value.toFixed(1) : '—',
    tone: value == null ? undefined : value < 30 ? C_GOOD : value > 70 ? C_BAD : undefined,
    sub: value != null && (value < 30 ? '과매도' : value > 70 ? '과매수' : '중립'),
  });
  return (
    <DetailSection title="주가 참고 지표">
      <StatGrid items={[
        { label: '주가수익비율(PER)', value: per != null && per > 0 ? `${per}배` : '—' },
        { label: '52주 고가', value: fmt(high52w) },
        { label: '52주 저가', value: fmt(low52w) },
      ]} />
      <StatGrid items={[
        rsi('일봉 상대강도지수(RSI)', rsi1d),
        rsi('주봉 상대강도지수(RSI)', rsi1w),
        rsi('1시간봉 상대강도지수(RSI)', rsi1h),
      ]} />
      <StatGrid items={[
        { label: '시가총액', value: marketCapDisplay ?? '—' },
        { label: '거래량', value: volumeDisplay, sub: '당일 기준' },
        { label: '외국인 비율', value: foreignRatioPct != null ? `${foreignRatioPct.toFixed(1)}%` : '—', sub: '최근 공시' },
      ]} />
    </DetailSection>
  );
}

function FactorTable({ factors }: { factors: DecisionFactor[] }) {
  return (
    <div className={styles.factors}>
      <h3>점수 구성 요소</h3>
      <div className={styles.factorHead}>
        <span>요인</span><span>가중치</span><span>기여도</span><span>값</span>
      </div>
      {factors.map(f => {
        const fill = f.weight > 0 ? Math.min(100, (f.contribution / f.weight) * 100) : 0;
        return (
          <div key={f.key}>
            <span>{f.label}</span>
            <span>{f.weight.toFixed(0)}%</span>
            <div className={styles.bar}>
              <div style={{ width: `${Math.max(fill, fill > 0 ? 1 : 0).toFixed(1)}%` }} />
            </div>
            <span>{f.contribution.toFixed(1)}</span>
          </div>
        );
      })}
    </div>
  );
}

function Potential({ detail, dayRegime }: { detail: DetailProps; dayRegime: RegimeScore | null }) {
  const { potentialScore, confirmationLevel, activeRegime, ensembleScore, regimeLabel } = detail;
  if (potentialScore == null) return null;
  const factors = detail.potentialFactors ?? [];
  const [top1, top2] = [...factors].sort((a, b) => b.contribution - a.contribution);
  const summary = top1 && top2
    ? `${top1.label}(${top1.contribution.toFixed(1)})과 ${top2.label}(${top2.contribution.toFixed(1)}) 항목이 잠재력 점수에 가장 크게 기여했어요.`
    : top1
    ? `${top1.label}(${top1.contribution.toFixed(1)})이 잠재력 점수의 주요 기여 요인이에요.`
    : '기여 요인 데이터가 비어 있어요.';

  return (
    <DetailSection title="잠재력 점수">
      <div className={styles.score}>
        <div>
          <strong>{potentialScore.toFixed(1)}</strong>
          <span>/ 100</span>
          {confirmationLevel && (
            <span style={{ color: confirmationColor(confirmationLevel) }}>{confirmationLabel(confirmationLevel)}</span>
          )}
        </div>
        <div>
          {dayRegime && (
            <span>
              <span style={{ color: REGIME_COLORS[dayRegime.regime] ?? 'var(--flat)' }}>{regimeName(dayRegime.regime)}</span>
              {' '}{dayRegime.score} · 일봉 시장 국면
            </span>
          )}
          {activeRegime && activeRegime !== dayRegime?.regime && <span>신호 시점 {regimeName(activeRegime)}</span>}
          {ensembleScore != null && (
            <span>
              {ensembleScore.toFixed(2)} 다전략 합의도{regimeLabel ? ` · ${regimeName(regimeLabel)} 국면 가중` : ''}
            </span>
          )}
        </div>
      </div>
      <p className={styles.note}>{summary}</p>
      <FactorTable factors={factors} />
      <p className={styles.note}>
        가중치는 가중치 설정에서 정한 비중, 기여도 막대는 해당 요인의 백분위 1.0 대비 달성도 (가득 차면 전체 후보 중 1위), 값은 가중치 × 백분위.
      </p>
    </DetailSection>
  );
}

function Opportunity({ detail: { opportunityScore, opportunityFactors, matches } }: { detail: DetailProps }) {
  if (opportunityScore == null) return null;
  return (
    <DetailSection title="기회 점수">
      <div className={styles.score}>
        <div><strong>{opportunityScore.toFixed(1)}</strong><span>/ 100</span></div>
        {matches[0] && <span>{matches[0].strategy.label} · {timeframeLabel(matches[0].strategy.timeframe)} 기준</span>}
      </div>
      {!!opportunityFactors?.length && <FactorTable factors={opportunityFactors} />}
    </DetailSection>
  );
}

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
  detail, sources = [], notices = [], priceSource, showStrategy = true, children,
  marketIndices, targetDateDisplay, marketRegime, marketBreadth, marketAxes, fearGreed, vKospi, marketPhase, scanFreshnessWarning,
}: Props) {
  const router = useRouter();
  const [aboutOpen, setAboutOpen] = useState(false);
  const onCloseAbout = useCallback(() => setAboutOpen(false), []);

  useEffect(() => {
    const id = setInterval(() => router.refresh(), 120_000);
    return () => clearInterval(id);
  }, []);

  const { name, nameEn, ticker, matches, generatedAtDisplay, signalDate, naverUrl } = detail;
  const meta = showStrategy ? [
    matches.length > 1 && `${matches.length}개 전략 매칭`,
    matches[0] && `${matches[0].strategy.label} · ${timeframeLabel(matches[0].strategy.timeframe)}`,
    generatedAtDisplay,
    signalDate && `신호 시각 ${signalDate.replace(/T00:00:00$/, '').replace('T', ' ').slice(0, 16)}`,
  ].filter(Boolean).join(' · ') : '';
  // 전략 신호가 없는 종목에는 참고 지표 데이터가 없다. 거래량은 값이 없으면 '—'다.
  const hasReference = detail.volumeDisplay !== '—' || [
    detail.per, detail.high52w, detail.low52w, detail.rsi1d, detail.rsi1w, detail.rsi1h,
    detail.marketCapDisplay, detail.foreignRatioPct,
  ].some(value => value != null);

  return (
    <div className="page-with-footer">
      <TopNav
        marketIndices={marketIndices}
        generatedAtDisplay={generatedAtDisplay}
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

      <MenuRow>
        <Link href="/" className="menu-back">← 목록으로</Link>
      </MenuRow>

      {notices.length > 0 && (
        <div role="alert" className={styles.notices}>
          {notices.map(text => <p key={text}>{text}</p>)}
        </div>
      )}

      <header className={styles.hero}>
        {sources.length > 0 && (
          <nav aria-label="선정 출처" className={styles.sources}>
            {sources.map(({ id, label }) => <a key={id} href={'#' + id}>{label}</a>)}
          </nav>
        )}
        {meta && <p className={styles.meta}>{meta}</p>}
        <div className={styles.title}>
          <h1>{name}</h1>
          <span>{ticker}</span>
        </div>
        <PriceDisplay
          priceDisplay={detail.priceDisplay}
          changeDisplay={detail.changeDisplay}
          direction={detail.direction}
          fontSize="clamp(20px, 3.5vw, 36px)"
        />
        {priceSource && <p className={styles.meta}>가격 기준: {priceSource}</p>}
        {nameEn && <p className={styles.meta}>{nameEn}</p>}
        <div className={styles.links}>
          {naverUrl && <a href={naverUrl} target="_blank" rel="noopener noreferrer"
            aria-label={name + ' 네이버 금융에서 보기'}>네이버 금융에서 보기</a>}
          <a href={tradingViewUrl(ticker)} target="_blank" rel="noopener noreferrer"
            aria-label={name + ' 트레이딩뷰 차트 보기'}>트레이딩뷰 차트 보기</a>
        </div>
      </header>

      {showStrategy && (
        <div id="source-strategy" className={styles.anchor}>
          {detail.topTradePlan && (
            <DetailSection title={sources.length > 1 ? '전략 신호 매매 파라미터' : '매매 파라미터'}>
              <TradePlan detail={detail} />
            </DetailSection>
          )}
        </div>
      )}
      {hasReference && <Reference detail={detail} />}
      {showStrategy && (
        <>
          <Potential detail={detail} dayRegime={marketRegime?.['1d'] ?? null} />
          <Opportunity detail={detail} />
          {/* 매매 파라미터와 기회 점수는 위에서 대표값으로 보여 주고 여기서는 전략별 선정 근거만 보여 준다 */}
          {matches.length > 0 && (
            <DetailSection title={matches.length > 1 ? `매칭 전략 ${matches.length}개` : '전략 선정 근거'}>
              {matches.map((match, i) => <Match key={i} match={match} />)}
            </DetailSection>
          )}
        </>
      )}
      {children}

      <Footer />
      <AboutOverlay open={aboutOpen} onClose={onCloseAbout} />
    </div>
  );
}
