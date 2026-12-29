'use client';

import { useState, useEffect, useCallback } from 'react';
import { useRouter } from 'next/navigation';
import type { DetailProps, MatchProps } from '@/lib/adapt';
import { HOLDING_GUIDE_ENABLED } from '@/lib/adapt';
import type { MarketIndex, RegimeScore, BreadthScore, AxesScore, FearGreedSnapshot, VKospiSnapshot, MarketPhaseSnapshot } from '@/types/signal';
import { componentLabel, componentValue, confirmationLabel, regimeLabel as regimeName, timeframeLabel } from '@/lib/labels';
import { ts } from '@/lib/typography';
import { tradingViewUrl } from '@/lib/external-links';
import { confirmationColor, confirmationBg, signalStatusBadge } from '@/lib/signal-colors';
import MenuRow from '@/components/MenuRow';
import TopNav from './TopNav';
import PriceDisplay from './PriceDisplay';
import Footer from './Footer';
import AboutOverlay from './AboutOverlay';

interface Props {
  detail: DetailProps;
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

function ExternalPill({ href, label }: { href: string; label: string }) {
  const [hov, setHov] = useState(false);
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      onMouseEnter={() => setHov(true)}
      onMouseLeave={() => setHov(false)}
      style={{
        ...ts('button'),
        border: '1px solid var(--accent)',
        borderRadius: 'var(--radius-pill)',
        padding: '14px 32px',
        height: '44px',
        cursor: 'pointer',
        textDecoration: 'none',
        display: 'inline-flex',
        alignItems: 'center',
        color: 'var(--accent)',
        background: hov ? 'rgba(41,151,255,0.08)' : 'transparent',
        transition: 'background 150ms ease-out',
      }}
    >
      {label}
    </a>
  );
}

function fmt(n: number | null): string {
  if (n == null) return '—';
  return n.toLocaleString('ko-KR');
}

function fmtNull(n: number | null, suffix = ''): string {
  if (n == null) return '—';
  return `${n}${suffix}`;
}

const LABEL = ts('caption', 'var(--muted)');
const SUBLABEL = { ...ts('caption', 'var(--muted-soft)'), marginTop: '8px' };
const SECTION_HEAD = { ...LABEL, marginBottom: '28px' };

interface RankRationaleRow {
  label: string;
  value: string;
  mark: '✓' | '⚠' | '·' | '';
  note: string;
  tone: string;
}

const C_OPP  = 'var(--quality-good)';  // 매수 기회 (그린)
const C_RISK = 'var(--quality-bad)';   // 위험/경고 (핑크)

function gradeTradability(s: number | null): { mark: RankRationaleRow['mark']; note: string; tone: string } {
  if (s == null) return { mark: '', note: '', tone: 'var(--muted-soft)' };
  if (s >= 70) return { mark: '✓', note: '양호', tone: C_OPP };
  if (s < 40) return { mark: '⚠', note: '낮음', tone: C_RISK };
  return { mark: '·', note: '보통', tone: 'var(--muted)' };
}

function gradeRR(rr: number | null, band: string | null): { mark: RankRationaleRow['mark']; note: string; tone: string } {
  if (rr == null) return { mark: '', note: '', tone: 'var(--muted-soft)' };
  if (band === 'SWEET') return { mark: '✓', note: '우수', tone: C_OPP };
  if (band === 'OVER') return { mark: '·', note: '여유 보상', tone: 'var(--muted)' };
  return { mark: '⚠', note: '낮음', tone: C_RISK };
}

function gradeRiskPct(p: number | null) {
  if (p == null) return { mark: '' as const, note: '', tone: 'var(--muted-soft)' };
  if (p <= 3) return { mark: '✓' as const, note: '안전', tone: C_OPP };
  if (p > 5) return { mark: '⚠' as const, note: '큼', tone: C_RISK };
  return { mark: '·' as const, note: '보통', tone: 'var(--muted)' };
}

function gradeReward(p: number | null) {
  if (p == null) return { mark: '' as const, note: '', tone: 'var(--muted-soft)' };
  if (p >= 5) return { mark: '✓' as const, note: '충분', tone: C_OPP };
  if (p < 3) return { mark: '⚠' as const, note: '얕음', tone: C_RISK };
  return { mark: '·' as const, note: '보통', tone: 'var(--muted)' };
}

function gradeChange(p: number | null) {
  if (p == null) return { mark: '' as const, note: '', tone: 'var(--muted-soft)' };
  if (p >= 3) return { mark: '✓' as const, note: '강한 모멘텀', tone: C_OPP };
  if (p <= -1) return { mark: '⚠' as const, note: '약세', tone: C_RISK };
  return { mark: '·' as const, note: '평이', tone: 'var(--muted)' };
}

function gradeRsi(r: number | null) {
  if (r == null) return { mark: '' as const, note: '', tone: 'var(--muted-soft)' };
  if (r > 70) return { mark: '⚠' as const, note: '과매수', tone: C_RISK };
  if (r < 30) return { mark: '✓' as const, note: '과매도', tone: C_OPP };
  return { mark: '·' as const, note: '중립', tone: 'var(--muted)' };
}

function grade52w(pct: number | null) {
  if (pct == null) return { mark: '' as const, note: '', tone: 'var(--muted-soft)' };
  if (pct > 85) return { mark: '⚠' as const, note: '고점 근처', tone: C_RISK };
  if (pct < 20) return { mark: '⚠' as const, note: '저점 근처', tone: C_RISK };
  if (pct >= 30 && pct <= 70) return { mark: '✓' as const, note: '중간대', tone: C_OPP };
  return { mark: '·' as const, note: '', tone: 'var(--muted)' };
}

function gradePer(per: number | null) {
  if (per == null) return { mark: '' as const, note: '', tone: 'var(--muted-soft)' };
  if (per < 0) return { mark: '⚠' as const, note: '적자', tone: C_RISK };
  if (per > 50) return { mark: '⚠' as const, note: '고평가', tone: C_RISK };
  if (per >= 5 && per <= 25) return { mark: '✓' as const, note: '적정', tone: C_OPP };
  return { mark: '·' as const, note: '', tone: 'var(--muted)' };
}

function gradeForeign(p: number | null) {
  if (p == null) return { mark: '' as const, note: '', tone: 'var(--muted-soft)' };
  if (p >= 10) return { mark: '✓' as const, note: '높음', tone: C_OPP };
  if (p < 2) return { mark: '·' as const, note: '낮음', tone: 'var(--muted)' };
  return { mark: '·' as const, note: '', tone: 'var(--muted)' };
}


export default function DetailClient({ detail, marketIndices, targetDateDisplay, marketRegime, marketBreadth, marketAxes, fearGreed, vKospi, marketPhase, scanFreshnessWarning }: Props) {
  const router = useRouter();
  const [aboutOpen, setAboutOpen] = useState(false);
  const onCloseAbout = useCallback(() => setAboutOpen(false), []);

  useEffect(() => {
    const id = setInterval(() => router.refresh(), 120_000);
    return () => clearInterval(id);
  }, []);
  const {
    name, nameEn, ticker,
    priceDisplay, changeDisplay, direction,
    potentialScore, potentialFactors,
    opportunityScore, opportunityFactors,
    topTradePlan,
    matches,
    rsi1d, rsi1w, rsi1h,
    per, high52w, low52w,
    foreignRatioPct, volumeDisplay, marketCapDisplay,
    atr14, changePct, currentPrice,
    naverUrl, generatedAtDisplay, signalDate,
    confirmationLevel, activeRegime, tradabilityScore,
    ensembleScore, regimeLabel,
    recommendedHoldingBars, holdingConfidence, holdingStatus,
  } = detail;

  // 대표 매매 파라미터 (matches[0] 기반)
  const entry = topTradePlan?.entry ?? 0;
  const stop = topTradePlan?.stop ?? 0;
  const target1 = topTradePlan?.target1 ?? null;
  const target2 = topTradePlan?.target2 ?? null;
  const rrRatio = topTradePlan?.rrRatio ?? null;
  const rrBand = topTradePlan?.rrBand ?? null;
  const orderTypeLabel = topTradePlan?.orderTypeLabel ?? null;
  const maxChase = topTradePlan?.maxChase ?? null;

  // 신호 신선도 (matches[0] 기반)
  const signalFreshness = matches?.[0]?.signalFreshness;

  // 대표 match에서 risk/reward 계산
  const riskPerShare = entry > 0 && stop > 0 ? entry - stop : null;
  const riskPct = riskPerShare != null && entry > 0
    ? Math.round((riskPerShare / entry) * 10000) / 100
    : null;
  const reward1Pct = target1 != null && entry > 0
    ? Math.round(((target1 - entry) / entry) * 10000) / 100
    : null;
  const reward2Pct = target2 != null && entry > 0
    ? Math.round(((target2 - entry) / entry) * 10000) / 100
    : null;

  const pct52w =
    currentPrice != null && high52w != null && low52w != null && high52w > low52w
      ? ((currentPrice - low52w) / (high52w - low52w)) * 100
      : null;

  return (
    <div style={{ background: 'var(--canvas)', minHeight: '100vh' }}>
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

      {/* 뒤로가기 */}
      <MenuRow>
        <button
          onClick={() => router.back()}
          style={{
            ...ts('caption', 'var(--muted)'),
            background: 'none', border: 'none',
            cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '8px',
          }}
        >
          ← 목록으로
        </button>
      </MenuRow>

      {/* Hero 밴드 */}
      <div style={{
        padding: '60px 40px 80px',
        maxWidth: '1280px',
        margin: '0 auto',
        borderBottom: '1px solid var(--hairline)',
      }}>
        <div style={{ ...LABEL, marginBottom: '32px', display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
          <span>
            {[
              matches.length > 1 && `${matches.length}개 전략 매칭`,
              matches?.[0] && `${matches[0].strategy.label} · ${timeframeLabel(matches[0].strategy.timeframe)}`,
              generatedAtDisplay,
              signalDate && `신호 시각 ${signalDate.replace(/T00:00:00$/, '').replace('T', ' ').slice(0, 16)}`,
            ].filter(Boolean).join(' · ')}
          </span>
        </div>

        {/* 종목명 + 코드 — 동적 clamp size */}
        <div style={{ display: 'flex', alignItems: 'flex-end', gap: '16px', flexWrap: 'wrap', marginBottom: '20px' }}>
          <div style={{
            fontFamily: 'var(--f-display-stack)',
            fontSize: 'clamp(40px, 7vw, 72px)',
            fontWeight: 600, lineHeight: 1.0,
            letterSpacing: '-0.02em',
            color: 'var(--ink)',
          }}>
            {name}
          </div>
          <div style={{
            fontFamily: 'var(--f-mono-stack)',
            fontSize: 'clamp(20px, 3.5vw, 36px)',
            fontWeight: 400, lineHeight: 1.0,
            letterSpacing: '0px', color: 'var(--muted-soft)',
            paddingBottom: '2px',
          }}>
            {ticker}
          </div>
        </div>

        {/* 현재가와 등락을 애니메이션 없이 표시하고 direction에 따라 색상 적용 */}
        <PriceDisplay
          priceDisplay={priceDisplay}
          changeDisplay={changeDisplay}
          direction={direction}
          fontSize="clamp(20px, 3.5vw, 36px)"
        />

        {nameEn && (
          <div style={{ ...LABEL, marginTop: '16px' }}>
            {nameEn}
          </div>
        )}

        <div style={{ display: 'flex', gap: '16px', alignItems: 'center', flexWrap: 'wrap', marginTop: '32px' }}>
          {naverUrl && <ExternalPill href={naverUrl} label="네이버 금융에서 보기" />}
          <ExternalPill href={tradingViewUrl(ticker)} label="트레이딩뷰 차트 보기" />
        </div>
      </div>

      {/* 매매 파라미터 */}
      <div style={{ maxWidth: '1280px', margin: '0 auto', padding: '56px 40px 0' }}>
        <div style={SECTION_HEAD}>
          매매 파라미터
        </div>

        {/* Expired 배너 */}
        {signalFreshness?.plan_expired && (
          <div style={{
            border: '1px solid var(--warning)',
            background: 'rgba(212,160,23,0.12)',
            color: 'var(--warning)',
            padding: '12px 16px',
            borderRadius: 'var(--radius-sm)',
            marginBottom: '16px',
            display: 'flex',
            alignItems: 'center',
            gap: '8px',
            fontSize: '14px',
          }}>
            <span>⚠</span>
            <span>신호 만료{signalFreshness.bars_since_trigger != null ? ` (${signalFreshness.bars_since_trigger}${matches?.[0]?.strategy.timeframe === '1h' ? '시간' : '봉'} 경과)` : ''}</span>
          </div>
        )}

        {/* 진입 / 손절 / 목표1 / 목표2 */}
        <div className="params-grid" style={{
          borderBottom: '1px solid var(--hairline)',
          opacity: signalFreshness?.plan_expired ? 0.6 : 1,
        }}>
          {[
            {
              label: '진입가',
              val: entry,
              sub: riskPerShare != null && riskPct != null ? `리스크 ${riskPerShare.toLocaleString('ko-KR')} (${riskPct.toFixed(1)}%)` : '',
              color: 'var(--link)',
            },
            { label: '손절가', val: stop,    sub: riskPerShare != null && riskPct != null ? `리스크 ${riskPerShare.toLocaleString('ko-KR')} (${riskPct.toFixed(1)}%)` : '', color: C_RISK },
            { label: '목표 1', val: target1, sub: target1 != null && reward1Pct != null ? `+${reward1Pct.toFixed(1)}%` : '', color: C_OPP },
            { label: '목표 2', val: target2, sub: target2 != null && reward2Pct != null ? `+${reward2Pct.toFixed(1)}%` : '', color: C_OPP },
          ].map(({ label, val, sub, color }, i) => (
            <div key={label} style={{
              padding: '24px 0',
              borderRight: i < 3 ? '1px solid var(--hairline)' : 'none',
              paddingRight: i < 3 ? '32px' : '0',
              paddingLeft: i > 0 ? 'clamp(8px, 2.5vw, 32px)' : '0',
            }}>
              <div style={{ ...LABEL, marginBottom: '12px' }}>
                {label}
              </div>
              {i === 0 && signalFreshness?.price_drift_pct != null && Math.abs(signalFreshness.price_drift_pct) >= 5 && (
                <div style={{
                  display: 'inline-block',
                  padding: '4px 8px',
                  borderRadius: 'var(--radius-sm)',
                  fontSize: '12px',
                  fontWeight: 500,
                  marginBottom: '8px',
                  backgroundColor: Math.abs(signalFreshness.price_drift_pct) >= 10 ? 'rgba(255,107,129,0.12)' : 'rgba(255,193,7,0.12)',
                  color: Math.abs(signalFreshness.price_drift_pct) >= 10 ? 'var(--quality-bad)' : 'var(--quality-warn)',
                }}>
                  {signalFreshness.price_drift_pct >= 0 ? '+' : ''}{signalFreshness.price_drift_pct.toFixed(1)}% 진행
                </div>
              )}
              {val != null ? (
                <PriceDisplay
                  priceDisplay={val.toLocaleString('ko-KR')}
                  fontSize="24px"
                  color={color}
                />
              ) : (
                <div style={{ fontFamily: 'var(--f-mono-stack)', fontSize: '28px', color: 'var(--muted-soft)' }}>—</div>
              )}
              {sub && (
                <div style={SUBLABEL}>
                  {sub}
                </div>
              )}
              {i === 0 && orderTypeLabel && (
                <div style={{ marginTop: '10px' }}>
                  <span style={{
                    display: 'inline-block',
                    padding: '3px 9px',
                    borderRadius: 'var(--radius-sm)',
                    fontSize: '12px',
                    fontWeight: 500,
                    background: maxChase != null ? 'rgba(41,151,255,0.10)' : 'rgba(128,128,128,0.10)',
                    color: maxChase != null ? 'var(--accent)' : 'var(--muted)',
                  }}>
                    {orderTypeLabel}
                  </span>
                  {maxChase != null && (
                    <div style={{ ...SUBLABEL, marginTop: '6px' }}>
                      추격 상한 {maxChase.toLocaleString('ko-KR')} · 초과 갭상승 시 진입 보류
                    </div>
                  )}
                </div>
              )}
            </div>
          ))}
        </div>

        {/* 추천 보유 기간 (상황별 holding 추천 — plan: warm-percolating-cosmos.md) */}
        {HOLDING_GUIDE_ENABLED && holdingStatus && (
          <div style={{
            padding: '16px 0',
            borderBottom: '1px solid var(--hairline)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: '16px',
            flexWrap: 'wrap',
          }}>
            <div style={{ ...ts('caption', 'var(--muted)') }}>
              권장 보유
            </div>
            <div style={{ display: 'flex', alignItems: 'baseline', gap: '8px' }}>
              {holdingStatus === 'OK' && recommendedHoldingBars != null ? (
                <>
                  <span style={{ color: 'var(--ink)', fontFamily: 'var(--f-mono-stack)', fontSize: '20px' }}>
                    {recommendedHoldingBars}일
                  </span>
                  {holdingConfidence != null && (
                    <span style={ts('caption-sm', 'var(--muted-soft)')}>
                      (신뢰도 {Math.round(holdingConfidence * 100)}%)
                    </span>
                  )}
                </>
              ) : holdingStatus === 'SKIP' ? (
                <span style={{ ...ts('caption', C_RISK) }}>
                  진입 비추천 (강한 하락 추세)
                </span>
              ) : (
                <span style={ts('caption', 'var(--muted-soft)')}>
                  데이터 부족
                </span>
              )}
            </div>
          </div>
        )}

      </div>

      {/* 주가 참고 지표 — 매매 파라미터 직후 노출 */}
      <div style={{ maxWidth: '1280px', margin: '0 auto', padding: '56px 40px 0' }}>
        <div style={SECTION_HEAD}>
          주가 참고 지표
        </div>

        <div style={{
          display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: '0',
          borderTop: '1px solid var(--hairline)',
          borderBottom: '1px solid var(--hairline)',
        }}>
          {[
            { label: '주가수익비율(PER)', value: per != null && per > 0 ? `${per}배` : '—', sub: '' },
            { label: '52주 고가', value: fmt(high52w), sub: '' },
            { label: '52주 저가', value: fmt(low52w),  sub: '' },
          ].map(({ label, value, sub }, i) => (
            <div key={label} style={{
              padding: '20px 0',
              borderRight: i < 2 ? '1px solid var(--hairline)' : 'none',
              paddingRight: i < 2 ? 'clamp(8px, 2.5vw, 32px)' : '0',
              paddingLeft: i > 0 ? 'clamp(8px, 2.5vw, 32px)' : '0',
            }}>
              <div style={{ ...ts('caption-sm', 'var(--muted)'), marginBottom: '10px' }}>
                {label}
              </div>
              <div style={{ fontFamily: 'var(--f-mono-stack)', fontSize: '20px', color: 'var(--ink)', letterSpacing: 0 }}>
                {value}
              </div>
              {sub && (
                <div style={{
                  ...ts('caption-sm', 'var(--muted-soft)'),
                  fontSize: '9px',
                  marginTop: '6px',
                }}>
                  {sub}
                </div>
              )}
            </div>
          ))}
        </div>

        {/* RSI 멀티 타임프레임 */}
        <div style={{
          display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: '0',
          borderBottom: '1px solid var(--hairline)',
        }}>
          {[
            { label: '일봉 상대강도지수(RSI)', value: rsi1d },
            { label: '주봉 상대강도지수(RSI)', value: rsi1w },
            { label: '1시간봉 상대강도지수(RSI)', value: rsi1h },
          ].map(({ label, value }, i) => (
            <div key={label} style={{
              padding: '20px 0',
              borderRight: i < 2 ? '1px solid var(--hairline)' : 'none',
              paddingRight: i < 2 ? 'clamp(8px, 2.5vw, 32px)' : '0',
              paddingLeft: i > 0 ? 'clamp(8px, 2.5vw, 32px)' : '0',
            }}>
              <div style={{ ...LABEL, marginBottom: '10px' }}>
                {label}
              </div>
              <div style={{
                fontFamily: 'var(--f-mono-stack)', fontSize: '20px',
                color: value == null ? 'var(--ink)'
                  : value < 30 ? C_OPP
                  : value > 70 ? C_RISK
                  : 'var(--ink)',
              }}>
                {value != null ? value.toFixed(1) : '—'}
              </div>
              {value != null && (
                <div style={{ ...LABEL, color: 'var(--muted-soft)', marginTop: '6px' }}>
                  {value < 30 ? '과매도' : value > 70 ? '과매수' : '중립'}
                </div>
              )}
            </div>
          ))}
        </div>

        {/* 거래량 / 외국인 비율 / 시가총액 */}
        <div style={{
          display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: '0',
          borderBottom: '1px solid var(--hairline)',
        }}>
          {[
            { label: '시가총액',   value: marketCapDisplay ?? '—', sub: '' },
            { label: '거래량',    value: volumeDisplay,            sub: '당일 기준' },
            { label: '외국인 비율', value: foreignRatioPct != null ? `${foreignRatioPct.toFixed(1)}%` : '—', sub: '최근 공시' },
          ].map(({ label, value, sub }, i) => (
            <div key={label} style={{
              padding: '20px 0',
              borderRight: i < 2 ? '1px solid var(--hairline)' : 'none',
              paddingRight: i < 2 ? 'clamp(8px, 2.5vw, 32px)' : '0',
              paddingLeft: i > 0 ? 'clamp(8px, 2.5vw, 32px)' : '0',
            }}>
              <div style={{ ...LABEL, marginBottom: '10px' }}>
                {label}
              </div>
              <div style={{ fontFamily: 'var(--f-mono-stack)', fontSize: 'clamp(15px, 4.2vw, 20px)', color: 'var(--ink)', whiteSpace: 'nowrap' }}>
                {value}
              </div>
              {sub && (
                <div style={{ ...LABEL, color: 'var(--muted-soft)', marginTop: '6px' }}>
                  {sub}
                </div>
              )}
            </div>
          ))}
        </div>
      </div>

      {/* 잠재력 점수 섹션 */}
      {potentialScore != null && (() => {
        const dayRegime = marketRegime?.['1d'] ?? null;
        const regimeColor = dayRegime
          ? dayRegime.regime === 'BULL' ? 'var(--gain)'
            : dayRegime.regime === 'BEAR' ? 'var(--loss)'
            : 'var(--flat)'
          : 'var(--muted)';

        const sortedByContrib = potentialFactors ? [...potentialFactors].sort((a, b) => b.contribution - a.contribution) : [];
        const top1 = sortedByContrib[0];
        const top2 = sortedByContrib[1];
        const summarySentence =
          top1 && top2
            ? `${top1.label}(${top1.contribution.toFixed(1)})과 ${top2.label}(${top2.contribution.toFixed(1)}) 항목이 잠재력 점수에 가장 크게 기여했어요.`
            : top1
            ? `${top1.label}(${top1.contribution.toFixed(1)})이 잠재력 점수의 주요 기여 요인이에요.`
            : '기여 요인 데이터가 비어 있어요.';

        return (
          <div style={{ maxWidth: '1280px', margin: '0 auto', padding: '56px 40px 0' }}>
            <div style={SECTION_HEAD}>
              잠재력 점수
            </div>

            {/* 최종 스코어 + 시장 국면 라벨 */}
            <div style={{
              display: 'flex', alignItems: 'baseline', justifyContent: 'space-between',
              gap: '16px', flexWrap: 'wrap',
              paddingBottom: '32px',
              borderBottom: '1px solid var(--hairline)',
            }}>
              <div style={{ display: 'flex', alignItems: 'baseline', gap: '12px' }}>
                <div style={{ fontFamily: 'var(--f-mono-stack)', fontSize: '48px', color: 'var(--ink)', letterSpacing: '-1px' }}>
                  {potentialScore.toFixed(1)}
                </div>
                <div style={{ ...ts('caption', 'var(--muted)') }}>
                  / 100
                </div>
                {confirmationLevel && (
                  <span style={{
                    padding: '2px 10px', borderRadius: 'var(--radius-sm)',
                    background: confirmationBg(confirmationLevel),
                    color: confirmationColor(confirmationLevel),
                    fontSize: '12px', fontWeight: 600,
                  }}>
                    {confirmationLabel(confirmationLevel)}
                  </span>
                )}
              </div>
              <div style={{ display: 'flex', alignItems: 'baseline', gap: '12px', flexWrap: 'wrap' }}>
                {dayRegime && (
                  <div style={{ display: 'flex', alignItems: 'baseline', gap: '8px' }}>
                    <span style={{ ...ts('caption', regimeColor), letterSpacing: '0.5px' }}>
                      {regimeName(dayRegime.regime)}
                    </span>
                    <span style={ts('caption-sm', 'var(--muted-soft)')}>
                      {dayRegime.score} · 일봉 시장 국면
                    </span>
                  </div>
                )}
                {activeRegime && activeRegime !== (dayRegime?.regime ?? '') && (
                  <span style={ts('caption-sm', 'var(--muted-soft)')}>
                    신호 시점 {regimeName(activeRegime)}
                  </span>
                )}
                {ensembleScore != null && (
                  <div style={{ display: 'flex', alignItems: 'baseline', gap: '8px' }}>
                    <span style={ts('caption', 'var(--ink)')}>
                      {ensembleScore.toFixed(2)}
                    </span>
                    <span style={ts('caption-sm', 'var(--muted-soft)')}>
                      다전략 합의도
                      {regimeLabel ? ` · ${regimeName(regimeLabel)} 국면 가중` : ''}
                    </span>
                  </div>
                )}
              </div>
            </div>

            {/* Summary */}
            <div style={{ ...ts('caption', 'var(--body)'), paddingTop: '24px', paddingBottom: '8px', lineHeight: 1.6 }}>
              {summarySentence}
            </div>

            {/* 점수 구성 요소 부제 */}
            <div style={{ ...ts('caption-sm', 'var(--muted)'), paddingTop: '32px', paddingBottom: '12px' }}>
              점수 구성 요소
            </div>

            {/* 컬럼 헤더 */}
            <div style={{
              display: 'grid',
              gridTemplateColumns: 'minmax(80px, 160px) minmax(40px, 56px) 1fr minmax(40px, 56px)',
              alignItems: 'center',
              gap: '16px',
              padding: '12px 0',
              borderBottom: '1px solid var(--hairline)',
            }}>
              <div style={ts('caption-sm', 'var(--muted-soft)')}>요인</div>
              <div style={{ ...ts('caption-sm', 'var(--muted-soft)'), textAlign: 'right' }}>가중치</div>
              <div style={ts('caption-sm', 'var(--muted-soft)')}>기여도</div>
              <div style={{ ...ts('caption-sm', 'var(--muted-soft)'), textAlign: 'right' }}>값</div>
            </div>

            {/* Factor 행들 */}
            <div>
              {potentialFactors && potentialFactors.map((f) => {
                const fillPct = f.weight > 0 ? Math.min(100, (f.contribution / f.weight) * 100) : 0;
                return (
                  <div key={f.key} style={{
                    display: 'grid',
                    gridTemplateColumns: 'minmax(80px, 160px) minmax(40px, 56px) 1fr minmax(40px, 56px)',
                    alignItems: 'center',
                    gap: '16px',
                    padding: '14px 0',
                    borderBottom: '1px solid var(--hairline)',
                  }}>
                    <div style={{ ...ts('caption', 'var(--ink)') }}>{f.label}</div>
                    <div style={{ ...ts('caption', 'var(--muted)'), textAlign: 'right' }}>
                      {f.weight.toFixed(0)}%
                    </div>
                    <div style={{ background: 'var(--hairline)', borderRadius: '2px', height: '4px', overflow: 'hidden' }}>
                      <div style={{
                        width: `${Math.max(fillPct, fillPct > 0 ? 1 : 0).toFixed(1)}%`,
                        height: '100%',
                        background: 'var(--accent)',
                        borderRadius: '2px',
                      }} />
                    </div>
                    <div style={{ fontFamily: 'var(--f-mono-stack)', fontSize: '13px', color: 'var(--ink)', textAlign: 'right' }}>
                      {f.contribution.toFixed(1)}
                    </div>
                  </div>
                );
              })}
            </div>

            <div style={{ ...ts('caption-sm', 'var(--muted-soft)'), marginTop: '16px', lineHeight: 1.6 }}>
              가중치는 가중치 설정에서 정한 비중, 기여도 막대는 해당 요인의 백분위 1.0 대비 달성도 (가득 차면 전체 후보 중 1위), 값은 가중치 × 백분위.
            </div>
          </div>
        );
      })()}

      {/* 기회 점수 섹션 — Top 매칭 대표값 */}
      {opportunityScore != null && (
        <div style={{ maxWidth: '1280px', margin: '0 auto', padding: '56px 40px 0' }}>
          <div style={SECTION_HEAD}>
            기회 점수
          </div>

          <div style={{
            display: 'flex', alignItems: 'baseline', justifyContent: 'space-between',
            gap: '16px', flexWrap: 'wrap',
            paddingBottom: '32px',
            borderBottom: '1px solid var(--hairline)',
          }}>
            <div style={{ display: 'flex', alignItems: 'baseline', gap: '12px' }}>
              <div style={{ fontFamily: 'var(--f-mono-stack)', fontSize: '48px', color: 'var(--ink)', letterSpacing: '-1px' }}>
                {opportunityScore.toFixed(1)}
              </div>
              <div style={{ ...ts('caption', 'var(--muted)') }}>
                / 100
              </div>
            </div>
            {matches[0] && (
              <div style={ts('caption-sm', 'var(--muted-soft)')}>
                {matches[0].strategy.label} · {timeframeLabel(matches[0].strategy.timeframe)} 기준
              </div>
            )}
          </div>

          {opportunityFactors && opportunityFactors.length > 0 && (
            <>
              <div style={{ ...ts('caption-sm', 'var(--muted)'), paddingTop: '32px', paddingBottom: '12px' }}>
                점수 구성 요소
              </div>
              <div style={{
                display: 'grid',
                gridTemplateColumns: 'minmax(80px, 160px) minmax(40px, 56px) 1fr minmax(40px, 56px)',
                alignItems: 'center',
                gap: '16px',
                padding: '12px 0',
                borderBottom: '1px solid var(--hairline)',
              }}>
                <div style={ts('caption-sm', 'var(--muted-soft)')}>요인</div>
                <div style={{ ...ts('caption-sm', 'var(--muted-soft)'), textAlign: 'right' }}>가중치</div>
                <div style={ts('caption-sm', 'var(--muted-soft)')}>기여도</div>
                <div style={{ ...ts('caption-sm', 'var(--muted-soft)'), textAlign: 'right' }}>값</div>
              </div>
              <div>
                {opportunityFactors.map((f) => {
                  const fillPct = f.weight > 0 ? Math.min(100, (f.contribution / f.weight) * 100) : 0;
                  return (
                    <div key={f.key} style={{
                      display: 'grid',
                      gridTemplateColumns: 'minmax(80px, 160px) minmax(40px, 56px) 1fr minmax(40px, 56px)',
                      alignItems: 'center',
                      gap: '16px',
                      padding: '14px 0',
                      borderBottom: '1px solid var(--hairline)',
                    }}>
                      <div style={ts('caption', 'var(--ink)')}>{f.label}</div>
                      <div style={{ ...ts('caption', 'var(--muted)'), textAlign: 'right' }}>
                        {f.weight.toFixed(0)}%
                      </div>
                      <div style={{ background: 'var(--hairline)', borderRadius: '2px', height: '4px', overflow: 'hidden' }}>
                        <div style={{
                          width: `${Math.max(fillPct, fillPct > 0 ? 1 : 0).toFixed(1)}%`,
                          height: '100%',
                          background: 'var(--accent)',
                          borderRadius: '2px',
                        }} />
                      </div>
                      <div style={{ fontFamily: 'var(--f-mono-stack)', fontSize: '13px', color: 'var(--ink)', textAlign: 'right' }}>
                        {f.contribution.toFixed(1)}
                      </div>
                    </div>
                  );
                })}
              </div>
            </>
          )}
        </div>
      )}

      {/* 매칭 전략 리스트 섹션 — 신호 강도 + 전략 고유 컴포넌트 (매매 파라미터·기회점수는 위쪽 섹션에서 통합 노출) */}
      {matches && matches.length > 0 && (
        <div style={{ maxWidth: '1280px', margin: '0 auto', padding: '56px 40px 0' }}>
          {matches.length > 1 && (
            <div style={SECTION_HEAD}>
              매칭 전략 {matches.length}개
            </div>
          )}
          {matches.map((match, idx) => (
            <div key={idx} style={{
              marginBottom: idx < matches.length - 1 ? '48px' : '0',
              paddingBottom: idx < matches.length - 1 ? '48px' : '0',
              borderBottom: idx < matches.length - 1 ? '1px solid var(--hairline)' : 'none',
            }}>
              <div style={{
                display: 'flex', alignItems: 'baseline', gap: '12px',
                marginBottom: '24px',
              }}>
                <div style={{ ...ts('caption', 'var(--ink)'), fontWeight: 600 }}>
                  {match.strategy.label}
                </div>
                <div style={ts('caption-sm', 'var(--muted)')}>
                  {timeframeLabel(match.strategy.timeframe)}
                </div>
                {(() => {
                  const badge = signalStatusBadge(match.signalStatus);
                  if (!badge) return null;
                  return (
                    <span style={{
                      padding: '2px 8px',
                      borderRadius: 'var(--radius-sm)',
                      fontSize: '11px',
                      fontWeight: 600,
                      color: badge.color,
                      background: badge.bg,
                    }}>
                      {badge.label}
                    </span>
                  );
                })()}
              </div>

              <div style={{
                paddingBottom: '24px',
                borderBottom: match.signalComponents.length > 0 ? '1px solid var(--hairline)' : 'none',
              }}>
                <div style={{ ...LABEL, marginBottom: '12px' }}>신호 강도</div>
                <div style={{ fontFamily: 'var(--f-mono-stack)', fontSize: '28px', color: 'var(--ink)', letterSpacing: '-1px' }}>
                  {match.signalStrength != null ? match.signalStrength.toFixed(1) : '—'}
                </div>
                <div style={ts('caption-sm', 'var(--muted-soft)')}>/100</div>
              </div>

              {match.signalComponents.length > 0 && (
                <div style={{ paddingTop: '24px' }}>
                  <div style={{ ...ts('caption-sm', 'var(--muted)'), paddingBottom: '12px' }}>
                    진입 시그널 컴포넌트
                  </div>
                  <div>
                    {match.signalComponents.map((c) => {
                      const mark = c.status === 'ok' ? '✓' : c.status === 'warn' ? '⚠' : '·';
                      const tone = c.status === 'ok' ? C_OPP : c.status === 'warn' ? C_RISK : 'var(--muted)';
                      return (
                        <div key={c.key} style={{
                          display: 'grid',
                          gridTemplateColumns: '20px minmax(120px, 1fr) auto',
                          alignItems: 'baseline',
                          gap: '16px',
                          padding: '12px 0',
                          borderBottom: '1px solid var(--hairline)',
                        }}>
                          <div style={{ ...ts('caption', tone), fontWeight: 600 }}>{mark}</div>
                          <div style={ts('caption', 'var(--ink)')}>{componentLabel(c.label)}</div>
                          <div style={{
                            fontFamily: 'var(--f-mono-stack)', fontSize: '13px',
                            color: c.value ? 'var(--ink)' : 'var(--muted-soft)',
                          }}>
                            {c.value ? componentValue(c.value) : ''}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>
      )}


      <div style={{ height: '30px' }} />
      <Footer />
      <AboutOverlay open={aboutOpen} onClose={onCloseAbout} />
    </div>
  );
}
